import os
import time
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.db import session
from app.core.models import Event
from app.core.tools import ToolContext, ToolError, all_tools
from app.workspace import files, sync, tools
from app.workspace.cli import main as cli_main


def test_tools_are_registered():
    names = set(all_tools())
    assert {"sync_workspace", "list_files", "changed_files", "load_table", "sql", "describe_tables",
            "read_document", "extract_fields"} <= names
    assert all_tools()["sync_workspace"].mutating
    assert not all_tools()["sql"].mutating


def test_cli_adds_customer(clean_db, tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "x.csv").write_text("k,v\n1,2\n")
    assert cli_main(["add-customer", "other", "Other GmbH", str(tmp_path)]) == 0
    c = files.get_customer("other")
    assert c.name == "Other GmbH" and c.workspace_path == str(tmp_path.resolve())
    assert [f.path for f in files.known_files("other")] == ["a/x.csv"]


def test_paths_cannot_leave_the_workspace(ws):
    customer, root, _ = ws
    (root / "ok.txt").write_text("hi")
    assert files.safe_path(customer, "ok.txt").name == "ok.txt"
    for bad in ["../secret", "/etc/passwd", "a/../../x"]:
        with pytest.raises(ToolError):
            files.safe_path(customer, bad)


def test_scan_tracks_added_changed_removed(ws):
    customer, root, _ = ws
    (root / "d").mkdir()
    (root / "d" / "a.csv").write_text("x\n1\n")
    (root / "b.txt").write_text("one")
    (root / ".hidden").write_text("no")
    d = files.scan(customer)
    assert sorted(d.added) == ["b.txt", "d/a.csv"] and not d.changed and not d.removed
    assert not files.scan(customer)

    (root / "b.txt").write_text("two!")
    (root / "d" / "a.csv").unlink()
    d = files.scan(customer)
    assert d.changed == ["b.txt"] and d.removed == ["d/a.csv"] and not d.added
    rows = {f.path: f for f in files.known_files("testco", include_removed=True)}
    assert rows["d/a.csv"].removed_at is not None
    assert rows["b.txt"].last_changed > rows["b.txt"].first_seen


async def test_list_and_changed_files_tools(ws):
    _customer, root, ctx = ws
    (root / "orders").mkdir()
    (root / "docs" / "deep").mkdir(parents=True)
    (root / "orders" / "2024.csv").write_text("a,b\n1,2\n")
    (root / "docs" / "c1.pdf").write_bytes(b"%PDF-1.4 fake")
    (root / "docs" / "deep" / "c2.pdf").write_bytes(b"%PDF-1.4 fake")
    (root / "readme.md").write_text("# hi")

    top = await tools.list_files(ctx, tools.ListFilesArgs())
    assert "4 files" in top and "docs/  2 files (2 pdf)" in top and "orders/  1 files (1 csv)" in top
    assert "readme.md" in top and "c1.pdf" not in top

    docs = await tools.list_files(ctx, tools.ListFilesArgs(folder="docs"))
    assert "docs/c1.pdf" in docs and "docs/deep/  1 files" in docs

    pdfs = await tools.list_files(ctx, tools.ListFilesArgs(pattern="*.pdf"))
    assert "docs/c1.pdf" in pdfs and "docs/deep/c2.pdf" in pdfs and "readme" not in pdfs

    with pytest.raises(ToolError):
        await tools.list_files(ctx, tools.ListFilesArgs(folder="nope"))

    recent = await tools.changed_files(ctx, tools.ChangedFilesArgs(since="1h"))
    assert "4 file(s)" in recent and "+ orders/2024.csv" in recent

    future = (datetime.now(UTC) + timedelta(minutes=5)).isoformat()
    assert "nothing changed" in await tools.changed_files(ctx, tools.ChangedFilesArgs(since=future))
    with pytest.raises(ToolError):
        await tools.changed_files(ctx, tools.ChangedFilesArgs(since="yesterday-ish"))


