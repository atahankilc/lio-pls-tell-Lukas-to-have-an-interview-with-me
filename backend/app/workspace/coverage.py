"""How much of a customer's data the company has looked at, and what is new since.

`record_open()` is called by the tools whenever an agent reads a document or loads a
table. `coverage()` puts that next to the file index, the loaded tables, the data
drops and the knowledge the agents wrote down, so the world can show raw files
turning into understood ones.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta

from sqlalchemy import func, select

from app.core.db import session
from app.core.models import Customer, Event, Memory, now
from app.workspace import files, places, tables
from app.workspace.models import DocumentCache, WorkspaceFile, WorkspaceOpen

INITIAL_INDEX_SLACK = timedelta(minutes=2)  # files seen this soon after the first index count as the starting set


def subject_place(customer: Customer, path: str) -> str:
    """The place a file belongs to: supplier:<key>, customer:<id>, or archive for a pattern."""
    path = (path or "").strip().replace("\\", "/").lstrip("/")
    if not path or files.has_glob(path):
        return "archive"
    party = places.party_of(customer, path)
    return party.place if party else f"customer:{customer.id}"


def record_open(customer_id: str, path: str, sha256: str, how: str, agent_id: str | None) -> bool:
    """Note that an agent opened this file version. True if no agent had opened this version before."""
    with session() as s:
        rows = s.scalars(select(WorkspaceOpen).where(
            WorkspaceOpen.customer_id == customer_id, WorkspaceOpen.path == path,
            WorkspaceOpen.sha256 == sha256)).all()
        mine = next((r for r in rows if r.how == how), None)
        if mine:
            mine.count += 1
            mine.last_at = now()
        else:
            s.add(WorkspaceOpen(customer_id=customer_id, path=path, sha256=sha256, how=how, agent_id=agent_id))
    return not rows


def backfill_from_cache() -> int:
    """Once: reads made before opens were recorded exist only in the document cache.
    Copy them for every customer that has no opens yet. Returns rows added."""
    added = 0
    with session() as s:
        have = set(s.scalars(select(WorkspaceOpen.customer_id).distinct()))
        for c in s.scalars(select(DocumentCache).order_by(DocumentCache.id)):
            if c.customer_id in have or not c.path:
                continue
            exists = s.scalar(select(WorkspaceOpen.id).where(
                WorkspaceOpen.customer_id == c.customer_id, WorkspaceOpen.path == c.path,
                WorkspaceOpen.sha256 == c.sha256, WorkspaceOpen.how == c.kind))
            if not exists:
                s.add(WorkspaceOpen(customer_id=c.customer_id, path=c.path, sha256=c.sha256, how=c.kind,
                                    first_at=c.created_at, last_at=c.created_at))
                s.flush()
                added += 1
    return added


def _group_of(customer: Customer, path: str) -> tuple[str, str]:
    """('place', place id) for a supplier's file, else ('folder', its folder up to two levels)."""
    party = places.party_of(customer, path)
    if party:
        return "place", party.place
    parts = path.split("/")[:-1]
    return "folder", "/".join(parts[:2]) or "(top)"


