"""Shared test setup (owned by the main session).

All tests run against the separate `company_test` database, never the real one.
Tables are created once per session. Use the `clean_db` fixture when a test needs
empty core tables.
"""
import os

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://company:company@localhost:5433/company_test")
os.environ["MOCK_WORLD"] = "0"
os.environ.setdefault("MAIL_DRY_RUN", "1")
# Background ingestion and detection stay off; tests call them directly.
os.environ.setdefault("INGEST_AUTO", "0")
os.environ.setdefault("DETECT_AUTO", "0")
# Decision requests go out at once unless a test turns the list (D-038) on.
os.environ.setdefault("DECISION_BATCH_MINUTES", "0")
# D-054: tests written before the hold policy send directly and decide by mail; the HITL tests turn these on.
os.environ.setdefault("MAIL_HOLD_BY_POLICY", "0")
os.environ.setdefault("DECISION_CHANNEL", "mail")
os.environ.setdefault("LESSONS_AUTO", "0")
os.environ.setdefault("DELEGATION_AUTO", "0")
os.environ.setdefault("LEARNING_AUTO", "0")
# Tests never send traces to the real Langfuse project (the live evaluators would score them).
os.environ["LANGFUSE_PUBLIC_KEY"] = ""
os.environ["LANGFUSE_SECRET_KEY"] = ""

import pytest  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.db import Base, create_all, engine  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _tables():
    assert engine.url.database.endswith("_test"), "tests must run against a *_test database"
    # Several sessions share this database. Let one pytest run at a time: the others wait.
    import fcntl
    import tempfile
    lock = open(os.path.join(tempfile.gettempdir(), f"{engine.url.database}.pytest.lock"), "w")  # noqa: SIM115
    fcntl.flock(lock, fcntl.LOCK_EX)
    import app.main  # noqa: F401  (imports every module so all tables are registered)
    create_all()
    yield
    fcntl.flock(lock, fcntl.LOCK_UN)
    lock.close()


@pytest.fixture
def clean_db():
    """Empty every table before the test."""
    with engine.begin() as c:
        names = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
        if names:
            c.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
    from app.runtime import cases  # the registries are data that exists in every company (seeded at startup)
    cases.seed_registry()
    cases.seed_policies()
    from app.knowledge import ingest
    ingest.seed_doc_types()
    from app.detect import detectors
    detectors.seed_detectors()
    yield


@pytest.fixture(autouse=True)
def _mail_checker_passes(request, monkeypatch):
    """The clean-context mail checker calls a model; tests get a passing stub unless marked real_checker."""
    if request.node.get_closest_marker("real_checker"):
        return
    from app.runtime import autonomy

    async def passing(**kw):
        return {"verdict": "pass", "checks": {}, "reasons": "", "cost_usd": 0.0, "trace_id": None}
    monkeypatch.setattr(autonomy, "check", passing)


def pytest_configure(config):
    config.addinivalue_line("markers", "real_checker: run the real mail checker code (its model call is faked in the test)")
