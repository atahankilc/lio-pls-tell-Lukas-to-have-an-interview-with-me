"""Judge calibration (D-033): a judge version measured against labelled gold items.

    uv run python -m app.evals.calibration run --judge mail_check [--split heldout] [--concurrency 4]
    uv run python -m app.evals.calibration status

A judge version is *calibrated* when, on the held-out split, it fails at least 80 % of the items labelled
fail (TPR) and passes at least 80 % of the items labelled pass (TNR), with at least 20 items of each label.
Until then it still runs, but reports, the overseer and the benchmark do not use its scores. The mail
checker keeps blocking mail while uncalibrated: blocking is the safe direction.

The numbers are also reported per label source (human, dev-review, mutation, outcome), so nobody reads an
agreement with a developer review as agreement with people.
"""
import argparse
import asyncio
import json
import math

from sqlalchemy import select

from app.core.db import session
from app.evals.models import GoldItem, JudgeCalibration

MAIL_JUDGE = "mail_check"
CASE_JUDGE = "finding_supported"
BAR = 0.8
MIN_PER_LABEL = 20


def current_version(judge: str) -> str:
    if judge == MAIL_JUDGE:
        from app.runtime.autonomy import CHECKER_VERSION
        return CHECKER_VERSION
    from app.management.evaluators import list_evaluators
    e = next((e for e in list_evaluators() if e.name == judge), None)
    return str(e.version) if e else "?"


def latest(judge: str, version: str | None = None, split: str = "heldout") -> JudgeCalibration | None:
    """The latest calibration of a judge version on one split. Only held-out runs decide or are reported:
    a dev run is the half the judge was tuned on."""
    version = version or current_version(judge)
    with session() as s:
        return s.scalars(select(JudgeCalibration).where(JudgeCalibration.judge == judge,
                                                        JudgeCalibration.version == version,
                                                        JudgeCalibration.split == split)
                         .order_by(JudgeCalibration.id.desc())).first()


def is_calibrated(judge: str, version: str | None = None) -> bool:
    row = latest(judge, version)
    return bool(row and row.calibrated)


def registry_names() -> set[str]:
    from app.management.evaluators import list_evaluators
    return {e.name for e in list_evaluators()}


def usable_versions() -> dict[str, int]:
    """Evaluator name -> the version whose scores may be used: every active code check at its current
    version; a judge only when its current version is calibrated."""
    from app.management.evaluators import list_evaluators
    out = {}
    for e in list_evaluators(active_only=True):
        if e.kind == "code" or is_calibrated(e.name, str(e.version)):
            out[e.name] = e.version
    return out


# --------------------------------------------------------------------------- asking a judge

async def verdict(judge: str, work: str) -> tuple[str | None, str, float]:
    """One verdict on one gold item: ("pass" | "fail" | None for not applicable, reason, cost)."""
    if judge == MAIL_JUDGE:
        from app.runtime.autonomy import judge_mail
        r = await judge_mail(work, metadata={"calibration": True})
        return r.get("verdict"), str(r.get("reasons", ""))[:500], float(r.get("cost_usd", 0.0))
    from app.management.evaluators import JUDGE_SCHEMA, JUDGE_SYSTEM, list_evaluators
    from app.runtime import llm
    e = next(e for e in list_evaluators() if e.name == judge)
    r = await llm.call(model=e.tier or "junior", system=JUDGE_SYSTEM.format(rubric=e.prompt.strip()),
                       messages=[{"role": "user", "content": f"<work>\n{work}\n</work>"}], name=f"calibration-judge-{e.name}",
                       json_schema=JUDGE_SCHEMA, max_tokens=8000,
                       metadata={"evaluator": e.name, "evaluator_version": e.version, "calibration": True})
    try:
        d = json.loads(r.text)
    except ValueError:
        return None, "unreadable judge output", r.cost_usd
    if not d.get("applicable", True):
        return None, str(d.get("reasoning", ""))[:500], r.cost_usd
    return ("pass" if d.get("passed") else "fail"), str(d.get("reasoning", ""))[:500], r.cost_usd


def wilson_low(k: int, n: int, z: float = 1.96) -> float | None:
    if n == 0:
        return None
    p = k / n
    centre = p + z * z / (2 * n)
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return round((centre - margin) / (1 + z * z / n), 3)


def rates(rows: list[dict]) -> dict:
    """TPR over items labelled fail, TNR over items labelled pass. Not-applicable counts as pass."""
    bad = [r for r in rows if r["label"] == "fail"]
    good = [r for r in rows if r["label"] == "pass"]
    caught = sum(1 for r in bad if r["verdict"] == "fail")
    passed = sum(1 for r in good if r["verdict"] != "fail")
    return {"n_fail": len(bad), "n_pass": len(good),
            "tpr": round(caught / len(bad), 3) if bad else None, "tnr": round(passed / len(good), 3) if good else None,
            "tpr_low": wilson_low(caught, len(bad)), "tnr_low": wilson_low(passed, len(good))}


