import pytest

from app.management import langfuse_client, performance
from app.runtime import tracing


@pytest.fixture(autouse=True)
def _no_langfuse():
    """Every test starts with Langfuse off and an empty report cache; `use_langfuse` turns a fake on."""
    tracing.set_client(None)
    performance.clear_cache()
    langfuse_client._last_error = ""
    yield
    tracing.reset_client()
    performance.clear_cache()


@pytest.fixture
def use_langfuse():
    def install(fake):
        tracing.set_client(fake)
        performance.clear_cache()
        return fake

    return install
