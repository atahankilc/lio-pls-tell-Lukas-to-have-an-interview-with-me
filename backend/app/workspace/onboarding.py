"""Customers and where their files come from.

A customer's source lives on its row, in `profile["source"]`:

    {"kind": "folder"}                                   files are already in workspace_path
    {"kind": "portal", "url": "https://...", "token_env": "SOME_TOKEN"}

The token itself never goes into the database: `token_env` names the variable in
the environment (or the repo .env) that holds it. Adding a customer is data, not
code: `onboard()` creates the row, fetches or indexes its files, tells the world
(`customer.onboarded`) and gives the CEO a task to staff it.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import select

from app.core import events
from app.core.config import REPO_ROOT, settings
from app.core.db import session
from app.core.models import Agent, Customer
from app.core.tools import ToolError
from app.runtime import messaging

KINDS = ("folder", "portal")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
ENV_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,80}$")
CEO_ROLE = "ceo"


class OnboardingError(ValueError):
    """The request cannot be carried out; the message says why."""


# ---------------------------------------------------------------- secrets and sources


def secret(name: str) -> str:
    """The value of an environment variable, also looked up in the repo .env."""
    if not name:
        return ""
    value = os.environ.get(name)
    if value:
        return value
    env_file = REPO_ROOT / ".env"
    if env_file.is_file():
        return (dotenv_values(env_file).get(name) or "").strip()
    return ""


def source_of(customer: Customer) -> dict:
    src = (customer.profile or {}).get("source") or {}
    return dict(src) if isinstance(src, dict) else {}


def portal_of(customer: Customer) -> tuple[str, str]:
    """(url, token) of the customer's portal, or ("", "") if it has none or no token is set."""
    src = source_of(customer)
    if src.get("kind") != "portal":
        return "", ""
    url = str(src.get("url") or "").rstrip("/")
    token = secret(str(src.get("token_env") or ""))
    return (url, token) if url and token else ("", "")


def legacy_source(customer_id: str) -> dict:
    """What the old convention (<ID>_PORTAL_URL / <ID>_PORTAL_TOKEN) says about a customer."""
    prefix = re.sub(r"[^A-Z0-9]+", "_", customer_id.upper())
    url = secret(f"{prefix}_PORTAL_URL")
    token_env = f"{prefix}_PORTAL_TOKEN"
    if url and secret(token_env):
        return {"kind": "portal", "url": url.rstrip("/"), "token_env": token_env}
    return {"kind": "folder"}


def migrate_sources() -> list[str]:
    """Give every customer without a source one, from the old convention. Returns the ids changed."""
    changed = []
    with session() as s:
        for c in s.scalars(select(Customer)):
            if source_of(c).get("kind") in KINDS:
                continue
            c.profile = {**(c.profile or {}), "source": legacy_source(c.id)}
            changed.append(c.id)
    return changed


def set_source(customer_id: str, source: dict) -> None:
    with session() as s:
        c = s.get(Customer, customer_id)
        if c is None:
            raise OnboardingError(f"no customer {customer_id!r}")
        c.profile = {**(c.profile or {}), "source": source}


# ---------------------------------------------------------------- onboarding


def validate(customer_id: str, name: str, source: dict) -> tuple[dict, Path]:
    """Check a request and return (the source to store, the workspace folder)."""
    if not ID_RE.match(customer_id or ""):
        raise OnboardingError("id must be 2 to 63 characters: lower-case letters, digits and dashes")
    if not (name or "").strip():
        raise OnboardingError("name is required")
    kind = (source or {}).get("kind")
    if kind not in KINDS:
        raise OnboardingError(f"source.kind must be one of {', '.join(KINDS)}")
    if kind == "folder":
        raw = str(source.get("path") or "").strip()
        if not raw:
            raise OnboardingError("source.path is required for a folder source")
        root = Path(raw).expanduser()
        root = root if root.is_absolute() else (REPO_ROOT / root)
        root = root.resolve()
        if not root.is_dir():
            raise OnboardingError(f"folder does not exist: {raw}")
        return {"kind": "folder"}, root
    url = str(source.get("url") or "").strip().rstrip("/")
    token_env = str(source.get("token_env") or "").strip()
    if not url.startswith(("https://", "http://")):
        raise OnboardingError("source.url must be an http(s) URL")
    if "token" in source:
        raise OnboardingError("never send the token itself; put it in .env and pass its variable name as token_env")
    if not ENV_NAME_RE.match(token_env):
        raise OnboardingError("source.token_env must name an environment variable, e.g. NEWCO_PORTAL_TOKEN")
    if not secret(token_env):
        raise OnboardingError(f"{token_env} is not set; add it to .env (or the environment) first")
    raw = str(source.get("path") or "").strip()
    root = Path(raw).expanduser() if raw else settings.data_dir / f"{customer_id}-data"
    root = (root if root.is_absolute() else REPO_ROOT / root).resolve()
    return {"kind": "portal", "url": url, "token_env": token_env}, root


async def onboard(customer_id: str, name: str, source: dict, *, by: str = "human") -> dict:
    """Register a customer, bring in its files, announce it and ask the CEO to staff it."""
    from app.workspace import files, sync  # here to keep the import graph flat

    stored, root = validate(customer_id, name, source)
    with session() as s:
        if s.get(Customer, customer_id) is not None:
            raise OnboardingError(f"customer {customer_id!r} already exists")
    if stored["kind"] == "portal":
        root.mkdir(parents=True, exist_ok=True)
    with session() as s:
        s.add(Customer(id=customer_id, name=name.strip(), workspace_path=str(root), profile={"source": stored}))

    try:
        result = await sync.sync_customer(customer_id, force=True)
    except ToolError as e:
        # The row stays, so the customer can be synced again once the portal answers.
        raise OnboardingError(f"customer {customer_id!r} was registered but its files could not be fetched: {e}") from e
    n = len(files.known_files(customer_id))
    events.emit("customer.onboarded", customer_id=customer_id, name=name.strip(), files=n,
                source=stored["kind"], by=by)
    from app.runtime import roles  # D-028: every customer gets an account lead from the role template
    lead = roles.ensure_account_lead(customer_id)
    ceo = None if lead else _ceo()
    if ceo:
        messaging.send_message("system", ceo, f"New customer {name.strip()} ({customer_id}): {n} files. Staff it.",
                               kind="task", meta={"source": "customer.onboarded", "customer_id": customer_id})
    return {"id": customer_id, "name": name.strip(), "workspace_path": str(root), "source": stored, "files": n,
            "sync": result.counts(), "ceo_told": bool(ceo), "account_lead": lead}


def _ceo() -> str | None:
    with session() as s:
        rows = s.scalars(select(Agent).where(Agent.status == "active")).all()
    for a in rows:
        if a.id == CEO_ROLE or a.role == CEO_ROLE:
            return a.id
    return None
