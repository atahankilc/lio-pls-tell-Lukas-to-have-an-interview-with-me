"""ResendInboxProvider against a fake Resend API (httpx.MockTransport)."""
import json

import httpx
import pytest

from app.mail.provider import MailProviderError, ResendInboxProvider, strip_quoted

INBOX = "ib-1"
ADDR = "chaser@team.example.com"


class FakeResend:
    """Just enough of the Inboxes API: one inbox, threads with emails, drafts that send."""

    def __init__(self):
        self.threads: dict[str, dict] = {}
        self.calls: list[tuple[str, str, dict]] = []
        self.n = 0

    def _id(self, p):
        self.n += 1
        return f"{p}{self.n}"

    def add_thread(self, subject, to, emails, at):
        tid = self._id("th")
        self.threads[tid] = {"id": tid, "subject": subject, "to": to, "received_at": at, "emails": emails,
                             "folder": "inbox"}
        return tid

    def handler(self, req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content) if req.content else {}
        path = req.url.path
        self.calls.append((req.method, path, body))
        parts = path.strip("/").split("/")
        if path == "/inboxes" and req.method == "POST":
            return httpx.Response(409 if body["email_address"] == ADDR and self.n < 0 else 200,
                                  json={"object": "inbox", "id": INBOX})
        if parts[:1] == ["inboxes"] and len(parts) == 2:
            return httpx.Response(200, json={"id": INBOX, "email_address": ADDR, "from_name": "Chaser"})
        if parts[2:] == ["drafts"]:
            did = self._id("dr")
            self.draft = (did, body)
            return httpx.Response(200, json={"id": did})
        if parts[2] == "drafts" and parts[-1] == "send":
            eid = self._id("em")
            _, d = self.draft
            self.add_thread(d["subject"], d["to"], [{"id": eid, "direction": "outbound", "from": ADDR,
                                                     "text": d["text"], "received_at": "2026-12-12T10:00:00Z"}],
                            "2026-12-12T10:00:00Z")
            return httpx.Response(200, json={"id": eid})
        if parts[2:] == ["threads"]:
            data = sorted(self.threads.values(), key=lambda t: t["received_at"], reverse=True)
            return httpx.Response(200, json={"object": "list", "has_more": False,
                                             "data": [{k: v for k, v in t.items() if k != "emails"} for t in data]})
        if parts[2] == "threads" and parts[-1] == "emails":
            return httpx.Response(200, json={"object": "list", "has_more": False,
                                             "data": self.threads[parts[3]]["emails"]})
        if parts[-1] == "reply":
            eid = self._id("em")
            self.threads[parts[3]]["emails"].append({"id": eid, "direction": "outbound", "text": body["text"],
                                                     "received_at": "2026-12-12T12:00:00Z"})
            return httpx.Response(200, json={"id": eid})
        return httpx.Response(404, json={"message": "not found"})


@pytest.fixture
def api():
    fake = FakeResend()
    client = httpx.AsyncClient(base_url="https://api.resend.com", transport=httpx.MockTransport(fake.handler))
    return fake, ResendInboxProvider("k", "team.example.com", client=client)


async def test_send_finds_its_thread_and_reply_uses_it(api):
    fake, p = api
    ref = await p.send(INBOX, to="Jane@Supplier.test", subject="Price check", text="Hello")
    assert ref.thread_id and ref.message_id.startswith(f"{ref.thread_id}:")
    again = await p.reply(INBOX, ref.message_id, text="Any news?")
    assert again.thread_id == ref.thread_id
    assert fake.calls[-1][1].endswith(f"/threads/{ref.thread_id}/emails/{ref.message_id.split(':')[1]}/reply")


async def test_fetch_new_returns_inbound_only_with_our_ids_as_references(api):
    from datetime import UTC, datetime

    fake, p = api
    ref = await p.send(INBOX, to="jane@supplier.test", subject="Price check", text="Hello")
    th = fake.threads[ref.thread_id]
    th["emails"].append({"id": "in1", "direction": "inbound", "from": "Jane Doe <Jane@Supplier.test>",
                         "subject": "Re: Price check", "received_at": "2026-12-12T11:00:00Z",
                         "text": "It is 4.20.\n\nOn Sat, 12 Dec 2026, Chaser wrote:\n> Hello"})
    th["received_at"] = "2026-12-12T11:00:00Z"
    old = fake.add_thread("Old", [ADDR], [{"id": "in0", "direction": "inbound", "from": "x@y.test",
                                            "received_at": "2026-12-01T09:00:00Z", "text": "old"}],
                          "2026-12-01T09:00:00Z")
    msgs = await p.fetch_new(INBOX, after=datetime(2026, 12, 12, 9, tzinfo=UTC), skip_ids=set())
    assert [m.message_id for m in msgs] == [f"{ref.thread_id}:in1"]
    m = msgs[0]
    assert m.from_address == "jane@supplier.test" and m.from_name == "Jane Doe" and m.to_address == ADDR
    assert m.text == "It is 4.20." and ref.message_id in m.references and m.thread_id == ref.thread_id
    assert old not in m.thread_id
    assert await p.fetch_new(INBOX, after=None, skip_ids={f"{ref.thread_id}:in1", f"{old}:in0"}) == []


async def test_reply_without_known_thread_is_refused(api):
    _, p = api
    with pytest.raises(MailProviderError):
        await p.reply(INBOX, ":em9", text="x")


async def test_ensure_inbox_uses_our_domain(api):
    fake, p = api
    info = await p.ensure_inbox(client_id="company-inbox-chaser", username="chaser", display_name="Chaser")
    assert info.address == ADDR and fake.calls[0][2]["email_address"] == ADDR


def test_strip_quoted_keeps_plain_text():
    assert strip_quoted("Just a note.") == "Just a note."
    assert strip_quoted("Yes.\n> quoted") == "Yes."
