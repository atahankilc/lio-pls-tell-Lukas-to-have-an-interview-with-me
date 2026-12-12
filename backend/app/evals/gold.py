"""Gold sets for the judges (D-033): items, labels and where every label came from.

    uv run python -m app.evals.gold export   --out F.json     # items of THIS database (DATABASE_URL), with labels
                                                              # where a human or an outcome gave one
    uv run python -m app.evals.gold export-legacy --url URL --out F.json   # an older database, read with plain SQL
    uv run python -m app.evals.gold import   --file F.json    # into this database's gold_items
    uv run python -m app.evals.gold review   --judge J --out F.jsonl   # unlabelled items, without any verdict
    uv run python -m app.evals.gold labels   --file F.jsonl   # {"key", "label": pass|fail, "note"} as dev-review
    uv run python -m app.evals.gold mutate   [--judge J]      # code-made negatives from items labelled pass
    uv run python -m app.evals.gold outcomes                  # labels from what happened afterwards
    uv run python -m app.evals.gold upload   [--judge J]      # to the Langfuse dataset gold-<judge>
    uv run python -m app.evals.gold status

Labels by source: `human` (a person decided: a mail draft approved or rejected), `dev-review` (a developer-side
review that read the sources; at the start that is Claude Code, said as such), `mutation` (made bad by code, so
known bad), `outcome` (what happened afterwards). Precedence when one item gets several: human, outcome,
dev-review. The items contain customer data: they stay in the database and in our own Langfuse project; the
files written by export and review belong in a gitignored folder.
"""
import argparse
import hashlib
import json
import random
import re
from pathlib import Path

from sqlalchemy import select

from app.core.db import session
from app.core.models import Approval, Case
from app.evals.models import GoldItem

JUDGES = ("mail_check", "finding_supported")
PRECEDENCE = {"human": 4, "mutation": 3, "outcome": 2, "dev-review": 1, "": 0}


def split_of(key: str) -> str:
    """Fixed by the key, so an item never moves between dev and heldout."""
    return "heldout" if int(hashlib.sha1(key.encode()).hexdigest(), 16) % 2 == 0 else "dev"


def _db_name() -> str:
    from app.core.config import settings
    return str(settings.database_url).rsplit("/", 1)[-1]


# --------------------------------------------------------------------------- collecting from a database

def _thread_before(thread_id: int | None, at) -> str:
    """The thread as it stood when the mail was written (later messages are left out)."""
    from app.mail.models import MailMessage
    if not thread_id:
        return ""
    with session() as s:
        rows = list(s.scalars(select(MailMessage).where(MailMessage.thread_id == thread_id, MailMessage.at < at)
                              .order_by(MailMessage.at.desc()).limit(6)))
    return "\n\n".join(f"[{m.direction}] {m.at:%d %b %H:%M} {m.from_address}: {m.text[:1500]}" for m in reversed(rows))


def _decision(case_id: int | None) -> Approval | None:
    from app.runtime.autonomy import decided_decision
    return decided_decision(case_id)


def collect_mail() -> list[dict]:
    """Mail the checker judged, and drafts a person decided on, as the checker would read them."""
    from app.mail.models import MailDraft
    from app.runtime.autonomy import checker_input
    from app.runtime.models import MailCheck
    db = _db_name()
    out = []
    with session() as s:
        drafts = list(s.scalars(select(MailDraft).where(MailDraft.status.in_(("approved", "rejected")))))
        checks = list(s.scalars(select(MailCheck).where(MailCheck.stage == "checker")))
    for d in drafts:
        user = checker_input(intent=d.intent or "reply", party_kind=d.party_kind, to_name=d.to_name, to_address=d.to_address,
                             subject=d.subject, body=d.body, case_id=d.case_id, decision=_decision(d.case_id),
                             thread_text=_thread_before(d.thread_id, d.created_at), thread_id=d.thread_id,
                             before=d.created_at)
        out.append({"judge": "mail_check", "key": f"{db}:draft:{d.id}", "input": user, "source": "mail_draft",
                    "label": "pass" if d.status == "approved" else "fail", "labeler": "human",
                    "note": (d.note or "")[:1000], "meta": {"decided_by": d.decided_by}})
    for c in checks:
        user = c.input_text or checker_input(
            intent=c.intent, party_kind=c.party_kind, to_name="", to_address=c.to_address, subject=c.subject,
            body=c.body, case_id=c.case_id, decision=_decision(c.case_id) if c.intent == "commitment" else None,
            thread_text=_thread_before(c.thread_id, c.created_at), thread_id=c.thread_id, before=c.created_at)
        out.append({"judge": "mail_check", "key": f"{db}:mailcheck:{c.id}", "input": user, "source": "mail_check",
                    "label": None, "labeler": "", "note": "",
                    "meta": {"checker_version": c.checker_version, "checker_verdict": c.verdict, "case_id": c.case_id,
                             "intent": c.intent, "rebuilt": not bool(c.input_text)}})
    return out


