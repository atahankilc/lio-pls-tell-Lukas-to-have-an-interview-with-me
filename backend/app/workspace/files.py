"""Customers, their workspace folders, and the checksum index of their files.

Nothing here knows what any file means. A workspace is a folder; a file is a
relative path with a SHA-256.
"""
from __future__ import annotations

import fnmatch
import hashlib
import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from sqlalchemy import select

from app.core.config import REPO_ROOT, settings
from app.core.db import session
from app.core.models import Customer, now
from app.core.tools import ToolContext, ToolError
from app.workspace.models import WorkspaceFile

GLOB_CHARS = set("*?[")


# ---------------------------------------------------------------- customers


def add_customer(customer_id: str, name: str, path: str | Path) -> Customer:
    """Create the customer row, or update name and path if it exists."""
    root = Path(path).expanduser()
    if not root.is_absolute():
        root = (Path.cwd() / root).resolve()
    if not root.is_dir():
        raise ValueError(f"workspace folder does not exist: {root}")
    with session() as s:
        c = s.get(Customer, customer_id)
        if c is None:
            c = Customer(id=customer_id, name=name, workspace_path=str(root), profile={})
            s.add(c)
        else:
            c.name, c.workspace_path = name, str(root)
        s.flush()
        return c


def get_customer(customer_id: str) -> Customer:
    with session() as s:
        c = s.get(Customer, customer_id)
    if c is None:
        raise ToolError(f"no customer with id {customer_id!r}")
    return c


def customer_for(ctx: ToolContext) -> Customer:
    """The customer a tool call is about: the agent's scope, or the only one there is."""
    if ctx.customer_id:
        return get_customer(ctx.customer_id)
    with session() as s:
        rows = s.scalars(select(Customer).limit(2)).all()
    if len(rows) == 1:
        return rows[0]
    if not rows:
        raise ToolError("no customer is set up yet")
    raise ToolError("you are not scoped to a customer and there is more than one; ask your manager to set your scope")


def root_of(customer: Customer) -> Path:
    p = Path(customer.workspace_path)
    if not p.is_absolute():
        p = REPO_ROOT / p
    return p.resolve()


def safe_path(customer: Customer, rel: str, *, must_exist: bool = True) -> Path:
    """Resolve a workspace-relative path and refuse anything that leaves the workspace."""
    root = root_of(customer)
    rel = (rel or "").strip().replace("\\", "/").lstrip("/")
    p = (root / rel).resolve()
    if p != root and root not in p.parents:
        raise ToolError(f"path {rel!r} is outside the workspace")
    if must_exist and not p.exists():
        hint = ""
        parent = p.parent
        if parent.is_dir() and (parent == root or root in parent.parents):
            names = sorted(x.name for x in parent.iterdir() if not x.name.startswith("."))[:15]
            hint = f" Folder {rel_of(root, parent) or '.'!r} contains: {', '.join(names)}"
        raise ToolError(f"no such file: {rel!r}.{hint or ' Use list_files to see what exists.'}")
    return p


def rel_of(root: Path, p: Path) -> str:
    return "" if p == root else p.relative_to(root).as_posix()


def has_glob(path: str) -> bool:
    return any(ch in GLOB_CHARS for ch in path)


def iter_files(root: Path):
    """All regular, non-hidden files under root, as (relative posix path, Path)."""
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for fn in sorted(filenames):
            if fn.startswith((".", "~$")):
                continue
            p = Path(dirpath) / fn
            yield p.relative_to(root).as_posix(), p


def match_files(customer: Customer, pattern: str) -> list[str]:
    """Workspace-relative paths matching a glob (`*` does not cross folders, `**` does)."""
    root = root_of(customer)
    pattern = pattern.strip().replace("\\", "/").lstrip("/")
    if ".." in pattern.split("/"):
        raise ToolError("'..' is not allowed in a path")
    out = []
    for p in root.glob(pattern):
        if p.is_file() and not any(part.startswith(".") for part in p.relative_to(root).parts):
            out.append(p.relative_to(root).as_posix())
    return sorted(out)


# ---------------------------------------------------------------- checksums


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def file_sha(customer: Customer, rel: str) -> str:
    """Checksum of one workspace file. Re-hashes only when size or mtime changed,
    and keeps `workspace_files` current as a side effect."""
    p = safe_path(customer, rel)
    rel = rel_of(root_of(customer), p)
    st = p.stat()
    with session() as s:
        row = s.scalar(select(WorkspaceFile).where(WorkspaceFile.customer_id == customer.id, WorkspaceFile.path == rel))
        if row and row.removed_at is None and row.bytes == st.st_size and row.mtime_ns == st.st_mtime_ns:
            return row.sha256
        sha = sha256_file(p)
        _upsert(s, row, customer.id, rel, sha, st.st_size, st.st_mtime_ns)
        return sha


