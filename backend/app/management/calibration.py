"""Judge calibration: real work items, a human label for each, and how often each judge variant agrees.

    uv run python -m app.management.calibration prepare [--cases 14] [--emails 8]
    uv run python -m app.management.calibration agreement [--file PATH]

`prepare` rebuilds, from this database, the state of each case after every write an agent made to it
(the claim and all evidence so far) and the outgoing mail drafts, picks about twenty of them, puts each
in Langfuse as a small `calibration-subject` trace inside an annotation queue with a pass/fail score
config per judge, and runs every judge variant on the same items. The verdicts stay in a local file
(never in Langfuse before the humans have labelled, so nobody is anchored by them). `agreement` reads
the human labels back from Langfuse and reports agreement and Cohen's kappa per variant.

The variants: for cases, the old way (each write judged alone, with the original and with the live
prompt) against the whole-case judge with the current default; for emails, old against new rubric.
The local file holds customer content, so it lives under docs/acme/private/ (gitignored)."""
from __future__ import annotations

import argparse
import asyncio
import copy
import json
import logging
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

from app.core.config import settings
from app.core.db import session
from app.management import evaluators as evals
from app.management import langfuse_client as lf
from app.management.models import Evaluator
from app.runtime.models import Turn

log = logging.getLogger("management.calibration")

QUEUE_NAME = "judge-calibration-v1"
TAG = "calibration"
HUMAN = {"finding_supported": "human_finding_supported", "email_quality": "human_email_quality"}
OUT_DIR = settings.data_dir.parent / "docs" / "acme" / "private" / "eval" / "calibration"


# --------------------------------------------------------------------------- subjects

def case_states(limit: int) -> list[dict]:
    """The state of each case after each agent write, oldest first, with the write itself."""
    state: dict[int, dict] = {}
    out: list[dict] = []
    with session() as s:
        turns = list(s.scalars(select(Turn).where(Turn.dry_run.is_(False)).order_by(Turn.id)))
    for t in turns:
        rec = evals.TurnRecord(key=t.trace_id or f"turn-{t.id}", agent_id=t.agent_id, tool_calls=list(t.tool_call_log or []))
        for i, w in enumerate(rec.case_writes()):
            cid = w.get("case_id")
            if not isinstance(cid, int):
                continue
            c = state.setdefault(cid, {"case": cid, "type": "", "title": "", "summary": "", "value_amount": None,
                                       "value_currency": None, "evidence": []})
            for k in ("type", "title", "summary", "value_amount", "value_currency"):
                if w.get(k) not in (None, ""):
                    c[k] = w[k]
            c["evidence"] = c["evidence"] + list(w.get("evidence") or w.get("add_evidence") or [])
            out.append({"key": f"case-{cid}-turn-{t.id}-{i}", "kind": "case", "agent_id": t.agent_id,
                        "agent_version": t.agent_version, "turn_trace_id": t.trace_id, "write": w,
                        "state": copy.deepcopy(c)})
    return _spread(out, limit)


def email_drafts(limit: int) -> list[dict]:
    try:
        from app.mail.models import MailDraft
    except ImportError:
        return []
    with session() as s:
        rows = list(s.scalars(select(MailDraft).order_by(MailDraft.id)))
    out = [{"key": f"draft-{d.id}", "kind": "email", "agent_id": d.agent_id, "agent_version": None,
            "draft_status": d.status,
            "email": {"to": d.to_address, "to_name": d.to_name, "subject": d.subject, "body": d.body}} for d in rows]
    return _spread(out, limit)


def _spread(items: list[dict], limit: int) -> list[dict]:
    if len(items) <= limit:
        return items
    step = len(items) / limit
    return [items[int(i * step)] for i in range(limit)]


def render(subject: dict) -> str:
    """What the human sees, and what the new judge sees."""
    if subject["kind"] == "email":
        m = subject["email"]
        return f"To: {m.get('to_name') or ''} <{m.get('to', '')}>\nSubject: {m.get('subject', '')}\n\n{m['body']}"
    return json.dumps(subject["state"], ensure_ascii=False, indent=1, default=str)