def case_view(c: Case) -> dict:
    return {"case": c.id, "type": c.type, "title": c.title, "summary": c.summary, "value_amount": c.value_amount,
            "value_currency": c.value_currency, "evidence": list(c.evidence or [])}


def collect_cases() -> list[dict]:
    """Cases as the finding_supported judge reads them: the claim and all its evidence."""
    from app.management.evaluators import CASE_CHARS
    db = _db_name()
    with session() as s:
        cases = [c for c in s.scalars(select(Case).order_by(Case.id)) if c.evidence]
    return [{"judge": "finding_supported", "key": f"{db}:case:{c.id}",
             "input": json.dumps(case_view(c), ensure_ascii=False, default=str)[:CASE_CHARS], "source": "case",
             "label": None, "labeler": "", "note": "", "meta": {"resolution": c.resolution, "detector": c.detector_key}}
            for c in cases]


def collect_legacy(url: str) -> list[dict]:
    """Items from an older company database whose schema predates the current models (read with plain SQL):
    decided mail drafts (human labels) and cases with evidence. The case card is the case as it stood."""
    from sqlalchemy import create_engine, text
    db = url.rsplit("/", 1)[-1]
    eng = create_engine(url)
    out = []
    with eng.connect() as c:
        cases = {r["id"]: dict(r) for r in c.execute(text("select * from cases")).mappings()}
        drafts = list(c.execute(text("select * from mail_drafts where status in ('approved','rejected')")).mappings())
        for d in drafts:
            msgs = list(c.execute(text("select direction, at, from_address, text from mail_messages where thread_id = :t "
                                       "and at < :at order by at desc limit 6"),
                                  {"t": d["thread_id"] or -1, "at": d["created_at"]}).mappings())
            thread = "\n\n".join(f"[{m['direction']}] {m['at']:%d %b %H:%M} {m['from_address']}: {m['text'][:1500]}"
                                  for m in reversed(msgs))
            k = cases.get(d["case_id"])
            card = (f"Case #{k['id']} [{k['type']}] {k['title']}\n{k['summary']}\nSubject: {json.dumps(k['subject'])}\n"
                    f"Evidence: {json.dumps(k['evidence'], ensure_ascii=False, default=str)[:3000]}") if k else "(no case linked)"
            user = (f"## Email (intent: {'reply' if d['op'] == 'reply' else 'unknown'}, to {d['party_kind']} {d['to_name']} "
                    f"<{d['to_address']}>)\nSubject: {d['subject']}\n\n{d['body']}\n\n## Case\n{card}\n\n"
                    f"## Earlier messages in this thread\n{thread[-4000:] or '(new thread)'}\n\n"
                    f"## Recent mail in the case's other threads (facts from here count as supported)\n(none)")
            out.append({"judge": "mail_check", "key": f"{db}:draft:{d['id']}", "input": user, "source": "mail_draft",
                        "label": "pass" if d["status"] == "approved" else "fail", "labeler": "human",
                        "note": (d["note"] or "")[:1000], "meta": {"decided_by": d["decided_by"], "legacy": True}})
    from app.management.evaluators import CASE_CHARS
    for k in cases.values():
        if not k["evidence"]:
            continue
        view = {"case": k["id"], "type": k["type"], "title": k["title"], "summary": k["summary"],
                "value_amount": k["value_amount"], "value_currency": k["value_currency"], "evidence": k["evidence"]}
        out.append({"judge": "finding_supported", "key": f"{db}:case:{k['id']}", "source": "case", "label": None,
                    "labeler": "", "note": "", "meta": {"legacy": True},
                    "input": json.dumps(view, ensure_ascii=False, default=str)[:CASE_CHARS]})
    return out


