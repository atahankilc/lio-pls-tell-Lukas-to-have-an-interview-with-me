"""Agent runtime: registry, messaging, memory, LLM layer, agent loop, scheduler.

Public interface for other modules (stable signatures, see docs/architecture.md):

    from app.runtime import registry, messaging, llm, memory
    from app.runtime.agent import run_turn
"""
from app.runtime import (  # noqa: F401
    llm,
    memory,
    messaging,
    models,
    registry,
    scheduler,
    tools_builtin,
)
from app.runtime.api import router  # noqa: F401

startup = scheduler.startup
shutdown = scheduler.shutdown
