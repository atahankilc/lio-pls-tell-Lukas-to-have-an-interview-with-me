"""The mail provider behind a small interface, so it can be swapped.

`AgentMailProvider` talks to AgentMail (https://docs.agentmail.to). `FakeProvider`
keeps everything in memory for tests.
"""
import itertools
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parseaddr
from typing import Protocol


class MailProviderError(Exception):
    """The provider refused or failed. The text is safe to show to an agent."""


@dataclass
class InboxInfo:
    inbox_id: str
    address: str
    display_name: str = ""


@dataclass
class SentRef:
    message_id: str
    thread_id: str


@dataclass
class InboundMessage:
    message_id: str
    thread_id: str
    from_address: str
    from_name: str
    to_address: str
    subject: str
    text: str  # the new text only, without quoted history, when the provider can tell
    at: datetime
    in_reply_to: str | None = None
    references: list[str] = field(default_factory=list)


class MailProvider(Protocol):
    name: str

    async def ensure_inbox(self, *, client_id: str, username: str | None, display_name: str) -> InboxInfo:
        """Create the inbox, or return the existing one for this client_id."""

    async def get_inbox(self, inbox_id: str) -> InboxInfo: ...

    async def list_inboxes(self) -> list[InboxInfo]:
        """Every inbox this key can see."""

    async def send(self, inbox_id: str, *, to: str, subject: str, text: str) -> SentRef: ...

    async def reply(self, inbox_id: str, message_id: str, *, text: str) -> SentRef:
        """Reply to a message, keeping the thread."""

    async def fetch_new(self, inbox_id: str, *, after: datetime | None, skip_ids: set[str]) -> list[InboundMessage]:
        """Messages received in this inbox after `after`, oldest first, without `skip_ids`."""


def split_address(raw: str) -> tuple[str, str]:
    """'Jane Doe <jane@x.com>' -> ('Jane Doe', 'jane@x.com'). Address is lower-cased."""
    name, addr = parseaddr(raw or "")
    return name.strip(), addr.strip().lower()


_QUOTE_HEAD = re.compile(r"^(On .{5,200} wrote:|Am .{5,200} schrieb .{0,80}:|-----\s*Original Message\s*-----|From: .+)$",
                         re.IGNORECASE)