async def test_portal_sync_downloads_only_what_changed(ws, portal):
    _customer, root, _ctx = ws
    portal.files = {"m/a.csv": b"id,v\n1,2\n", "m/b.csv": b"id\n7\n", "docs/n.txt": b"hello"}

    r = await sync.sync_customer("testco")
    assert r.source == "portal" and r.counts() == {"added": 3, "changed": 0, "removed": 0}
    assert (root / "m" / "a.csv").read_bytes() == portal.files["m/a.csv"]
    assert portal.requests.count("/api/v1/files") == 1 and len(portal.requests) == 4

    # Inside the rate-limit window nothing is asked of the portal.
    portal.requests.clear()
    again = await sync.sync_customer("testco")
    assert not again.fresh and portal.requests == []

    # One file changes, one is added, one disappears: exactly two downloads.
    portal.files["m/a.csv"] = b"id,v\n1,3\n"
    portal.files["m/c.csv"] = b"z\n"
    del portal.files["docs/n.txt"]
    r = await sync.sync_customer("testco", force=True)
    assert (r.added, r.changed, r.removed) == (["m/c.csv"], ["m/a.csv"], ["docs/n.txt"])
    assert sorted(portal.requests) == ["/api/v1/files", "/api/v1/files/m/a.csv", "/api/v1/files/m/c.csv"]
    assert not (root / "docs" / "n.txt").exists()
    assert (root / "m" / "a.csv").read_bytes() == b"id,v\n1,3\n"

    # Nothing changed: one listing request, no downloads.
    portal.requests.clear()
    r = await sync.sync_customer("testco", force=True)
    assert r.counts() == {"added": 0, "changed": 0, "removed": 0} and portal.requests == ["/api/v1/files"]

    with session() as s:
        evs = s.scalars(select(Event).where(Event.type == "workspace.synced").order_by(Event.id)).all()
    assert [e.payload for e in evs] == [{"added": 3, "changed": 0, "removed": 0},
                                        {"added": 1, "changed": 1, "removed": 1},
                                        {"added": 0, "changed": 0, "removed": 0}]
    assert evs[0].customer_id == "testco"


async def test_portal_sync_uses_archive_for_many_files(ws, portal):
    _customer, root, _ctx = ws
    portal.files = {f"bulk/f{i:03d}.txt": f"file {i}".encode() for i in range(sync.ARCHIVE_THRESHOLD + 5)}
    r = await sync.sync_customer("testco")
    assert len(r.added) == sync.ARCHIVE_THRESHOLD + 5 and not r.failed
    assert portal.requests == ["/api/v1/files", "/api/v1/archive.zip"]
    assert (root / "bulk" / "f007.txt").read_text() == "file 7"


async def test_portal_sync_keeps_files_already_on_disk(ws, portal):
    """First in-app sync after a manual download: nothing is fetched again."""
    _customer, root, _ctx = ws
    portal.files = {"a.txt": b"same", "b.txt": b"also same"}
    (root / "a.txt").write_bytes(b"same")
    (root / "b.txt").write_bytes(b"also same")
    r = await sync.sync_customer("testco")
    assert r.counts() == {"added": 0, "changed": 0, "removed": 0} and portal.requests == ["/api/v1/files"]


async def test_portal_sync_refuses_bad_listing_and_bad_paths(ws, portal):
    _customer, root, _ctx = ws
    (root / "keep.txt").write_text("keep")
    with pytest.raises(ToolError):  # empty listing must not wipe the folder
        await sync.sync_customer("testco")
    assert (root / "keep.txt").exists()

    portal.files = {"../escape.txt": b"x", "fine.txt": b"y"}
    r = await sync.sync_customer("testco", force=True)
    assert r.added == ["fine.txt"] and not (root.parent / "escape.txt").exists()

    portal.token = "rotated"
    with pytest.raises(ToolError, match="401"):
        await sync.sync_customer("testco", force=True)


async def test_sync_tool_without_portal_rescans_folder(ws):
    _customer, root, ctx = ws
    (root / "x.csv").write_text("a\n1\n")
    out = await tools.sync_workspace(ctx, tools.SyncArgs())
    assert "1 files" in out and "+ x.csv" in out and "(folder)" in out


async def test_customer_resolution(ws):
    _customer, root, _ctx = ws
    assert files.customer_for(ToolContext(agent_id="t")).id == "testco"  # the only one
    files.add_customer("second", "Second", root)
    with pytest.raises(ToolError):
        files.customer_for(ToolContext(agent_id="t"))
    assert files.customer_for(ToolContext(agent_id="t", customer_id="second")).id == "second"


def test_file_sha_rehashes_only_on_change(ws, monkeypatch):
    customer, root, _ = ws
    p = root / "f.txt"
    p.write_text("v1")
    first = files.file_sha(customer, "f.txt")
    calls = []
    real = files.sha256_file
    monkeypatch.setattr(files, "sha256_file", lambda path: calls.append(path) or real(path))
    assert files.file_sha(customer, "f.txt") == first and calls == []
    p.write_text("v2 longer")
    os.utime(p, (time.time() + 5, time.time() + 5))
    assert files.file_sha(customer, "f.txt") != first and len(calls) == 1