def _upsert(s, row: WorkspaceFile | None, customer_id: str, rel: str, sha: str, size: int, mtime_ns: int) -> str:
    """Returns 'added', 'changed' or 'same'."""
    ts = now()
    if row is None:
        s.add(WorkspaceFile(customer_id=customer_id, path=rel, sha256=sha, bytes=size, mtime_ns=mtime_ns,
                            first_seen=ts, last_changed=ts))
        return "added"
    status = "same"
    if row.removed_at is not None:
        row.removed_at, row.last_changed, status = None, ts, "added"
    elif row.sha256 != sha:
        row.last_changed, status = ts, "changed"
    row.sha256, row.bytes, row.mtime_ns = sha, size, mtime_ns
    return status


@dataclass
class Diff:
    added: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)

    @property
    def counts(self) -> dict[str, int]:
        return {"added": len(self.added), "changed": len(self.changed), "removed": len(self.removed)}

    def __bool__(self) -> bool:
        return bool(self.added or self.changed or self.removed)


def scan(customer: Customer) -> Diff:
    """Bring `workspace_files` in line with what is on disk. Returns what differed."""
    root = root_of(customer)
    if not root.is_dir():
        raise ToolError(f"workspace folder of customer {customer.id!r} does not exist")
    diff = Diff()
    with session() as s:
        rows = {r.path: r for r in s.scalars(select(WorkspaceFile).where(WorkspaceFile.customer_id == customer.id))}
        seen = set()
        for rel, p in iter_files(root):
            seen.add(rel)
            st = p.stat()
            row = rows.get(rel)
            if row and row.removed_at is None and row.bytes == st.st_size and row.mtime_ns == st.st_mtime_ns:
                continue
            status = _upsert(s, row, customer.id, rel, sha256_file(p), st.st_size, st.st_mtime_ns)
            if status != "same":
                getattr(diff, status).append(rel)
        ts = now()
        for rel, row in rows.items():
            if rel not in seen and row.removed_at is None:
                row.removed_at, row.last_changed = ts, ts
                diff.removed.append(rel)
    return diff


def known_files(customer_id: str, include_removed: bool = False) -> list[WorkspaceFile]:
    with session() as s:
        q = select(WorkspaceFile).where(WorkspaceFile.customer_id == customer_id).order_by(WorkspaceFile.path)
        if not include_removed:
            q = q.where(WorkspaceFile.removed_at.is_(None))
        return list(s.scalars(q))


def changed_since(customer_id: str, since: datetime) -> list[WorkspaceFile]:
    with session() as s:
        q = (select(WorkspaceFile)
             .where(WorkspaceFile.customer_id == customer_id, WorkspaceFile.last_changed >= since)
             .order_by(WorkspaceFile.last_changed.desc(), WorkspaceFile.path))
        return list(s.scalars(q))


def filter_paths(paths: list[str], folder: str = "", pattern: str = "") -> list[str]:
    folder = folder.strip().replace("\\", "/").strip("/")
    out = [p for p in paths if not folder or p.startswith(folder + "/")]
    if pattern:
        pat = pattern.strip()
        # A pattern without a slash matches the file name anywhere below the folder.
        out = [p for p in out if fnmatch.fnmatch(p if "/" in pat else p.rsplit("/", 1)[-1], pat)
               or fnmatch.fnmatch(p.lower() if "/" in pat else p.rsplit("/", 1)[-1].lower(), pat.lower())]
    return out


def portal_config(customer_id: str) -> tuple[str, str]:
    """(url, token) of the customer's file portal, or ("", "") when it has none.

    Convention: settings `<id>_portal_url` / `<id>_portal_token`, i.e. the
    environment variables `<ID>_PORTAL_URL` / `<ID>_PORTAL_TOKEN`.
    """
    key = "".join(ch if ch.isalnum() else "_" for ch in customer_id.lower())
    url = getattr(settings, f"{key}_portal_url", "") or os.environ.get(f"{key.upper()}_PORTAL_URL", "")
    token = getattr(settings, f"{key}_portal_token", "") or os.environ.get(f"{key.upper()}_PORTAL_TOKEN", "")
    return url.rstrip("/"), token
