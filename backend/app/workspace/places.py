"""Where in the world a file belongs: at one supplier, or at the customer.

A workspace often keeps one folder per business partner inside a folder named for
their role ("suppliers/", "vendors/", "Lieferanten/"). Such a folder is a *party
folder*. Its name usually starts with the partner's ID ("<ID>_<Name>"); the ID,
slugged, is the place key, the same key agents use for that partner in email
(`supplier:<key>`, see app/mail/service.py `place_for`).

Nothing here knows a customer. The role words are procurement vocabulary in a few
languages; a customer with another layout sets `profile["party_folders"]`, a map
from a parent folder path to a kind, e.g. {"partners/buy": "supplier"}.
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select

from app.core.db import session
from app.core.models import Customer, Event
from app.workspace import files

# Parent folder name (lower case, contains) -> kind of party inside it.
ROLE_WORDS = {
    "supplier": ("supplier", "vendor", "lieferant", "fournisseur", "proveedor", "fornitor", "dostawc", "leverand"),
}
ID_NAME = re.compile(r"^([A-Za-z]{1,8}[-_]?\d{2,}[A-Za-z]?)[-_ .]+(.+)$")
COUNTRY_HEADERS = re.compile(r"^(country|country_code|country_iso|land|pays|pais|país|paese|kraj)$", re.IGNORECASE)
PROFILE_MAX_BYTES = 64 * 1024


def slug(key: str) -> str:
    """Same as app/mail/service.py `slug`, so both modules name a supplier's place alike."""
    return re.sub(r"[^a-z0-9]+", "-", key.lower()).strip("-")[:80]


def place_id(kind: str, key: str) -> str:
    return f"{kind}:{slug(key)}"


@dataclass
class Party:
    kind: str  # "supplier"
    key: str  # slugged ID (or folder name when it has no ID)
    name: str  # readable name from the folder
    folder: str  # workspace-relative folder path

    @property
    def place(self) -> str:
        return place_id(self.kind, self.key)


def _kind_of_parent(parent_path: str, overrides: dict[str, str]) -> str | None:
    norm = parent_path.strip("/").lower()
    for path, kind in overrides.items():
        if path.strip("/").lower() == norm:
            return kind
    last = norm.rsplit("/", 1)[-1]
    for kind, words in ROLE_WORDS.items():
        if any(w in last for w in words):
            return kind
    return None


def party_of(customer: Customer, rel: str) -> Party | None:
    """The party whose folder holds this path, or None for customer-wide files."""
    parts = [p for p in rel.replace("\\", "/").strip("/").split("/") if p]
    overrides = (customer.profile or {}).get("party_folders") or {}
    # A party folder sits inside a role folder and is not the file itself.
    for i in range(1, len(parts) - 1 + (1 if _is_dir(customer, parts) else 0)):
        kind = _kind_of_parent("/".join(parts[:i]), overrides)
        if not kind:
            continue
        folder = parts[i]
        m = ID_NAME.match(folder)
        key, name = (m.group(1), m.group(2)) if m else (folder, folder)
        name = re.sub(r"[_]+", " ", name).strip() or folder
        if slug(key):
            return Party(kind, slug(key), name, "/".join(parts[: i + 1]))
    return None


def _is_dir(customer: Customer, parts: list[str]) -> bool:
    try:
        return (files.root_of(customer) / "/".join(parts)).is_dir()
    except OSError:
        return False


_country_cache: dict[tuple[str, str], str | None] = {}


def country_of(customer: Customer, party: Party) -> str | None:
    """A country from a small one-record table at the top of the party folder, if there is one."""
    ck = (customer.id, party.folder)
    if ck in _country_cache:
        return _country_cache[ck]
    found = None
    root = files.root_of(customer) / party.folder
    for p in sorted(root.glob("*")) if root.is_dir() else []:
        if p.suffix.lower() not in (".csv", ".tsv", ".txt") or not p.is_file() or p.stat().st_size > PROFILE_MAX_BYTES:
            continue
        found = _country_from_table(p)
        if found:
            break
    _country_cache[ck] = found
    return found


def _country_from_table(p: Path) -> str | None:
    from app.workspace.tables import decode_bytes
    text = decode_bytes(p.read_bytes())[0]
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        return None
    rows = list(csv.reader(io.StringIO(text), dialect))
    rows = [r for r in rows if any(c.strip() for c in r)]
    if len(rows) != 2:  # a profile is one record; a list of many is not about this party alone
        return None
    for h, v in zip(rows[0], rows[1]):
        if COUNTRY_HEADERS.match(h.strip()) and v.strip():
            return v.strip()[:60]
    return None


def already_discovered(place: str) -> bool:
    with session() as s:
        for payload in s.scalars(select(Event.payload).where(Event.type == "place.discovered")):
            if (payload or {}).get("place") == place:
                return True
    return False


def reset() -> None:
    _country_cache.clear()