def strip_quoted(text: str) -> str:
    """The new text of a reply: drops the quoted history below "On ... wrote:" and "> " lines."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if i and _QUOTE_HEAD.match(line.strip()):
            lines = lines[:i]
            break
    kept = [ln for ln in lines if not ln.lstrip().startswith(">")]
    return "\n".join(kept).strip() or text.strip()


class AgentMailProvider:
    name = "agentmail"
    # Reads per poll are bounded so one busy inbox cannot trip the rate limit.
    MAX_FETCH = 25

    def __init__(self, api_key: str):
        from agentmail import AsyncAgentMail

        self._c = AsyncAgentMail(api_key=api_key)

    async def _call(self, what: str, coro):
        from agentmail.core.api_error import ApiError

        try:
            return await coro
        except ApiError as e:
            raise MailProviderError(f"mail provider failed to {what}: HTTP {e.status_code} {str(e.body)[:300]}") from e
        except Exception as e:  # network errors, timeouts
            raise MailProviderError(f"mail provider failed to {what}: {type(e).__name__}: {str(e)[:300]}") from e

    @staticmethod
    def _inbox(i) -> InboxInfo:
        return InboxInfo(inbox_id=i.inbox_id, address=(getattr(i, "email", None) or i.inbox_id).lower(),
                         display_name=i.display_name or "")

    async def ensure_inbox(self, *, client_id: str, username: str | None, display_name: str) -> InboxInfo:
        from agentmail.inboxes import CreateInboxRequest

        req = CreateInboxRequest(username=username or None, display_name=display_name or None, client_id=client_id)
        return self._inbox(await self._call("create the inbox", self._c.inboxes.create(request=req)))

    async def get_inbox(self, inbox_id: str) -> InboxInfo:
        return self._inbox(await self._call("read the inbox", self._c.inboxes.get(inbox_id)))

    async def list_inboxes(self) -> list[InboxInfo]:
        out: list[InboxInfo] = []
        token = None
        for _ in range(10):
            res = await self._call("list inboxes", self._c.inboxes.list(limit=100, page_token=token))
            out += [self._inbox(i) for i in res.inboxes or []]
            token = res.next_page_token
            if not token:
                break
        return out

    async def send(self, inbox_id: str, *, to: str, subject: str, text: str) -> SentRef:
        r = await self._call("send", self._c.inboxes.messages.send(inbox_id, to=to, subject=subject, text=text))
        return SentRef(r.message_id, r.thread_id)

    async def reply(self, inbox_id: str, message_id: str, *, text: str) -> SentRef:
        r = await self._call("reply", self._c.inboxes.messages.reply(inbox_id, message_id, text=text))
        return SentRef(r.message_id, r.thread_id)

    async def fetch_new(self, inbox_id: str, *, after: datetime | None, skip_ids: set[str]) -> list[InboundMessage]:
        res = await self._call("list messages", self._c.inboxes.messages.list(
            inbox_id, after=after, ascending=True, limit=self.MAX_FETCH))
        own = inbox_id.lower()
        out: list[InboundMessage] = []
        for item in res.messages or []:
            name, addr = split_address(item.from_)
            # The list holds our own sent mail too; the listing has no body, so fetch each new one.
            if item.message_id in skip_ids or addr == own or "sent" in (item.labels or []):
                continue
            m = await self._call("read a message", self._c.inboxes.messages.get(inbox_id, item.message_id))
            text = m.extracted_text or m.text or m.preview or ""
            out.append(InboundMessage(
                message_id=m.message_id, thread_id=m.thread_id, from_address=addr, from_name=name,
                to_address=own, subject=m.subject or "", text=text, at=m.timestamp,
                in_reply_to=m.in_reply_to, references=list(m.references or [])))
        return out


class FakeProvider:
    """In-memory provider for tests. `deliver()` puts a message into the inbox."""

    name = "fake"

    def __init__(self, address: str = "team@fake.test"):
        self.address = address
        self.sent: list[dict] = []
        self.inbound: list[InboundMessage] = []
        self.fail: str | None = None
        self.inboxes: list[InboxInfo] = []
        self.created = 0
        self._n = itertools.count(1)

    async def ensure_inbox(self, *, client_id: str, username: str | None, display_name: str) -> InboxInfo:
        self.created += 1
        info = InboxInfo(self.address, self.address, display_name)
        self.inboxes.append(info)
        return info

    async def list_inboxes(self) -> list[InboxInfo]:
        return list(self.inboxes)

    async def get_inbox(self, inbox_id: str) -> InboxInfo:
        return InboxInfo(inbox_id, inbox_id, "")

    async def send(self, inbox_id: str, *, to: str, subject: str, text: str) -> SentRef:
        if self.fail:
            raise MailProviderError(self.fail)
        n = next(self._n)
        ref = SentRef(f"<m{n}@fake>", f"th{n}")
        self.sent.append({"op": "send", "inbox_id": inbox_id, "to": to, "subject": subject, "text": text,
                          "message_id": ref.message_id, "thread_id": ref.thread_id})
        return ref

    async def reply(self, inbox_id: str, message_id: str, *, text: str) -> SentRef:
        if self.fail:
            raise MailProviderError(self.fail)
        known = {m["message_id"]: m["thread_id"] for m in self.sent} | {m.message_id: m.thread_id for m in self.inbound}
        n = next(self._n)
        ref = SentRef(f"<m{n}@fake>", known.get(message_id, f"th{n}"))
        self.sent.append({"op": "reply", "inbox_id": inbox_id, "reply_to": message_id, "text": text,
                          "message_id": ref.message_id, "thread_id": ref.thread_id})
        return ref

    def deliver(self, from_address: str, subject: str, text: str, *, thread_id: str | None = None,
                from_name: str = "", in_reply_to: str | None = None, at: datetime | None = None) -> InboundMessage:
        n = next(self._n)
        m = InboundMessage(message_id=f"<in{n}@fake>", thread_id=thread_id or f"th-in{n}",
                           from_address=from_address.lower(), from_name=from_name, to_address=self.address,
                           subject=subject, text=text, at=at or datetime.now(UTC), in_reply_to=in_reply_to)
        self.inbound.append(m)
        return m

    async def fetch_new(self, inbox_id: str, *, after: datetime | None, skip_ids: set[str]) -> list[InboundMessage]:
        return [m for m in self.inbound if m.message_id not in skip_ids and (after is None or m.at >= after)]


class ResendInboxProvider:
    """Resend Inboxes (https://resend.com/docs/dashboard/inboxes/introduction) over plain HTTP.

    Resend stores and threads the mail; we poll. A message id on our side is
    "<thread id>:<email id>", because Resend's reply endpoint needs both. A new mail
    goes out as a draft that is sent at once; Resend does not return the thread of a
    new send, so it is looked up among the inbox's sent threads afterwards.
    Sent and received mail both count against the account's daily quota.
    """

    name = "resend"
    counts_received = True  # received mail counts against the daily quota too
    BASE = "https://api.resend.com"
    MAX_THREADS = 25  # threads looked at per poll, newest activity first

    def __init__(self, api_key: str, domain: str, *, client=None):
        import httpx

        self.domain = domain.strip().lower()
        self._addr: dict[str, str] = {}
        self._c = client or httpx.AsyncClient(base_url=self.BASE, timeout=30.0,
                                               headers={"Authorization": f"Bearer {api_key}"})

    async def _req(self, what: str, method: str, path: str, **kw) -> dict:
        import httpx

        try:
            r = await self._c.request(method, path, **kw)
        except httpx.HTTPError as e:
            raise MailProviderError(f"mail provider failed to {what}: {type(e).__name__}: {str(e)[:300]}") from e
        if r.status_code >= 400:
            raise MailProviderError(f"mail provider failed to {what}: HTTP {r.status_code} {r.text[:300]}")
        return r.json() if r.content else {}

    @staticmethod
    def _inbox(d: dict) -> InboxInfo:
        return InboxInfo(inbox_id=d["id"], address=(d.get("email_address") or "").lower(),
                         display_name=d.get("from_name") or d.get("name") or "")

    @staticmethod
    def _at(raw: str | None) -> datetime:
        if not raw:
            return datetime.now(UTC)
        return datetime.fromisoformat(raw)

    async def ensure_inbox(self, *, client_id: str, username: str | None, display_name: str) -> InboxInfo:
        local = re.sub(r"[^a-z0-9._%-]+", "-", (username or client_id).lower()).strip("-.")[:64] or "team"
        address = f"{local}@{self.domain}"
        try:
            await self._req("create the inbox", "POST", "/inboxes",
                            json={"email_address": address, "name": client_id[:64],
                                  "from_name": (display_name or "")[:78] or None})
        except MailProviderError as e:
            if "HTTP 409" not in str(e):  # 409: the address exists already, which is fine
                raise
        return await self.get_inbox(address)

    async def get_inbox(self, inbox_id: str) -> InboxInfo:
        return self._inbox(await self._req("read the inbox", "GET", f"/inboxes/{inbox_id}"))

    async def list_inboxes(self) -> list[InboxInfo]:
        out: list[InboxInfo] = []
        after = None
        for _ in range(10):
            res = await self._req("list inboxes", "GET", "/inboxes",
                                  params={"limit": 100} | ({"after": after} if after else {}))
            data = res.get("data") or []
            out += [self._inbox(d) for d in data]
            if not res.get("has_more") or not data:
                break
            after = data[-1]["id"]
        return out

    async def _thread_of_sent(self, inbox_id: str, email_id: str, to: str, subject: str) -> str:
        """The thread a new send landed in, or "" when Resend has not filed it yet."""
        res = await self._req("list sent threads", "GET", f"/inboxes/{inbox_id}/threads",
                              params={"folders": "sent,inbox", "limit": 10})
        for th in res.get("data") or []:
            if (th.get("subject") or "") != subject or to not in [split_address(a)[1] for a in th.get("to") or []]:
                continue
            emails = await self._req("list thread emails", "GET", f"/inboxes/{inbox_id}/threads/{th['id']}/emails",
                                     params={"limit": 100})
            if any(e.get("id") == email_id for e in emails.get("data") or []):
                return th["id"]
        return ""

    async def send(self, inbox_id: str, *, to: str, subject: str, text: str) -> SentRef:
        draft = await self._req("create a draft", "POST", f"/inboxes/{inbox_id}/drafts",
                                json={"to": [to], "subject": subject, "text": text})
        sent = await self._req("send", "POST", f"/inboxes/{inbox_id}/drafts/{draft['id']}/send", json={})
        email_id = sent["id"]
        try:
            thread = await self._thread_of_sent(inbox_id, email_id, to.lower(), subject)
        except MailProviderError:
            thread = ""  # the mail went out; the reply is matched by its references later
        return SentRef(f"{thread}:{email_id}", thread)

    async def reply(self, inbox_id: str, message_id: str, *, text: str) -> SentRef:
        thread, _, email_id = message_id.partition(":")
        if not thread or not email_id:
            raise MailProviderError(f"cannot reply to {message_id!r}: its thread is not known at the provider")
        sent = await self._req("reply", "POST", f"/inboxes/{inbox_id}/threads/{thread}/emails/{email_id}/reply",
                               json={"text": text})
        return SentRef(f"{thread}:{sent['id']}", thread)

    async def fetch_new(self, inbox_id: str, *, after: datetime | None, skip_ids: set[str]) -> list[InboundMessage]:
        res = await self._req("list threads", "GET", f"/inboxes/{inbox_id}/threads",
                              params={"folders": "inbox,archive", "limit": self.MAX_THREADS})
        if inbox_id not in self._addr:
            self._addr[inbox_id] = (await self.get_inbox(inbox_id)).address
        own = self._addr[inbox_id]
        out: list[InboundMessage] = []
        for th in res.get("data") or []:  # most recently active first
            if after and self._at(th.get("received_at")) < after:
                break
            emails = await self._req("list thread emails", "GET", f"/inboxes/{inbox_id}/threads/{th['id']}/emails",
                                     params={"limit": 100})
            # Our own mail in this thread: a reply is matched to our thread through these.
            ours: list[str] = []
            for e in emails.get("data") or []:  # oldest first
                mid = f"{th['id']}:{e['id']}"
                if e.get("direction") == "outbound":
                    ours += [mid, f":{e['id']}"]
                    continue
                at = self._at(e.get("received_at"))
                if mid in skip_ids or (after and at < after):
                    continue
                name, addr = split_address(e.get("from") or "")
                out.append(InboundMessage(
                    message_id=mid, thread_id=th["id"], from_address=addr, from_name=name, to_address=own,
                    subject=e.get("subject") or th.get("subject") or "", text=strip_quoted(e.get("text") or ""), at=at,
                    in_reply_to=ours[-2] if ours else None, references=list(ours)))
        return sorted(out, key=lambda m: m.at)
