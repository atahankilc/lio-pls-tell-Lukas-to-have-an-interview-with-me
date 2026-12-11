import pytest
from sqlalchemy import select

from app.core.db import session
from app.core.models import Agent, Event, Message
from app.runtime import messaging, scheduler
from app.workspace import sync, tools, watch


def hire(agent_id: str, role: str = "analyst", customer: str | None = "testco", status: str = "active"):
    with session() as s:
        s.add(Agent(id=agent_id, name=agent_id, title=role, role=role, system_prompt="x",
                    scope={"customer": customer} if customer else {}, status=status))


def tasks():
    with session() as s:
        return list(s.scalars(select(Message).where(Message.from_id == "system").order_by(Message.id)))


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    watch.reset()
    monkeypatch.setenv("WORKSPACE_SYNC_MINUTES", "20")
    yield
    watch.reset()


async def test_loop_syncs_and_wakes_scoped_agents(ws, portal):
    hire("analyst-1")
    hire("analyst-2")
    hire("other-customer", customer="elsewhere")
    hire("gone", status="fired")
    hire("ceo", role="ceo", customer=None)
    portal.files = {"a/x.csv": b"k\n1\n", "a/y.pdf": b"%PDF"}

    done = await watch.run_once(now=1_000_000)
    assert done == {"testco": {"added": 2, "changed": 0, "removed": 0}}
    msgs = tasks()
    assert [m.to_id for m in msgs] == ["analyst-1", "analyst-2"]  # one each, CEO not needed
    m = msgs[0]
    assert m.kind == "task" and "- a/x.csv" in m.body and "2 file(s) added" in m.body
    assert "reload automatically" in m.body
    assert m.meta == {"source": "workspace.sync", "customer_id": "testco", "added": 2, "changed": 0, "removed": 0}
    assert messaging.has_wake("analyst-1")  # a system task wakes its recipient
    with session() as s:
        assert len(s.scalars(select(Event).where(Event.type == "workspace.synced")).all()) == 1

    # Not due yet: no portal call at all.
    portal.requests.clear()
    assert await watch.run_once(now=1_000_000 + 60) == {}
    assert portal.requests == []

    # Due, nothing changed: one listing, no message.
    sync.reset()
    assert await watch.run_once(now=1_000_000 + 20 * 60) == {"testco": {"added": 0, "changed": 0, "removed": 0}}
    assert portal.requests == ["/api/v1/files"] and len(tasks()) == 2


async def test_long_change_lists_are_capped(ws, portal):
    hire("analyst-1")
    n = watch.MAX_PATHS_PER_KIND + 7
    portal.files = {f"f/{i:03d}.txt": str(i).encode() for i in range(n)}
    await watch.run_once(now=10_000_000)
    [m] = tasks()
    assert f"{n} file(s) added" in m.body and "... and 7 more" in m.body
    assert m.body.count("\n- f/") == watch.MAX_PATHS_PER_KIND


async def test_ceo_is_told_when_nobody_works_on_the_customer(ws, portal):
    hire("ceo", role="ceo", customer=None)
    hire("busy-elsewhere", customer="elsewhere")
    portal.files = {"new.csv": b"a\n1\n"}
    await watch.run_once(now=10_000_000)
    assert [m.to_id for m in tasks()] == ["ceo"]


async def test_nobody_to_tell_is_fine(ws, portal):
    portal.files = {"new.csv": b"a\n1\n"}
    assert await watch.run_once(now=10_000_000) == {"testco": {"added": 1, "changed": 0, "removed": 0}}
    assert tasks() == []


async def test_customers_without_a_portal_are_left_alone(ws):
    hire("analyst-1")
    (ws[1] / "x.csv").write_text("a\n1\n")
    assert await watch.run_once(now=10_000_000) == {}
    assert tasks() == []


async def test_portal_failure_does_not_break_the_cycle(ws, portal):
    hire("analyst-1")
    portal.token = "rotated"
    assert await watch.run_once(now=10_000_000) == {}
    assert tasks() == []


async def test_agent_sync_tells_colleagues_but_not_itself(ws, portal):
    hire("analyst-1")
    hire("analyst-2")
    portal.files = {"new.csv": b"a\n1\n"}
    out = await tools.sync_workspace(ws[2].__class__(agent_id="analyst-1", customer_id="testco"), tools.SyncArgs())
    assert "+ new.csv" in out
    assert [m.to_id for m in tasks()] == ["analyst-2"]


def test_interval_never_below_the_rate_limit(monkeypatch):
    monkeypatch.setenv("WORKSPACE_SYNC_MINUTES", "0.1")
    assert watch.interval_seconds() == sync.MIN_INTERVAL_SECONDS
    monkeypatch.setenv("WORKSPACE_SYNC_MINUTES", "nonsense")
    assert watch.interval_seconds() == 20 * 60


async def test_loop_only_works_while_the_clock_runs(ws, portal, monkeypatch):
    import asyncio
    calls = []

    async def fake_run_once(now=None):
        calls.append(now)
        return {}

    monkeypatch.setattr(watch, "run_once", fake_run_once)
    monkeypatch.setattr(watch, "TICK_SECONDS", 0.01)
    monkeypatch.setitem(scheduler.state, "running", False)
    watch.start()
    try:
        await asyncio.sleep(0.05)
        assert calls == []
        scheduler.state["running"] = True
        await asyncio.sleep(0.05)
        assert calls
    finally:
        watch.stop()
        scheduler.state["running"] = False