# --------------------------------------------------------------------------- judges

def variants() -> dict[str, list[tuple[str, str, str]]]:
    """{judge: [(variant, prompt, how the work is shown)]}"""
    with session() as s:
        live = {e.name: e.prompt for e in s.scalars(select(Evaluator))}
    current = {d["name"]: d["prompt"] for d in evals.DEFAULT_EVALUATORS if d.get("prompt")}
    fs_old = evals.PREVIOUS_DEFAULT_PROMPTS["finding_supported"][0]
    out = {"finding_supported": [("v1_original_per_write", fs_old, "write"),
                                 ("new_whole_case", current["finding_supported"], "state")],
           "email_quality": [("old", evals.PREVIOUS_DEFAULT_PROMPTS["email_quality"][0], "email"),
                             ("new", current["email_quality"], "email")]}
    live_fs = live.get("finding_supported")
    if live_fs and live_fs not in (fs_old, current["finding_supported"]):
        out["finding_supported"].insert(1, ("live_edited_per_write", live_fs, "write"))
    return out


async def run_variant(subject: dict, judge: str, prompt: str, show: str) -> dict:
    e = Evaluator(name=judge, kind="judge", applies_to="email" if judge == "email_quality" else "case", prompt=prompt,
                  tier="junior", version=0, description="calibration")
    if show == "email":
        calls = [{"name": "send_email", "input": subject["email"], "ok": True}]
    elif show == "write":
        calls = [{"name": subject["write"]["tool"], "input": subject["write"], "ok": True}]
    else:
        calls = [{"name": "open_case", "input": subject["state"], "ok": True}]
    rec = evals.TurnRecord(key=subject["key"], agent_id=subject["agent_id"], tool_calls=calls, live_cases=False)
    value, comment = await evals.judge(e, rec)
    return {"value": value, "comment": comment[:700]}


# --------------------------------------------------------------------------- Langfuse

def _score_config(api, name: str, description: str) -> str:
    page = 1
    while True:
        res = api.score_configs.get(page=page, limit=100)
        for c in res.data:
            if c.name == name and not getattr(c, "is_archived", False):
                return c.id
        if page >= (getattr(res.meta, "total_pages", 1) or 1):
            break
        page += 1
    return api.score_configs.create(name=name, data_type="BOOLEAN", description=description).id


def _queue(api, name: str, config_ids: list[str]) -> str:
    res = api.annotation_queues.list_queues(limit=100)
    for q in res.data:
        if q.name == name:
            return q.id
    return api.annotation_queues.create_queue(
        name=name, score_config_ids=config_ids,
        description="Label each item pass (true) or fail (false) by the rubric in its metadata. Do this before "
                    "looking at any judge verdict.").id


def push(subjects: list[dict]) -> dict:
    from langfuse import propagate_attributes

    client = lf.client()
    if client is None:
        raise SystemExit("Langfuse is not configured")
    rubric = {d["name"]: d["prompt"] for d in evals.DEFAULT_EVALUATORS if d.get("prompt")}
    ids = {j: _score_config(client.api, h, f"Human verdict for the {j} judge: does the item pass its rubric?")
           for j, h in HUMAN.items()}
    queue_id = _queue(client.api, QUEUE_NAME, list(ids.values()))
    for s in subjects:
        judge = "email_quality" if s["kind"] == "email" else "finding_supported"
        with propagate_attributes(tags=[TAG, f"label:{HUMAN[judge]}"]), client.start_as_current_observation(
                name="calibration-subject", as_type="span", input=render(s),
                metadata={"subject": s["key"], "label_with": HUMAN[judge], "rubric": rubric[judge]}) as span:
            s["trace_id"] = span.trace_id
        s["label_with"] = HUMAN[judge]
    client.flush()
    for s in subjects:
        client.api.annotation_queues.create_queue_item(queue_id, object_id=s["trace_id"], object_type="TRACE")
    return {"queue_id": queue_id, "score_configs": ids}