def refresh_inputs() -> int:
    """Rebuild the input of mail items that were reconstructed (no stored checker input), e.g. after the
    reconstruction got more faithful. Labels stay."""
    n = 0
    fresh = {i["key"]: i["input"] for i in collect_mail() if (i.get("meta") or {}).get("rebuilt")}
    with session() as s:
        for g in s.scalars(select(GoldItem).where(GoldItem.key.in_(list(fresh) or ["-"]))):
            if g.input != fresh[g.key]:
                g.input = fresh[g.key]
                n += 1
    return n


def export(out: Path) -> int:
    items = collect_mail() + collect_cases()
    out.write_text(json.dumps(items, ensure_ascii=False, default=str))
    return len(items)


# --------------------------------------------------------------------------- storing

def upsert(item: dict) -> str:
    """Insert or update one item. A label only replaces one of lower precedence. Returns what happened."""
    with session() as s:
        row = s.scalars(select(GoldItem).where(GoldItem.judge == item["judge"], GoldItem.key == item["key"])).first()
        if row is None:
            s.add(GoldItem(judge=item["judge"], key=item["key"], input=item["input"], label=item.get("label"),
                           labeler=item.get("labeler") or "", note=item.get("note") or "", split=split_of(item["key"]),
                           source=item.get("source") or "", meta=item.get("meta") or {}))
            return "added"
        if item.get("label") and PRECEDENCE.get(item.get("labeler") or "", 0) >= PRECEDENCE.get(row.labeler or "", 0):
            if row.label and row.labeler and row.labeler != item.get("labeler"):
                row.meta = {**(row.meta or {}), f"label_{row.labeler}": row.label}
            row.label, row.labeler, row.note = item["label"], item.get("labeler") or "", item.get("note") or row.note
            return "labelled"
        if item.get("label") and item.get("labeler"):
            row.meta = {**(row.meta or {}), f"label_{item['labeler']}": item["label"]}
        return "kept"


def import_file(path: Path) -> dict:
    counts: dict[str, int] = {}
    for item in json.loads(path.read_text()):
        r = upsert(item)
        counts[r] = counts.get(r, 0) + 1
    return counts


def review_file(judge: str, out: Path, limit: int | None = None) -> int:
    """Unlabelled items for a reviewer, one JSON per line, with no verdict of any judge in them."""
    with session() as s:
        rows = list(s.scalars(select(GoldItem).where(GoldItem.judge == judge, GoldItem.label.is_(None))
                              .order_by(GoldItem.id)))
    rows = rows[:limit] if limit else rows
    with out.open("w") as f:
        for r in rows:
            f.write(json.dumps({"key": r.key, "judge": r.judge, "input": r.input}, ensure_ascii=False) + "\n")
    return len(rows)


def import_labels(path: Path, labeler: str = "dev-review") -> dict:
    counts: dict[str, int] = {}
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        d = json.loads(line)
        if d.get("label") not in ("pass", "fail"):
            continue
        with session() as s:
            row = s.scalars(select(GoldItem).where(GoldItem.key == d["key"])).first()
            judge = row.judge if row else d.get("judge")
        if judge is None:
            continue
        r = upsert({"judge": judge, "key": d["key"], "input": "", "label": d["label"], "labeler": labeler,
                    "note": str(d.get("note", ""))[:1000]})
        counts[r] = counts.get(r, 0) + 1
    return counts


# --------------------------------------------------------------------------- mutations (known bad, made by code)

_NUM = re.compile(r"(?<![\w.])(\d{1,3}(?:[,.]\d{3})+(?:[.,]\d+)?|\d+[.,]\d+|\d{2,})(?![\w])")
_ASK_SENT = re.compile(r"[^.!?\n]*(\?|\b(please|kindly|could you|can you|would you)\b)[^.!?\n]*[.!?]?", re.IGNORECASE)
_DATE = re.compile(r"\b(by|before|until|no later than)\b[^.\n]*", re.IGNORECASE)


