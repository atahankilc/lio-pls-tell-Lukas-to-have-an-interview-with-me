"""The money ledger: every model call counts, turns or not, without double counting turns."""
from datetime import timedelta

from app.core.db import session
from app.core.models import now
from app.runtime import llm, scheduler
from app.runtime.models import LLMCall, Turn


def test_spend_counts_calls_outside_turns_and_groups_them(clean_db):
    with session() as s:
        # a turn from before the ledger existed counts; turns after it are already in the ledger
        s.add(Turn(agent_id="a", trigger="x", model="openai:gpt", cost_usd=1.0, started_at=now() - timedelta(days=1)))
        s.add(Turn(agent_id="a", trigger="x", model="openai:gpt", cost_usd=5.0, started_at=now() + timedelta(minutes=1)))
    llm._record("openai", "gpt", "ingest-document", None, 0.25)
    llm._record("openai", "gpt", "document-transcription", None, 0.05)
    llm._record("openai", "gpt", "agent-step", "lead-x", 2.0)
    llm._record("openai", "gpt", "worker-step", "lead-x", 0.5)
    llm._record("anthropic", "claude", "mail-check", None, 0.1)
    with session() as s:
        assert s.query(LLMCall).count() == 5
    assert scheduler.spend_by_provider() == {"openai": 3.8, "anthropic": 0.1}
    assert scheduler.spend_by_kind() == {"intake": 0.3, "agents": 2.0, "workers": 0.5, "mail checks": 0.1}
