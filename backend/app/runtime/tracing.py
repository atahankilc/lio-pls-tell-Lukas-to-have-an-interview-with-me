"""Langfuse tracing helpers for the runtime (Python SDK v5, OpenTelemetry based).

Conventions are in docs/architecture.md, "Langfuse conventions". In short:

    with agent_turn_trace(agent, trigger="message", case_id=7) as turn:   # one trace per turn
        result = await llm.call(...)            # generation, nested automatically
        with tool_span("read_file", {"path": "..."}) as span:             # tool observation
            span.update(output="...")
        turn.update(output="what the agent did")
    turn.trace_id, turn.trace_url               # for the agent.turn_finished event

Nesting needs no plumbing: the SDK keeps the active observation in an
OpenTelemetry context (a contextvar), so anything opened inside a `with` block,
including across `await` and in tasks started inside it, becomes a child.

With empty Langfuse keys every helper is a no-op: no client is built, nothing is
sent, nothing raises. A failure inside Langfuse never breaks the caller either.
"""
from __future__ import annotations

import hashlib
import logging
import re
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from typing import Any

from app.core.config import settings

log = logging.getLogger(__name__)

_UNSET: Any = object()
_client_cache: Any = _UNSET

# Base64 payloads above this size are not sent to Langfuse; a fingerprint is.
MAX_MEDIA_BASE64_CHARS = 4_000_000


def client() -> Any | None:
    """The process-wide Langfuse client, or None when keys are missing."""
    global _client_cache
    if _client_cache is not _UNSET:
        return _client_cache
    _client_cache = None
    if settings.langfuse_public_key and settings.langfuse_secret_key:
        try:
            from langfuse import Langfuse

            _client_cache = Langfuse(
                public_key=settings.langfuse_public_key,
                secret_key=settings.langfuse_secret_key,
                base_url=settings.langfuse_base_url,
            )
        except Exception:
            log.exception("Langfuse client could not be created; tracing is off")
    return _client_cache


def enabled() -> bool:
    return client() is not None


def set_client(value: Any | None) -> None:
    """Install a client (tests) or None (force off). `reset_client()` undoes it."""
    global _client_cache
    _client_cache = value


def reset_client() -> None:
    global _client_cache
    _client_cache = _UNSET


# --------------------------------------------------------------------------- handles


class Observation:
    """Handle yielded by the context managers. Safe to use when tracing is off."""

    def __init__(self, lf: Any | None = None, obs: Any | None = None) -> None:
        self._lf = lf
        self._obs = obs
        self._url: str | None = None

    @property
    def active(self) -> bool:
        return self._obs is not None

    @property
    def trace_id(self) -> str | None:
        return getattr(self._obs, "trace_id", None)

    @property
    def observation_id(self) -> str | None:
        return getattr(self._obs, "id", None)

    @property
    def trace_url(self) -> str | None:
        """Link to the trace in the Langfuse UI.

        The first lookup in a process asks Langfuse for the project id (one short
        blocking HTTP request, cached by the SDK afterwards).
        """
        if self._url is None and self._lf is not None and self.trace_id:
            try:
                self._url = self._lf.get_trace_url(trace_id=self.trace_id)
            except Exception:
                log.debug("Langfuse trace url lookup failed", exc_info=True)
        return self._url

    @property
    def url(self) -> str | None:
        """Same as `trace_url`."""
        return self.trace_url

    def set_output(self, output: Any, ok: bool = True) -> None:
        """Record a result; `ok=False` marks the observation as an error."""
        if ok:
            self.update(output=output)
        else:
            self.update(output=output, level="ERROR", status_message=str(output)[:500])

    def update(self, **fields: Any) -> None:
        """Set fields on the observation: input, output, metadata, level,
        status_message, and for generations model, usage_details, cost_details."""
        if self._obs is None:
            return
        try:
            self._obs.update(**fields)
        except Exception:
            log.debug("Langfuse update failed", exc_info=True)


