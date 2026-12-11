"""DEV ONLY: synthetic traces to exercise the reports before real agents have run.

    cd backend
    uv run python -m app.management.synthetic create     # a handful of fake turns in Langfuse
    uv run python -m app.management.synthetic report     # what the performance layer reads back
    uv run python -m app.management.synthetic evaluate   # code evaluators write scores to them
    uv run python -m app.management.synthetic delete     # remove every synthetic trace

The traces follow the runtime's conventions (they are written with its own tracing
helpers) and are fenced twice: the tag `synthetic`, and agent ids that start with
`synthetic-`. Reports leave them out unless such an agent id is asked for. Nothing is
written to the database. The content is invented and generic; no customer data. Delete
them before real runs.
"""
from __future__ import annotations

import asyncio
import json
import sys
import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from app.management import langfuse_client as lf
from app.runtime import tracing

AGENT_ID = f"{lf.SYNTHETIC_PREFIX}analyst"
# (version, tier, model, cost of one model call, whether this turn has a flaw)
PLAN = [(1, "mid", "synthetic-model-large", 0.040, False), (1, "mid", "synthetic-model-large", 0.050, False),
        (1, "mid", "synthetic-model-large", 0.045, True), (2, "junior", "synthetic-model-small", 0.008, False),
        (2, "junior", "synthetic-model-small", 0.009, False), (2, "junior", "synthetic-model-small", 0.010, True)]


def _turn(i: int, version: int, tier: str, model: str, cost: float, flawed: bool) -> str | None:
    agent = SimpleNamespace(id=AGENT_ID, role="synthetic_analyst", tier=tier, version=version, scope={}, model=model)
    evidence = [{"source": "orders table, row 17", "quote": "unit price 4.65"},
                {"source": "" if flawed else "contract document, section 3", "quote": "agreed unit price 4.20"}]
    body = ("Dear [Name], please confirm." if flawed else
            "Dear Sir or Madam, our order 1001 was invoiced at a unit price of 4.65 while the framework contract of "
            "March sets 4.20 for this part. Could you please confirm by Friday that the invoice will be corrected to "
            "the contract price? Kind regards, Procurement team")
    from langfuse import propagate_attributes

    # Tags merge with the ones the turn trace sets.
    with (propagate_attributes(tags=[lf.SYNTHETIC_TAG]),
          tracing.agent_turn_trace(agent, "duty", thread_id=f"synthetic-{i}", model=model,
                                   input="Check recent orders against contract prices.") as turn):
        for step in range(2):
            with tracing.generation(name="agent-step", model=model, input=[{"role": "user", "content": "..."}],
                                    agent_id=AGENT_ID, metadata={"step": step}) as gen:
                time.sleep(0.05)
                gen.update(output="(synthetic)", usage_details={"input": 1200 + 300 * step, "output": 180},
                           cost_details={"input": cost * 0.7, "output": cost * 0.3, "total": cost})
        with tracing.tool_span("sql", {"query": "select 1"}) as sp:
            sp.set_output("unknown column" if flawed else "1 row", ok=not flawed)
        with tracing.tool_span("open_case", {"type": "price_above_contract", "title": "Paid above contract price",
                                             "summary": "Order invoiced at 4.65, contract says 4.20.",
                                             "evidence": evidence, "value_amount": 450.0, "value_currency": "EUR"}) as sp:
            sp.set_output("case #1 opened")
        with tracing.tool_span("send_email", {"to": "supplier@example.com", "subject": "Invoice price for order 1001",
                                              "body": body}) as sp:
            sp.set_output("sent")
        turn.update(output="Opened one case and asked the supplier to correct the invoice.")
        return turn.trace_id


def create() -> list[str]:
    ids = [_turn(i, *row) for i, row in enumerate(PLAN)]
    tracing.flush()
    return [i for i in ids if i]


def _since() -> datetime:
    return datetime.now(UTC) - timedelta(days=7)


def report() -> dict:
    from app.management import performance

    performance.clear_cache()
    data = lf.window(AGENT_ID, _since())
    stats = [performance.TurnStat(key=t["trace_id"], agent_id=AGENT_ID, version=t["version"], tier=t["tier"],
                                  status=t["status"], latency_s=t["latency_s"], cost_usd=t["cost_usd"],
                                  input_tokens=t["input_tokens"], output_tokens=t["output_tokens"],
                                  llm_calls=t["llm_calls"], tool_calls=t["tool_calls"], tool_errors=t["tool_errors"],
                                  trace_id=t["trace_id"], source="langfuse") for t in data["turns"]]
    per_turn: dict[str, dict[str, float]] = {}
    for sc in lf.scores(since=_since()):
        if isinstance(sc["value"], int | float) and sc["trace_id"]:
            per_turn.setdefault(sc["trace_id"], {})[sc["name"]] = float(sc["value"])
    return {f"v{v}": performance.summarise([s for s in stats if s.version == v], per_turn)
            for v in sorted({s.version for s in stats if s.version is not None})} | {"langfuse": lf.status()}


async def evaluate() -> dict:
    """Apply the code checks to the synthetic traces and write the scores (no database, no judges)."""
    from app.management import evaluators as evals

    written = 0
    for t in lf.window(AGENT_ID, _since())["turns"]:
        detail = lf.trace_detail(t["trace_id"]) or {}
        rec = evals.TurnRecord(key=t["trace_id"], agent_id=AGENT_ID, status=t["status"], trace_id=t["trace_id"],
                               tool_calls=detail.get("tool_calls", []))
        for name, (check, _) in evals.CODE_CHECKS.items():
            value, comment = check(rec)
            if value is not None and lf.create_score(t["trace_id"], name, value, comment, score_id=f"{t['trace_id']}-{name}"):
                written += 1
    lf.flush()
    return {"scores_written": written}


def delete() -> int:
    rows, _ = lf.observations(since=_since(), tags=[lf.SYNTHETIC_TAG], max_items=5000)
    more, _ = lf.observations(user_id=AGENT_ID, since=_since(), max_items=5000)
    ids = sorted({r["trace_id"] for r in rows + more if r["trace_id"]})
    return len(ids) if lf.delete_traces(ids) else 0


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if not lf.enabled():
        print("Langfuse keys are not set (LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY); nothing to do.")
        return
    if cmd == "create":
        ids = create()
        print(f"created {len(ids)} synthetic traces for {AGENT_ID}; they are queryable after about 30 seconds")
    elif cmd == "report":
        print(json.dumps(report(), indent=2, default=str))
    elif cmd == "evaluate":
        print(json.dumps(asyncio.run(evaluate()), indent=2))
    elif cmd == "delete":
        print(f"deleted {delete()} synthetic traces")
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
