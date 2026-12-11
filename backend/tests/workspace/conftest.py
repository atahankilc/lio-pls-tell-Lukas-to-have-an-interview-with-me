"""Fixtures for workspace tests: a throwaway customer folder, a DuckDB dir in tmp,
a fake model and a fake portal. Nothing touches the real data or the real database."""
import hashlib
import io
import zipfile
from pathlib import Path

import httpx
import openpyxl
import pymupdf
import pytest

from app.core.config import settings
from app.core.tools import ToolContext
from app.runtime import llm
from app.workspace import files, sync

REAL_DATA = settings.data_dir / "acme-data"


def make_text_pdf(path: Path, pages: list[str]) -> None:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(50, 50, 545, 790), text, fontsize=11)
    doc.save(path)
    doc.close()


def make_scanned_pdf(path: Path, pages: list[str]) -> None:
    """Pages that are pictures of text: no text layer."""
    src = pymupdf.open()
    for text in pages:
        page = src.new_page()
        page.insert_textbox(pymupdf.Rect(50, 50, 545, 790), text, fontsize=14)
    out = pymupdf.open()
    for page in src:
        pix = page.get_pixmap(dpi=60)
        new = out.new_page(width=page.rect.width, height=page.rect.height)
        new.insert_image(new.rect, stream=pix.tobytes("png"))
    out.save(path)
    out.close()
    src.close()


def make_png(path: Path, text: str) -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=300, height=200)
    page.insert_text((20, 50), text, fontsize=14)
    page.get_pixmap(dpi=72).save(path)
    doc.close()


def make_xlsx(path: Path, sheets: dict[str, list[list]]) -> None:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    wb.save(path)


@pytest.fixture
def ws(clean_db, tmp_path, monkeypatch):
    """An empty customer workspace. Returns (customer, root, ctx)."""
    root = tmp_path / "files"
    root.mkdir()
    monkeypatch.setenv("WORKSPACE_DB_DIR", str(tmp_path / "duck"))
    sync.reset()
    customer = files.add_customer("testco", "Test Co", root)
    return customer, root, ToolContext(agent_id="tester", customer_id="testco")


class FakeLLM:
    def __init__(self):
        self.calls: list[dict] = []
        self.text = "FAKE TRANSCRIPTION"

    async def __call__(self, **kw):
        self.calls.append(kw)
        text = self.text(kw) if callable(self.text) else self.text
        return llm.LLMResult(text=text, model="fake:model", cost_usd=0.01, stop_reason="end")


@pytest.fixture
def fake_llm(monkeypatch):
    fake = FakeLLM()
    monkeypatch.setattr(llm, "call", fake)
    return fake


class FakePortal:
    """Serves the three portal operations from a dict of path -> bytes."""

    def __init__(self, wrap_folder: str = "export"):
        self.files: dict[str, bytes] = {}
        self.requests: list[str] = []
        self.wrap_folder = wrap_folder
        self.token = "test-token"

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request.url.path)
        if request.headers.get("authorization") != f"Bearer {self.token}":
            return httpx.Response(401, json={"error": "unauthorized"})
        path = request.url.path
        if path == "/api/v1/files":
            listing = [{"path": p, "bytes": len(b), "sha256": hashlib.sha256(b).hexdigest(), "url": ""}
                       for p, b in sorted(self.files.items())]
            return httpx.Response(200, json={"count": len(listing), "files": listing})
        if path == "/api/v1/archive.zip":
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                for p, b in self.files.items():
                    z.writestr(f"{self.wrap_folder}/{p}", b)
            return httpx.Response(200, content=buf.getvalue())
        if path.startswith("/api/v1/files/"):
            rel = path[len("/api/v1/files/"):]
            if rel in self.files:
                return httpx.Response(200, content=self.files[rel])
            return httpx.Response(404, json={"error": "not found"})
        return httpx.Response(404)


@pytest.fixture
def portal(monkeypatch, ws):
    p = FakePortal()
    monkeypatch.setenv("TESTCO_PORTAL_TOKEN", p.token)
    from app.workspace import onboarding
    onboarding.set_source("testco", {"kind": "portal", "url": "https://portal.test", "token_env": "TESTCO_PORTAL_TOKEN"})
    monkeypatch.setattr(sync, "_transport", httpx.MockTransport(p.handler))
    return p