# --------------------------------------------------------------------------- commands

async def prepare(n_cases: int, n_emails: int) -> Path:
    subjects = case_states(n_cases) + email_drafts(n_emails)
    if not subjects:
        raise SystemExit("nothing to calibrate on in this database")
    vs = variants()
    for s in subjects:
        judge = "email_quality" if s["kind"] == "email" else "finding_supported"
        s["verdicts"] = {}
        for name, prompt, show in vs[judge]:
            s["verdicts"][name] = await run_variant(s, judge, prompt, show)
    info = push(subjects)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / f"{QUEUE_NAME}-{datetime.now(UTC):%Y%m%dT%H%M}.json"
    path.write_text(json.dumps({"queue": QUEUE_NAME, **info, "variants": {j: [v[0] for v in vv] for j, vv in vs.items()},
                                "subjects": subjects}, ensure_ascii=False, indent=1, default=str))
    return path


def _kappa(pairs: list[tuple[bool, bool]]) -> float | None:
    n = len(pairs)
    if not n:
        return None
    po = sum(a == b for a, b in pairs) / n
    pa, pb = sum(a for a, _ in pairs) / n, sum(b for _, b in pairs) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return round((po - pe) / (1 - pe), 3) if pe < 1 else None


def agreement(path: Path) -> dict:
    data = json.loads(path.read_text())
    subjects = data["subjects"]
    human: dict[tuple[str, str], bool] = {}
    for sc in lf.scores(since=datetime(2026, 1, 1, tzinfo=UTC), names=list(HUMAN.values())):
        human[(sc["trace_id"], sc["name"])] = bool(sc["value"])
    out: dict = {}
    for judge, names in data["variants"].items():
        for v in names:
            pairs, disagreements = [], []
            for s in subjects:
                if s.get("label_with") != HUMAN[judge]:
                    continue
                h = human.get((s["trace_id"], HUMAN[judge]))
                j = s["verdicts"].get(v, {}).get("value")
                if h is None or j is None:
                    continue
                pairs.append((j >= 0.5, h))
                if (j >= 0.5) != h:
                    disagreements.append({"subject": s["key"], "human": h, "judge": j >= 0.5,
                                          "judge_reasoning": s["verdicts"][v]["comment"][:300]})
            out[f"{judge}/{v}"] = {"labelled": len(pairs),
                                   "agreement": round(sum(a == b for a, b in pairs) / len(pairs), 3) if pairs else None,
                                   "kappa": _kappa(pairs),
                                   "judge_pass_rate": round(sum(a for a, _ in pairs) / len(pairs), 3) if pairs else None,
                                   "human_pass_rate": round(sum(b for _, b in pairs) / len(pairs), 3) if pairs else None,
                                   "disagreements": disagreements}
    return out


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m app.management.calibration")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--cases", type=int, default=14)
    p.add_argument("--emails", type=int, default=8)
    a = sub.add_parser("agreement")
    a.add_argument("--file", type=Path, default=None)
    args = ap.parse_args()
    if args.cmd == "prepare":
        path = asyncio.run(prepare(args.cases, args.emails))
        data = json.loads(path.read_text())
        print(f"queue {data['queue']} ({data['queue_id']}): {len(data['subjects'])} items; verdicts kept in {path}")
        for judge, names in data["variants"].items():
            for v in names:
                vals = [s["verdicts"][v]["value"] for s in data["subjects"] if v in s["verdicts"]]
                rated = [x for x in vals if x is not None]
                print(f"  {judge}/{v}: pass rate {sum(rated) / len(rated):.2f} on {len(rated)}" if rated else f"  {judge}/{v}: -")
    else:
        path = args.file or max(OUT_DIR.glob(f"{QUEUE_NAME}-*.json"))
        print(json.dumps(agreement(path), indent=1, ensure_ascii=False))
    lf.flush()


if __name__ == "__main__":
    main()