def passes_bar(r: dict) -> bool:
    return (r["n_fail"] >= MIN_PER_LABEL and r["n_pass"] >= MIN_PER_LABEL and (r["tpr"] or 0) >= BAR
            and (r["tnr"] or 0) >= BAR)


def faithful(g: GoldItem) -> bool:
    """Was the item's input what the judge really read? Mail inputs rebuilt after the fact show the case card as
    it is now, with replies that came later, so a checker reading them sees 'repeats' that were not there
    (checker-v5 passed 88-91 % of good mails on stored inputs, 37-45 % on rebuilt ones). Those are kept as
    labels but not used to calibrate. Nor are items whose blind second label disagreed with the first
    (meta.ambiguous): the rubric does not settle them."""
    meta = g.meta or {}
    return not (meta.get("rebuilt") or ":draft:" in g.key or meta.get("ambiguous"))


def calibrated_from(total: dict, real: dict) -> bool:
    """The bar must hold overall and on labels about real items (not made bad by code). Mutations are easy
    negatives: a judge can catch all of them and none of the real bad items (finding_supported v2 did, 0 of 3)."""
    return passes_bar(total) and passes_bar(real)


async def calibrate(judge: str, split: str = "heldout", concurrency: int = 4) -> dict:
    """Run the current version of a judge on the labelled items of one split and record the result."""
    from app.evals import gold
    from app.management import langfuse_client as lf
    version = current_version(judge)
    with session() as s:
        rows = list(s.scalars(select(GoldItem).where(GoldItem.judge == judge, GoldItem.split == split,
                                                     GoldItem.label.is_not(None))))
    items = [{"key": g.key, "input": g.input, "label": g.label, "labeler": g.labeler}
             for g in rows if faithful(g)]
    unfaithful = len(rows) - len(items)
    if not items:
        return {"judge": judge, "error": f"no labelled {split} items"}
    by_key = {i["key"]: i for i in items}
    results: dict[str, dict] = {}
    gate = asyncio.Semaphore(concurrency)

    async def one(key: str, work: str) -> dict:
        async with gate:
            v, why, cost = await verdict(judge, work)
        results[key] = {"verdict": v, "reason": why, "cost": cost}
        return results[key]

    url = None
    client = lf.client()
    ds_items = [i for i in lf.dataset_items(gold.dataset_name(judge))
                if (getattr(i, "metadata", None) or {}).get("key") in by_key] if client is not None else []
    if client is not None and ds_items:
        async def task(*, item, **_):
            key = item.metadata["key"]
            return await one(key, by_key[key]["input"])

        def agree(*, output, expected_output, **_):
            from langfuse import Evaluation
            label = (expected_output or {}).get("label")
            hit = 1.0 if (output or {}).get("verdict", "pass") == label or (
                (output or {}).get("verdict") is None and label == "pass") else 0.0
            # overall agreement, plus one score per label: their means are TPR (on fail) and TNR (on pass)
            return [Evaluation(name="judge_agrees_with_label", value=hit),
                    Evaluation(name=f"judge_agrees_on_{label}", value=hit)]

        res = await client._run_experiment_async(
            name=f"calibration {judge}", run_name=f"{judge} {version} {split}", data=ds_items, task=task,
            evaluators=[agree], run_evaluators=[], composite_evaluator=None, max_concurrency=concurrency,
            metadata={"judge": judge, "version": version, "split": split},
            description=f"{judge} at {version} against its gold labels ({split})")
        url = getattr(res, "experiment_url", None)
        client.flush()
    missing = [k for k in by_key if k not in results]
    await asyncio.gather(*(one(k, by_key[k]["input"]) for k in missing))
    rows = [{**by_key[k], **results[k]} for k in by_key]
    total = rates(rows)
    per = {lab: rates([r for r in rows if r["labeler"] == lab]) for lab in sorted({r["labeler"] for r in rows})}
    real = rates([r for r in rows if r["labeler"] != "mutation"])
    ok = calibrated_from(total, real)
    detail = [{"key": r["key"], "label": r["label"], "labeler": r["labeler"], "verdict": r["verdict"],
               "reason": r["reason"]} for r in rows]
    cost = round(sum(r["cost"] for r in rows), 4)
    with session() as s:
        s.add(JudgeCalibration(judge=judge, version=version, split=split, calibrated=ok, by_labeler=per,
                               detail={"items": detail}, cost_usd=cost, experiment_url=url, **total))
    from app.core import events
    events.emit("eval.calibrated", judge=judge, version=version, calibrated=ok, tpr=total["tpr"], tnr=total["tnr"],
                n_fail=total["n_fail"], n_pass=total["n_pass"])
    return {"judge": judge, "version": version, "split": split, "calibrated": ok, **total, "by_labeler": per,
            "unfaithful_skipped": unfaithful, "real": real,
            "cost_usd": cost, "experiment_url": url}


