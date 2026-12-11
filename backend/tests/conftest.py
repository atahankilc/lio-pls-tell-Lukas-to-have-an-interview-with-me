"""Shared test setup (owned by the main session).

All tests run against the separate `company_test` database, never the real one.
Tables are created once per session. Use the `clean_db` fixture when a test needs
empty core tables.
"""
import os

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://company:company@localhost:5433/company_test")
os.environ["MOCK_WORLD"] = "0"
os.environ.setdefault("MAIL_DRY_RUN", "1")

import pytest  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.db import Base, create_all, engine  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _tables():
    assert engine.url.database.endswith("_test"), "tests must run against a *_test database"
    import app.main  # noqa: F401  (imports every module so all tables are registered)
    create_all()
    yield


@pytest.fixture
def clean_db():
    """Empty every table before the test."""
    with engine.begin() as c:
        names = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
        if names:
            c.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
    yield