def _ascii(value: Any, limit: int = 200) -> str:
    return str(value).encode("ascii", "replace").decode("ascii")[:limit]


def _clean_metadata(metadata: dict | None) -> dict[str, Any]:
    """Propagated metadata: ASCII keys, JSON-encoded values of at most 200 characters."""
    out: dict[str, Any] = {}
    for key, value in (metadata or {}).items():
        if value is None:
            continue
        key = re.sub(r"[^A-Za-z0-9_]", "_", str(key))
        if isinstance(value, bool | int | float):
            out[key] = value
        else:
            out[key] = _ascii(value, 190)
    return out


@contextmanager
def _observe(
    *,
    name: str,
    as_type: str,
    trace_attributes: dict | None = None,
    **fields: Any,
) -> Iterator[Observation]:
    lf = client()
    if lf is None:
        yield Observation()
        return
    stack = ExitStack()
    try:
        if trace_attributes:
            from langfuse import propagate_attributes

            # Entered before the root observation exists, so the root gets them too.
            stack.enter_context(propagate_attributes(**trace_attributes))
        obs = stack.enter_context(
            lf.start_as_current_observation(name=name, as_type=as_type, **fields)
        )
    except Exception:
        log.exception("Langfuse observation %r could not be started", name)
        stack.close()
        yield Observation()
        return
    handle = Observation(lf, obs)
    with stack:
        try:
            yield handle
        except BaseException as exc:
            handle.update(level="ERROR", status_message=f"{type(exc).__name__}: {exc}"[:500])
            raise


def current_trace_id() -> str | None:
    """Trace id of the active observation, if tracing is on and one is open."""
    if client() is None:
        return None
    try:
        # Asked from OpenTelemetry directly: the SDK's own getter logs a warning
        # every time no observation is open, which is the normal case here.
        from opentelemetry import trace as otel_trace

        ctx = otel_trace.get_current_span().get_span_context()
        return format(ctx.trace_id, "032x") if ctx.is_valid else None
    except Exception:  # noqa: BLE001
        return None


# --------------------------------------------------------------------------- public


@contextmanager
def agent_turn_trace(
    agent: Any,
    trigger: str,
    case_id: int | str | None = None,
    thread_id: str | None = None,
    *,
    model: str | None = None,
    customer_id: str | None = None,
    input: Any = None,
    extra_tags: list[str] | None = None,
    extra_metadata: dict | None = None,
) -> Iterator[Observation]:
    """Open the trace for one agent turn. Everything inside nests under it.

    `agent` is an `Agent` row (or anything with id, role, tier, version, scope).
    `model` is the resolved "provider:model"; when omitted it is the agent's own
    override or its tier's model. `customer_id` defaults to `agent.scope["customer"]`.
    The yielded handle has `trace_id`, `trace_url` and `update(input=..., output=...)`.
    """
    agent_id = str(getattr(agent, "id", agent))
    role = getattr(agent, "role", None)
    tier = getattr(agent, "tier", None)
    version = getattr(agent, "version", None)
    scope = getattr(agent, "scope", None) or {}
    customer_id = customer_id or scope.get("customer")
    if model is None:
        model = getattr(agent, "model", None) or getattr(settings, f"tier_{tier}", None)

    if case_id is not None:
        session_id = f"case-{case_id}"
    elif thread_id:
        session_id = str(thread_id)
    else:
        session_id = None

    tags = [f"agent:{agent_id}"]
    if role:
        tags.append(f"role:{role}")
    if tier:
        tags.append(f"tier:{tier}")
    if version is not None:
        tags.append(f"v{version}")
    if customer_id:
        tags.append(f"customer:{customer_id}")
    tags += list(extra_tags or [])

    attributes: dict[str, Any] = {
        "trace_name": "agent-turn",
        "user_id": _ascii(agent_id),
        "tags": [_ascii(t) for t in tags],
        "metadata": _clean_metadata(
            {
                "agent_id": agent_id,
                "agent_version": version,
                "role": role,
                "tier": tier,
                "model": model,
                "trigger": trigger,
                "case_id": case_id,
                **(extra_metadata or {}),
            }
        ),
    }
    if session_id:
        attributes["session_id"] = _ascii(session_id)
    if version is not None:
        attributes["version"] = f"v{version}"

    with _observe(
        name="agent-turn", as_type="agent", trace_attributes=attributes, input=input
    ) as handle:
        yield handle


