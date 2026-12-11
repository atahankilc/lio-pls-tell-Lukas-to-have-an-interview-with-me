"""Keep a customer's workspace folder in step with its file portal.

Protocol (see docs/acme/portal-openapi.json, nothing in it is customer-specific):
`GET /api/v1/files` lists `{path, bytes, sha256}`; `GET /api/v1/files/{path}`
returns one file; `GET /api/v1/archive.zip` returns all of them. We download only
what changed, by checksum. A customer without a portal is synced from its folder.

The portal counts our calls: one listing per sync, one request per changed file,
or a single archive request when many files changed. Syncs are rate-limited.
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import logging
import os
import tempfile
import time
import zipfile
from dataclasses import dataclass, field
from urllib.parse import quote

import httpx
from sqlalchemy import select

from app.core import events
from app.core.db import session
from app.core.models import Customer
from app.core.tools import ToolError
from app.workspace import files
from app.workspace.models import WorkspaceFile

log = logging.getLogger(__name__)

MIN_INTERVAL_SECONDS = 120  # a second sync inside this window returns the last result
ARCHIVE_THRESHOLD = 25  # more changed files than this: fetch the archive once instead
CONCURRENCY = 4
TIMEOUT = httpx.Timeout(120.0, connect=15.0)


@dataclass
class SyncResult:
    customer_id: str
    source: str  # "portal" | "folder"
    added: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    total: int = 0
    requests: int = 0
    fresh: bool = True  # False when this is the remembered result of a recent sync
    at: float = 0.0

    def counts(self) -> dict[str, int]:
        return {"added": len(self.added), "changed": len(self.changed), "removed": len(self.removed)}

    def as_dict(self) -> dict:
        return {"customer_id": self.customer_id, "source": self.source, **self.counts(), "total": self.total,
                "paths": {"added": self.added[:200], "changed": self.changed[:200], "removed": self.removed[:200]},
                "failed": self.failed[:50], "portal_requests": self.requests, "fresh": self.fresh,
                "seconds_ago": round(time.time() - self.at) if self.at else 0}


_last: dict[str, SyncResult] = {}
_locks: dict[str, asyncio.Lock] = {}

# Tests replace this to serve a fake portal.
_transport: httpx.AsyncBaseTransport | None = None


async def sync_customer(customer_id: str, *, force: bool = False, agent_id: str | None = None) -> SyncResult:
    """Sync one customer's workspace and emit `workspace.synced`."""
    customer = files.get_customer(customer_id)
    lock = _locks.setdefault(customer_id, asyncio.Lock())
    async with lock:
        prev = _last.get(customer_id)
        if prev and not force and time.time() - prev.at < MIN_INTERVAL_SECONDS:
            r = SyncResult(**{**prev.__dict__, "fresh": False})
            return r
        url, token = files.portal_config(customer_id)
        if url and token:
            result = await _sync_portal(customer, url, token)
        else:
            diff = await asyncio.to_thread(files.scan, customer)
            result = SyncResult(customer_id, "folder", diff.added, diff.changed, diff.removed)
        result.total = len(files.known_files(customer_id))
        result.at = time.time()
        _last[customer_id] = result
        events.emit("workspace.synced", agent_id=agent_id, customer_id=customer_id, **result.counts())
        return result


async def _sync_portal(customer: Customer, url: str, token: str) -> SyncResult:
    root = files.root_of(customer)
    root.mkdir(parents=True, exist_ok=True)
    result = SyncResult(customer.id, "portal")
    # Baseline: what is on disk right now (catches a first run after a manual download).
    await asyncio.to_thread(files.scan, customer)
    local = {f.path: f for f in files.known_files(customer.id)}
    with session() as s:
        ever_seen = set(s.scalars(select(WorkspaceFile.path).where(WorkspaceFile.customer_id == customer.id)))

    async with httpx.AsyncClient(base_url=url, headers={"Authorization": f"Bearer {token}"}, timeout=TIMEOUT,
                                 transport=_transport, follow_redirects=True) as client:
        try:
            resp = await client.get("/api/v1/files")
            result.requests += 1
            resp.raise_for_status()
            listing = resp.json().get("files", [])
        except (httpx.HTTPError, ValueError) as e:
            raise ToolError(f"could not list files on the portal: {_brief(e)}") from e
        if not listing:
            raise ToolError("the portal returned an empty file list; nothing was changed locally")

        remote: dict[str, dict] = {}
        for f in listing:
            rel = str(f.get("path", "")).replace("\\", "/").lstrip("/")
            if not rel or ".." in rel.split("/") or not f.get("sha256"):
                continue
            remote[rel] = f
        todo = [rel for rel, f in remote.items() if rel not in local or local[rel].sha256 != f["sha256"]]

        got: dict[str, bytes] = {}
        if len(todo) > ARCHIVE_THRESHOLD:
            got = await _from_archive(client, todo, remote, result)
        missing = [rel for rel in todo if rel not in got]
        if missing:
            sem = asyncio.Semaphore(CONCURRENCY)

            async def fetch(rel: str) -> None:
                async with sem:
                    try:
                        r = await client.get("/api/v1/files/" + quote(rel, safe="/"))
                        result.requests += 1
                        r.raise_for_status()
                        got[rel] = r.content
                    except httpx.HTTPError as e:
                        log.warning("download failed for %s: %s", rel, _brief(e))

            await asyncio.gather(*(fetch(rel) for rel in missing))

    def write_all() -> None:
        for rel in todo:
            data = got.get(rel)
            if data is None or hashlib.sha256(data).hexdigest() != remote[rel]["sha256"]:
                result.failed.append(rel)
                continue
            target = (root / rel).resolve()
            if root not in target.parents:
                result.failed.append(rel)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".sync-")
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            os.replace(tmp, target)
            (result.changed if rel in local else result.added).append(rel)
        # Mirror removals, but only of files we were tracking.
        for rel in local:
            if rel not in remote:
                p = (root / rel).resolve()
                if root in p.parents and p.is_file():
                    p.unlink()
                result.removed.append(rel)
        files.scan(customer)

    await asyncio.to_thread(write_all)
    # A file that came back after a removal counts as added; one never seen before too.
    result.added = sorted(result.added)
    result.changed = sorted(r for r in result.changed if r in ever_seen)
    result.removed = sorted(result.removed)
    return result


async def _from_archive(client: httpx.AsyncClient, todo: list[str], remote: dict[str, dict],
                        result: SyncResult) -> dict[str, bytes]:
    """One request for everything. Members are matched to listed paths by suffix,
    because the archive may wrap the files in a top-level folder."""
    try:
        r = await client.get("/api/v1/archive.zip")
        result.requests += 1
        r.raise_for_status()
        zf = zipfile.ZipFile(io.BytesIO(r.content))
    except (httpx.HTTPError, zipfile.BadZipFile) as e:
        log.warning("archive download failed, falling back to single files: %s", _brief(e))
        return {}
    want = set(todo)
    out: dict[str, bytes] = {}
    for info in zf.infolist():
        if info.is_dir():
            continue
        name = info.filename.replace("\\", "/").lstrip("/")
        rel = name if name in want else (name.split("/", 1)[1] if "/" in name else "")
        if rel in want and rel not in out:
            data = zf.read(info)
            if hashlib.sha256(data).hexdigest() == remote[rel]["sha256"]:
                out[rel] = data
    return out


def _brief(e: Exception) -> str:
    if isinstance(e, httpx.HTTPStatusError):
        return f"HTTP {e.response.status_code}"
    return f"{type(e).__name__}: {e}"[:200]


def reset() -> None:
    """Forget remembered results (tests)."""
    _last.clear()