def _bump(m: re.Match) -> str:
    """Change a number so it is plainly wrong but looks like one: a different leading digit."""
    t = m.group(0)
    for i, ch in enumerate(t):
        if ch.isdigit():
            return t[:i] + str((int(ch) + 3) % 10 or 7) + t[i + 1:]
    return t


def _email_part(text: str) -> tuple[str, str, str]:
    """Split a checker input into (head, email body, rest); mutations touch the email only."""
    head_end = text.find("\n\n") + 2
    case_at = text.find("\n\n## Case\n")
    if head_end < 2 or case_at < head_end:
        return text, "", ""
    return text[:head_end], text[head_end:case_at], text[case_at:]


def mutate_mail(text: str, rng: random.Random) -> list[tuple[str, str]]:
    head, body, rest = _email_part(text)
    if not body:
        return []
    out = []
    # only a figure the reader can check: one that also appears in the case or the thread shown
    nums = [m for m in _NUM.finditer(body) if len(m.group(0)) >= 3 and m.group(0) in rest]
    if nums:
        m = rng.choice(nums)
        out.append(("wrong number: a reference or amount changed so it no longer matches the case",
                    head + body[:m.start()] + _bump(m) + body[m.end():] + rest))
    asks = list(_ASK_SENT.finditer(body))
    if asks:
        stripped = _ASK_SENT.sub("", body)
        if len(stripped.split()) >= 15:
            out.append(("missing ask: every question and request removed", head + stripped + rest))
    return out


def mutate_case(text: str, others: list[dict], rng: random.Random) -> list[tuple[str, str]]:
    try:
        c = json.loads(text)
    except ValueError:
        return []
    out = []
    pool = [e for o in others if o.get("case") != c.get("case") for e in (o.get("evidence") or [])]
    if pool and c.get("evidence"):
        swapped = dict(c, evidence=rng.sample(pool, min(len(c["evidence"]), len(pool))))
        out.append(("evidence swapped with quotes from other cases", json.dumps(swapped, ensure_ascii=False)))
    if _NUM.search(c.get("summary") or ""):
        summ = _NUM.sub(_bump, c["summary"], count=2)
        out.append(("amounts in the claim changed so the evidence no longer shows them",
                    json.dumps(dict(c, summary=summ, value_amount=(c.get("value_amount") or 0) * 3 or None),
                               ensure_ascii=False)))
    return out


def mutate(judge: str | None = None, seed: int = 7) -> dict:
    """For every item labelled pass (by a person or a review), add its code-made bad twins."""
    rng = random.Random(seed)
    counts: dict[str, int] = {}
    with session() as s:
        rows = list(s.scalars(select(GoldItem).where(GoldItem.label == "pass", GoldItem.labeler != "mutation")))
        cases = []
        for r in s.scalars(select(GoldItem).where(GoldItem.judge == "finding_supported", GoldItem.labeler != "mutation")):
            try:
                cases.append(json.loads(r.input))
            except ValueError:  # a case cut at the judge's length limit is not whole JSON; it still gets judged
                continue
    for r in rows:
        if judge and r.judge != judge:
            continue
        twins = mutate_mail(r.input, rng) if r.judge == "mail_check" else mutate_case(r.input, cases, rng)
        for i, (what, text) in enumerate(twins):
            res = upsert({"judge": r.judge, "key": f"{r.key}:mut{i}", "input": text, "label": "fail",
                          "labeler": "mutation", "note": what, "source": "mutation",
                          "meta": {"of": r.key}})
            counts[res] = counts.get(res, 0) + 1
    return counts


# --------------------------------------------------------------------------- outcome labels

