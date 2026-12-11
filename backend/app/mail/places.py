"""Naming the places mail takes an agent to.

A supplier's place is named from the customer's workspace (its party folder, via
app/workspace/places.py), never from the person we write to. Without a party folder
the name falls back to the counterpart's email domain.
"""
import logging
from pathlib import Path

from sqlalchemy import select

from app.core import events
from app.core.db import session
from app.core.models import Customer, Event

log = logging.getLogger("app.mail")
_TEXT = {".csv", ".tsv", ".txt", ".md", ".json"}
_MAX_BYTES = 256 * 1024
_MAX_DEPTH = 3


def _ws():
    try:
        from app.workspace import files, places
    except ImportError:  # the workspace module is optional
        return None, None
    return files, places


def _customer(customer_id: str | None) -> Customer | None:
    if not customer_id:
        return None
    with session() as s:
        return s.get(Customer, customer_id)


def parties(customer: Customer | None) -> list:
    """Every party folder in the customer's workspace (workspace `Party` objects)."""
    files, places = _ws()
    if customer is None or places is None:
        return []
    try:
        root = files.root_of(customer)
    except (OSError, ValueError):
        return []
    if not root.is_dir():
        return []
    found: dict[str, object] = {}
    stack: list[tuple[Path, int]] = [(root, 0)]
    while stack:
        d, depth = stack.pop()
        for p in sorted(d.iterdir()) if depth < _MAX_DEPTH else []:
            if not p.is_dir() or p.name.startswith("."):
                continue
            rel = p.relative_to(root).as_posix()
            party = places.party_of(customer, rel)
            if party is not None and party.folder == rel:
                found.setdefault(party.key, party)
            else:
                stack.append((p, depth + 1))
    return list(found.values())


def _slug(key: str) -> str:
    from app.mail.service import slug

    return slug(key)


def party_for_key(customer: Customer | None, party_key: str):
    key = _slug(party_key)
    return next((p for p in parties(customer) if p.key == key), None)


def party_for_address(customer: Customer | None, address: str):
    """The party whose own folder (top level, small text files) names this address."""
    files, _ = _ws()
    addr = (address or "").strip().lower()
    if not addr or files is None:
        return None
    root = files.root_of(customer)
    for party in parties(customer):
        for p in sorted((root / party.folder).glob("*")):
            try:
                if p.suffix.lower() in _TEXT and p.is_file() and p.stat().st_size <= _MAX_BYTES \
                        and addr in p.read_bytes().decode("utf-8", errors="ignore").lower():
                    return party
            except OSError:
                continue
    return None


def describe(customer_id: str | None, party_key: str, address: str = "") -> tuple[str, str | None]:
    """(name, country) for a supplier place. Never a person's name."""
    customer = _customer(customer_id)
    party = party_for_key(customer, party_key) if party_key else None
    if party is None and address:
        party = party_for_address(customer, address)
    if party is not None:
        _, places = _ws()
        return party.name, places.country_of(customer, party)
    domain = address.rsplit("@", 1)[-1].lower() if "@" in (address or "") else ""
    return (domain or party_key), None


def _latest(place: str) -> dict | None:
    with session() as s:
        rows = s.scalars(select(Event.payload).where(Event.type == "place.discovered").order_by(Event.id.desc()))
        return next((p for p in rows if (p or {}).get("place") == place), None)


def discover(place: str, *, party_key: str, address: str, agent_id: str | None, customer_id: str | None) -> None:
    """Emit place.discovered for a supplier place the first time we go there."""
    if _latest(place) is not None:
        return
    name, country = describe(customer_id, party_key, address)
    payload = {"place": place, "kind": "supplier", "name": name}
    if country:
        payload["country"] = country
    events.emit("place.discovered", agent_id=agent_id, customer_id=customer_id, **payload)


def repair(customer_id: str | None = None) -> int:
    """Correct supplier places whose latest name or country differs from the workspace. Idempotent."""
    with session() as s:
        seen = list(s.scalars(select(Event).where(Event.type == "place.discovered").order_by(Event.id)))
        customers = [c.id for c in s.scalars(select(Customer))]
    places = {}
    for e in seen:
        if (e.payload or {}).get("kind") == "supplier" and str(e.payload.get("place", "")).startswith("supplier:"):
            places[e.payload["place"]] = (e.payload, e.customer_id)
    fixed = 0
    for place, (payload, cid) in places.items():
        cid = cid or customer_id or (customers[0] if len(customers) == 1 else None)
        customer = _customer(cid)
        party = party_for_key(customer, place.split(":", 1)[1])
        if party is None:
            continue
        _, wsplaces = _ws()
        country = wsplaces.country_of(customer, party)
        if payload.get("name") == party.name and (not country or payload.get("country") == country):
            continue
        fix = {"place": place, "kind": "supplier", "name": party.name} | ({"country": country} if country else {})
        events.emit("place.discovered", customer_id=cid, **fix)
        log.info("mail: corrected %s: %r -> %r", place, payload.get("name"), party.name)
        fixed += 1
    return fixed