# --------------------------------------------------------------------------- status and the alarm

def _pass_rates(judge: str) -> dict:
    """Pass rate of the live judge and the outside signal, last 24 h against the 24 h before."""
    from datetime import timedelta

    from app.core.models import now
    from app.mail.models import MailMessage
    from app.runtime.models import MailCheck
    t = now()
    windows = {"last_24h": (t - timedelta(hours=24), t), "previous_24h": (t - timedelta(hours=48), t - timedelta(hours=24))}
    out = {}
    with session() as s:
        for name, (a, b) in windows.items():
            if judge != MAIL_JUDGE:
                continue
            checks = list(s.scalars(select(MailCheck.verdict).where(MailCheck.stage == "checker",
                                                                    MailCheck.created_at >= a, MailCheck.created_at < b)))
            outs = list(s.scalars(select(MailMessage).where(MailMessage.direction == "out", MailMessage.at >= a,
                                                            MailMessage.at < b)))
            threads = {m.thread_id for m in outs}
            answered = {m.thread_id for m in s.scalars(select(MailMessage).where(
                MailMessage.direction == "in", MailMessage.auto_reply.is_(False), MailMessage.thread_id.in_(threads or {-1}),
                MailMessage.at >= a))}
            out[name] = {"judge_pass_rate": round(checks.count("pass") / len(checks), 3) if checks else None,
                         "threads_answered_rate": round(len(answered) / len(threads), 3) if threads else None}
    return out


def alarm(judge: str) -> str | None:
    """The judge passes more while the outside world does not answer better: say so (never act on it)."""
    r = _pass_rates(judge)
    a, b = r.get("last_24h") or {}, r.get("previous_24h") or {}
    if None in (a.get("judge_pass_rate"), b.get("judge_pass_rate"), a.get("threads_answered_rate"),
                b.get("threads_answered_rate")):
        return None
    if a["judge_pass_rate"] - b["judge_pass_rate"] >= 0.15 and a["threads_answered_rate"] <= b["threads_answered_rate"]:
        return (f"{judge} passes more ({b['judge_pass_rate']:.0%} -> {a['judge_pass_rate']:.0%}) while replies did not "
                f"improve ({b['threads_answered_rate']:.0%} -> {a['threads_answered_rate']:.0%})")
    return None


def status() -> dict:
    from app.evals import gold
    from app.management.evaluators import list_evaluators
    rows = []
    for e in list_evaluators():
        cal = latest(e.name, str(e.version)) if e.kind == "judge" else None
        rows.append({"name": e.name, "kind": e.kind, "version": e.version, "active": e.active,
                     "used": e.active and (e.kind == "code" or bool(cal and cal.calibrated)),
                     "calibration": _cal(cal)})
    mail = latest(MAIL_JUDGE)
    rows.append({"name": MAIL_JUDGE, "kind": "judge (pre-send mail checker)", "version": current_version(MAIL_JUDGE),
                 "active": True, "used": bool(mail and mail.calibrated), "calibration": _cal(mail),
                 "alarm": alarm(MAIL_JUDGE), "pass_rates": _pass_rates(MAIL_JUDGE)})
    return {"evaluators": rows, "gold": gold.status(), "bar": {"tpr": BAR, "tnr": BAR, "min_per_label": MIN_PER_LABEL},
            "reported_split": "heldout",
            "labels_note": ("Label sources: 'dev-review' is a developer-side review by Claude Code subagents that read the "
                            "sources (not people); 'human' is a person's decision on a mail draft; 'mutation' is made bad "
                            "by code; 'outcome' is what happened afterwards. A judge counts as calibrated only if the bar "
                            "holds on the held-out half overall and on labels other than mutations.")}


def _cal(c: JudgeCalibration | None) -> dict | None:
    if c is None:
        return None
    return {"calibrated": c.calibrated, "tpr": c.tpr, "tnr": c.tnr, "tpr_low": c.tpr_low, "tnr_low": c.tnr_low,
            "n_fail": c.n_fail, "n_pass": c.n_pass, "by_labeler": c.by_labeler, "split": c.split,
            "at": c.created_at.isoformat(), "experiment_url": c.experiment_url}


def main() -> None:
    p = argparse.ArgumentParser(prog="app.evals.calibration")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--judge", required=True, choices=(MAIL_JUDGE, CASE_JUDGE))
    r.add_argument("--split", default="heldout", choices=("dev", "heldout"))
    r.add_argument("--concurrency", type=int, default=4)
    sub.add_parser("status")
    a = p.parse_args()
    if a.cmd == "run":
        out = asyncio.run(calibrate(a.judge, a.split, a.concurrency))
    else:
        out = status()
    print(json.dumps(out, indent=2, default=str))


if __name__ == "__main__":
    main()