def coverage(customer: Customer) -> dict:
    cid = customer.id
    with session() as s:
        current = list(s.scalars(select(WorkspaceFile).where(
            WorkspaceFile.customer_id == cid, WorkspaceFile.removed_at.is_(None))))
        opens = list(s.scalars(select(WorkspaceOpen).where(WorkspaceOpen.customer_id == cid)))
        syncs = list(s.scalars(select(Event).where(Event.type == "workspace.synced", Event.customer_id == cid)
                               .order_by(Event.id.desc()).limit(200)))
        kb = s.scalar(select(func.count(Memory.id)).where(Memory.customer_id == cid, Memory.agent_id.is_(None)))
        mem = s.scalar(select(func.count(Memory.id)).where(Memory.customer_id == cid, Memory.agent_id.is_not(None)))
        mem_agents = s.scalar(select(func.count(func.distinct(Memory.agent_id))).where(
            Memory.customer_id == cid, Memory.agent_id.is_not(None)))
        from app.knowledge.models import Claim, Document
        indexed = set(s.execute(select(Document.path, Document.checksum).where(
            Document.customer_id == cid, Document.status == "indexed")).all())
        claims = s.scalar(select(func.count(Claim.id)).where(Claim.customer_id == cid, Claim.status == "active"))

    # What was opened, by path: the versions and how.
    opened_sha: dict[str, set[str]] = defaultdict(set)
    read_paths, table_paths = set(), set()
    last_open: dict[str, datetime] = {}
    # Read at ingestion (D-029): every indexed version counts as read, like an agent's own read.
    for path, sha in indexed:
        opened_sha[path].add(sha)
        read_paths.add(path)
    for o in opens:
        opened_sha[o.path].add(o.sha256)
        (table_paths if o.how == "table" else read_paths).add(o.path)
        last_open[o.path] = max(last_open.get(o.path, o.last_at), o.last_at)
    loaded = tables.list_tables(customer)
    for t in loaded:
        for path in t.files or _expand_quietly(customer, t.source):
            table_paths.add(path)
            opened_sha[path]  # opened, version unknown for tables loaded before file lists were kept

    baseline = min((f.first_seen for f in current), default=None)
    groups: dict[tuple[str, str], dict] = {}

    def group(key: tuple[str, str]) -> dict:
        if key not in groups:
            kind, gid = key
            groups[key] = {"kind": kind, "id": gid, "files": 0, "bytes": 0, "read": 0, "loaded": 0,
                           "opened": 0, "unseen": 0, "stale": 0, "tables": []}
        return groups[key]

    totals = {"files": 0, "bytes": 0, "read": 0, "loaded": 0, "opened": 0, "unseen": 0, "stale": 0}
    for f in current:
        g = group(_group_of(customer, f.path))
        is_read, is_loaded = f.path in read_paths, f.path in table_paths
        is_opened = is_read or is_loaded
        versions = opened_sha.get(f.path, set())
        # Opened before, but the file changed since: what was learned may be out of date.
        stale = is_opened and bool(versions) and f.sha256 not in versions and not (
            f.path in last_open and last_open[f.path] >= f.last_changed)
        # New or changed since the start, and no agent has looked at this version.
        arrived_later = baseline is not None and f.last_changed > baseline + INITIAL_INDEX_SLACK
        unseen = stale or (arrived_later and not is_opened)
        for d in (g, totals):
            d["files"] += 1
            d["bytes"] += f.bytes
            d["read"] += is_read
            d["loaded"] += is_loaded
            d["opened"] += is_opened
            d["unseen"] += unseen
            d["stale"] += stale

    table_list = []
    for t in loaded:
        srcs = t.files or _expand_quietly(customer, t.source)
        entry = {"name": t.name, "rows": t.rows, "source": t.source, "sheet": t.sheet, "files": srcs[:50],
                 "file_count": len(srcs), "place": subject_place(customer, t.source)}
        table_list.append(entry)
        for key in {_group_of(customer, p) for p in srcs}:
            if key in groups:
                groups[key]["tables"].append({"name": t.name, "rows": t.rows})

    for d in [*groups.values(), totals]:
        d["understood"] = round(d["opened"] / d["files"], 3) if d["files"] else 0.0

    last_sync = syncs[0] if syncs else None
    drop = next((e for e in syncs if any((e.payload or {}).get(k) for k in ("added", "changed", "removed"))), None)
    place_names = _place_names(customer, [g for g in groups.values() if g["kind"] == "place"])
    for g in groups.values():
        if g["kind"] == "place":
            g["name"] = place_names.get(g["id"], g["id"])

    return {
        "customer_id": cid,
        "totals": totals,
        "folders": sorted((g for g in groups.values() if g["kind"] == "folder"), key=lambda g: g["id"]),
        "places": sorted((g for g in groups.values() if g["kind"] == "place"), key=lambda g: g["id"]),
        "tables": table_list,
        "last_sync": last_sync.ts.isoformat() if last_sync else None,
        "last_drop": ({"at": drop.ts.isoformat(), **{k: drop.payload.get(k, 0) for k in ("added", "changed", "removed")}}
                      if drop else None),
        "knowledge": {"kb_entries": (kb or 0) + (claims or 0), "agent_memories": mem or 0,
                      "agents_with_memories": mem_agents or 0, "claims": claims or 0, "indexed": len(indexed)},
    }


def _expand_quietly(customer: Customer, source: str) -> list[str]:
    try:
        return tables._expand(customer, source)
    except Exception:  # noqa: BLE001  a vanished source just has no files now
        return []


def _place_names(customer: Customer, place_groups: list[dict]) -> dict[str, str]:
    """Readable names for supplier places, from the folder of one of their files."""
    out: dict[str, str] = {}
    if not place_groups:
        return out
    wanted = {g["id"] for g in place_groups}
    for f in files.known_files(customer.id):
        party = places.party_of(customer, f.path)
        if party and party.place in wanted and party.place not in out:
            out[party.place] = party.name
    return out
