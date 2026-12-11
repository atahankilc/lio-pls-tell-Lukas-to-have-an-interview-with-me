"""Tool contract. Every capability an agent has is a tool registered here.

Define a tool in your module:

    from pydantic import BaseModel, Field
    from app.core.tools import tool, ToolContext

    class ReadFileArgs(BaseModel):
        path: str = Field(description="Path inside the customer's workspace")

    @tool("read_file", "Read a text file from the customer's workspace.", ReadFileArgs)
    async def read_file(ctx: ToolContext, args: ReadFileArgs) -> str:
        ...

Rules:
- Return a string (or something JSON-serialisable). Keep results compact; the model
  pays for every character. Truncate long output and say that you did.
- Raise `ToolError("what went wrong and what to try instead")` for expected failures.
  The message goes back to the model so it can recover.
- Never hardcode customer knowledge (file names, column names, IDs) in a tool.
  Tools are generic capabilities; the agent supplies the specifics.
- Report visible side effects with `ctx.emit(...)` / `ctx.set_state(...)`.
- Pass `mutating=True` for tools that change anything outside the agent's own notes:
  sending email, hiring, changing configs, syncing from the portal. In a dry run
  (experiments that replay work against a candidate config) mutating tools are not
  executed; the runtime returns a "would have done" note instead. Check
  `ctx.dry_run` yourself only if a read-only tool has a side effect worth skipping.
"""
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

from app.core import events


class ToolError(Exception):
    """An expected failure. The text is shown to the model."""


@dataclass
class ToolContext:
    agent_id: str
    customer_id: str | None = None
    case_id: int | None = None
    scope: dict = field(default_factory=dict)  # the agent's scope from its config
    dry_run: bool = False  # True inside experiments: nothing outside may change
    thread_id: str | None = None  # message thread this turn belongs to, if any

    def emit(self, event_type: str, /, **payload: Any) -> dict:
        return events.emit(event_type, agent_id=self.agent_id, customer_id=self.customer_id, **payload)

    def set_state(self, *, location: str | None = None, activity: str | None = None) -> None:
        events.set_agent_state(self.agent_id, location=location, activity=activity)


@dataclass
class ToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]
    fn: Callable[[ToolContext, Any], Awaitable[Any]]
    module: str = ""
    mutating: bool = False

    @property
    def input_schema(self) -> dict:
        schema = self.args_model.model_json_schema()
        schema.pop("title", None)
        return schema


_registry: dict[str, ToolSpec] = {}


def tool(name: str, description: str, args_model: type[BaseModel], *, mutating: bool = False):
    def deco(fn):
        if name in _registry:
            raise RuntimeError(f"tool {name!r} registered twice ({_registry[name].module} and {fn.__module__})")
        _registry[name] = ToolSpec(name, description, args_model, fn, fn.__module__, mutating)
        return fn

    return deco


def get_tool(name: str) -> ToolSpec | None:
    return _registry.get(name)


def all_tools() -> dict[str, ToolSpec]:
    return dict(_registry)