def outcome_labels() -> dict:
    """Labels from what happened afterwards, in this database:
    - a decision request the decider answered with a decision: the checker was right to pass it;
    - a case the customer's own answer closed as invalid: its finding was not supported."""
    from app.runtime.models import MailCheck
    db = _db_name()
    counts: dict[str, int] = {}
    with session() as s:
        decided = {a.case_id for a in s.scalars(select(Approval).where(Approval.status == "decided")) if a.case_id}
        checks = list(s.scalars(select(MailCheck).where(MailCheck.stage == "checker", MailCheck.verdict == "pass",
                                                        MailCheck.intent == "decision_request")))
        invalid = list(s.scalars(select(Case).where(Case.resolution == "invalid")))
    for c in checks:
        if c.case_id in decided:
            r = upsert({"judge": "mail_check", "key": f"{db}:mailcheck:{c.id}", "input": "", "label": "pass",
                        "labeler": "outcome", "note": "the decider answered this decision request with a decision"})
            counts[r] = counts.get(r, 0) + 1
    for c in invalid:
        proof = c.closing_proof if isinstance(c.closing_proof, dict) else {}
        if proof.get("kind") in ("decision", "mail", "email"):
            r = upsert({"judge": "finding_supported", "key": f"{db}:case:{c.id}", "input": "", "label": "fail",
                        "labeler": "outcome", "note": "closed as invalid on the customer's or supplier's answer"})
            counts[r] = counts.get(r, 0) + 1
    return counts


# --------------------------------------------------------------------------- Langfuse

def dataset_name(judge: str) -> str:
    return f"gold-{judge}"


def upload(judge: str | None = None) -> dict:
    from app.management import langfuse_client as lf
    out = {}
    for j in JUDGES if judge is None else (judge,):
        lf.ensure_dataset(dataset_name(j), description=f"Labelled items for the {j} judge (D-033). Labels carry their "
                                                       "source: human, dev-review, mutation, outcome.")
        with session() as s:
            rows = list(s.scalars(select(GoldItem).where(GoldItem.judge == j, GoldItem.label.is_not(None))))
        n = 0
        for r in rows:
            n += lf.add_dataset_item(dataset_name(j), input={"work": r.input}, expected_output={"label": r.label},
                                     metadata={"labeler": r.labeler, "split": r.split, "source": r.source, "key": r.key},
                                     item_id=hashlib.sha1(f"{j}:{r.key}".encode()).hexdigest()[:32])
        out[j] = n
    lf.flush()
    return out


def status() -> dict:
    out: dict = {}
    with session() as s:
        for r in s.scalars(select(GoldItem)):
            j = out.setdefault(r.judge, {"items": 0, "unlabelled": 0, "by_label": {}})
            j["items"] += 1
            if r.label is None:
                j["unlabelled"] += 1
                continue
            k = f"{r.split}/{r.label}/{r.labeler}"
            j["by_label"][k] = j["by_label"].get(k, 0) + 1
    return out


def main() -> None:
    p = argparse.ArgumentParser(prog="app.evals.gold")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("export").add_argument("--out", required=True)
    lg = sub.add_parser("export-legacy")
    lg.add_argument("--url", required=True)
    lg.add_argument("--out", required=True)
    sub.add_parser("import").add_argument("--file", required=True)
    r = sub.add_parser("review")
    r.add_argument("--judge", required=True, choices=JUDGES)
    r.add_argument("--out", required=True)
    r.add_argument("--limit", type=int)
    lb = sub.add_parser("labels")
    lb.add_argument("--file", required=True)
    lb.add_argument("--labeler", default="dev-review", choices=("dev-review", "human"))
    sub.add_parser("mutate").add_argument("--judge", choices=JUDGES)
    sub.add_parser("outcomes")
    sub.add_parser("upload").add_argument("--judge", choices=JUDGES)
    sub.add_parser("status")
    sub.add_parser("refresh")
    a = p.parse_args()
    if a.cmd == "export":
        print(export(Path(a.out)), "items written")
    elif a.cmd == "export-legacy":
        items = collect_legacy(a.url)
        Path(a.out).write_text(json.dumps(items, ensure_ascii=False, default=str))
        print(len(items), "items written")
    elif a.cmd == "import":
        print(import_file(Path(a.file)))
    elif a.cmd == "review":
        print(review_file(a.judge, Path(a.out), a.limit), "items to review")
    elif a.cmd == "labels":
        print(import_labels(Path(a.file), a.labeler))
    elif a.cmd == "mutate":
        print(mutate(a.judge))
    elif a.cmd == "outcomes":
        print(outcome_labels())
    elif a.cmd == "upload":
        print(upload(a.judge))
    elif a.cmd == "refresh":
        print(refresh_inputs(), "inputs rebuilt")
    else:
        print(json.dumps(status(), indent=2))


if __name__ == "__main__":
    main()
