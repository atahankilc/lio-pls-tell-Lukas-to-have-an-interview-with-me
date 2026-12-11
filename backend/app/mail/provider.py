"""The mail provider behind a small interface, so it can be swapped.

`AgentMailProvider` talks to AgentMail (https://docs.agentmail.to). `FakeProvider`
keeps everything in memory for tests.
"""
import itertools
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