@contextmanager
def tool_span(name: str, args: Any = None) -> Iterator[Observation]:
    """Record one tool call. Set the result with `span.update(output=...)`;
    an exception leaving the block marks the observation as an error."""
    with _observe(name=name, as_type="tool", input=args) as handle:
        yield handle


@contextmanager
def generation(
    *,
    name: str,
    model: str,
    input: Any,
    agent_id: str | None = None,
    metadata: dict | None = None,
    model_parameters: dict | None = None,
) -> Iterator[Observation]:
    """Record one LLM call (used by `llm.call`).

    Inside an open trace it nests there. Otherwise it becomes its own trace named
    `name`, with `agent_id` in the trace metadata when given.
    """
    obs_metadata = dict(metadata or {})
    if agent_id:
        obs_metadata["agent_id"] = agent_id
    attributes = None
    if current_trace_id() is None:
        attributes = {"trace_name": _ascii(name)}
        if agent_id:
            attributes["metadata"] = _clean_metadata({"agent_id": agent_id})
    with _observe(
        name=name,
        as_type="generation",
        trace_attributes=attributes,
        model=model,
        input=input,
        metadata=obs_metadata or None,
        model_parameters=model_parameters or None,
    ) as handle:
        yield handle


def score(trace_id: str | None, name: str, value: float | str, comment: str | None = None, *,
          metadata: dict | None = None) -> None:
    """Attach a score to a trace. Numeric or categorical (string) value.

    `metadata` should carry `evaluator_version` (D-033): the score name stays the same across versions, so the
    version is what lets Langfuse views group by it instead of pooling versions."""
    lf = client()
    if lf is None or not trace_id:
        return
    try:
        lf.create_score(trace_id=trace_id, name=name, value=value, comment=comment, metadata=metadata)
    except Exception:
        log.exception("Langfuse score %r could not be recorded", name)


def flush() -> None:
    """Send everything buffered. Call before a script exits and at shutdown."""
    lf = client()
    if lf is None:
        return
    try:
        lf.flush()
    except Exception:
        log.exception("Langfuse flush failed")


# ------------------------------------------------------------------- input rendering


def _media(block: dict) -> dict:
    """An image or document block as Langfuse can show it: a base64 data URI, which
    the SDK turns into a media attachment, or a fingerprint when it is too large."""
    data = block.get("data") or ""
    media_type = block.get("media_type", "application/octet-stream")
    out = {k: v for k, v in block.items() if k != "data"}
    out["sha256"] = hashlib.sha256(data.encode()).hexdigest()[:16]
    if len(data) <= MAX_MEDIA_BASE64_CHARS:
        out["data"] = f"data:{media_type};base64,{data}"
    else:
        out["data"] = f"<{len(data)} base64 characters not traced>"
    return out


def render_messages(system: str, messages: list[dict]) -> list[dict]:
    """Chat-shaped trace input: the system prompt and the neutral messages, without
    provider replay state and with media made displayable."""
    out: list[dict] = [{"role": "system", "content": system}] if system else []
    for msg in messages:
        content = msg.get("content")
        if isinstance(content, list):
            content = [
                _media(b) if isinstance(b, dict) and b.get("type") in ("image", "document") else b
                for b in content
            ]
        out.append({"role": msg.get("role"), "content": content})
    return out
