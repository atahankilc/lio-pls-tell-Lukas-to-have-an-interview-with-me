"""Doubled closings, and who reviews agent mail: the author's manager, by the org chart."""
import pytest
from sqlalchemy import select

from app.core.db import session
from app.core.models import Event, Message
from app.mail import service
from app.mail.config import cfg
from app.mail.models import MailDraft
from app.runtime import registry
from app.runtime.registry import AgentSpec
from tests.mail.test_mail import SUPPLIER, call, ctx, world  # noqa: F401  (fixture)


def hire(id_, manager=None, tier="mid", **scope):
    return registry.hire_agent(AgentSpec(id=id_, name=id_.title(), title=f"{id_} title", role=id_, system_prompt="x",
                                         manager_id=manager, tier=tier, scope={"customer": "testco", **scope}),
                               by="test", reason="test")


@pytest.fixture
def org(world):  # noqa: F811
    """ceo > lead > lea; mira also reports to ceo. Real sends go through review."""
    _, fake = world
    cfg.require_approval = True
    ceo = hire("ceo")
    lead = hire("lead", "ceo")
    lea = hire("lea", "lead")
    mira = hire("mira", "ceo")
    return ceo, lead, lea, mira, fake


async def write(agent, body="Please confirm the price.", **kw):
    return await call("send_email", ctx(agent), to=SUPPLIER, subject="Price", body=body, to_name="Sam Supplier",
                      party_kind="supplier", party_key="S-1", **kw)


def tasks(to):
    with session() as s:
        return list(s.scalars(select(Message).where(Message.to_id == to, Message.kind == "task")))


@pytest.mark.parametrize("ending", [
    "Best regards,", "best regards", "Kind regards,", "Regards", "Best,", "Thanks!", "Thank you.", "Many thanks,",
    "Sincerely,", "Best regards,\nLea", "Kind regards,\n\nlea", "Thanks,\nLea\n\n"])
def test_author_closing_is_dropped(ending):
    assert service.strip_closing(f"Hello,\n\nPlease confirm.\n\n{ending}", "Lea") == "Hello,\n\nPlease confirm."


@pytest.mark.parametrize("body", [
    "Please confirm.\n\nLea",                      # a name alone is not a closing
    "Thanks for the quick answer. Please confirm.",  # "thanks" inside a sentence
    "Best regards,",                                 # nothing would be left
])
def test_other_endings_are_kept(body):
    assert service.strip_closing(body, "Lea") == body


async def test_draft_text_has_one_closing_and_old_drafts_are_rerendered(org):
    ceo, lead, lea, mira, fake = org  # noqa: RUF059
    await write(lea, body="Please confirm the price.\n\nBest regards,\nLea")
    d = service.get_draft(1)
    assert d.text.count("Best regards,") == 1 and d.text.startswith("Please confirm the price.\n\nBest regards,\nLea\n")
    with session() as s:  # a draft stored by the old code
        s.get(MailDraft, 1).text = "Please confirm the price.\n\nBest regards,\nLea\n\nBest regards,\nLea\nold"
    assert service.draft_dict(service.get_draft(1))["text"] == d.text  # what the reader sees is what goes out
    assert service.rerender_pending_drafts() == 1 and service.get_draft(1).text == d.text
    assert service.rerender_pending_drafts() == 0
    await service.decide_draft(1, approve=True)
    assert fake.sent[0]["text"] == d.text


async def test_manager_reviews_and_gets_the_exact_text(org):
    ceo, lead, lea, mira, fake = org  # noqa: RUF059
    out = await write(lea)
    assert "your manager (lead) reviews it" in out and fake.sent == []
    [task] = tasks("lead")
    assert task.thread_id == "mail-draft-1" and task.meta == {"draft": 1, "case_id": None}
    assert service.get_draft(1).text in task.body and "Sam Supplier" in task.body and "at the supplier" in task.body
    assert tasks("ceo") == [] and tasks("human") == []
    with session() as s:
        ev = s.scalars(select(Event).where(Event.type == "email.draft_created")).one()
    assert ev.payload["reviewer"] == "lead"
    assert service.draft_dict(service.get_draft(1))["reviewer"] == "lead"

    listing = await call("list_mail_drafts", ctx(lead))
    assert listing.startswith("#1 [pending] by lea to Sam Supplier")
    assert "Please confirm the price." in await call("list_mail_drafts", ctx(lead), draft_id=1)

    out = await call("review_mail_draft", ctx(lead), draft_id=1, decision="approved")
    assert "sent as email thread #1" in out and len(fake.sent) == 1
    with session() as s:
        ev = s.scalars(select(Event).where(Event.type == "email.draft_decided")).one()
        wake = s.scalars(select(Message).where(Message.to_id == lea.id, Message.kind == "wake")).one()
    assert ev.payload["by"] == "lead" and "approved by lead" in wake.body


async def test_review_follows_the_chain(org):
    ceo, lead, lea, mira, fake = org  # noqa: RUF059
    await write(lea)
    from app.core.tools import ToolError

    with pytest.raises(ToolError, match="does not report to you"):
        await call("review_mail_draft", ctx(mira), draft_id=1, decision="approved")
    assert await call("list_mail_drafts", ctx(mira)) == "no pending drafts from your reports"
    with pytest.raises(ToolError, match="No draft 1"):
        await call("list_mail_drafts", ctx(mira), draft_id=1)
    with pytest.raises(ToolError, match="cannot review your own"):
        await call("review_mail_draft", ctx(lea), draft_id=1, decision="approved")
    assert fake.sent == []
    # the manager's manager may decide too
    out = await call("review_mail_draft", ctx(ceo), draft_id=1, decision="rejected", note="Name the PO.")
    assert out.startswith("rejected") and fake.sent == []
    with session() as s:
        wake = s.scalars(select(Message).where(Message.to_id == lea.id, Message.kind == "wake")).one()
    assert "rejected by ceo" in wake.body and "Name the PO." in wake.body


async def test_inactive_manager_passes_review_up(org):
    ceo, lead, lea, mira, fake = org  # noqa: RUF059
    registry.fire_agent("lead", by="test", reason="test")
    await write(lea)
    assert service.reviewer_for(lea.id) == "ceo" and len(tasks("ceo")) == 1


async def test_delegated_autonomy_sends_directly(org):
    ceo, lead, lea, mira, fake = org  # noqa: RUF059
    trusted = hire("trusted", "ceo", mail_autonomy="send")
    out = await write(trusted)
    assert out.startswith("sent") and len(fake.sent) == 1 and service.list_drafts() == []
    assert tasks("ceo") == []
    # the guard rails still apply
    from app.core.tools import ToolError

    with pytest.raises(ToolError, match="have not answered yet"):
        await write(trusted, body="Again?")


async def test_top_agent_mail_goes_to_the_founder(org):
    ceo, lead, lea, mira, fake = org  # noqa: RUF059
    out = await write(ceo)  # mid tier in this org, so reviewed: nobody above it, so the founder
    assert "the founder reviews it" in out and service.reviewer_for("ceo") is None
    with session() as s:
        assert s.scalars(select(Message).where(Message.kind == "task")).all() == []
    assert service.draft_dict(service.get_draft(1))["reviewer"] == "human"
    d = await service.decide_draft(1, approve=True)  # the founder's API path
    assert d.status == "approved" and d.decided_by == "human" and len(fake.sent) == 1


async def test_pending_drafts_brief_their_reviewer_once(org):
    ceo, lead, lea, mira, fake = org  # noqa: RUF059
    await write(mira)
    with session() as s:  # as if written before reviews existed: nobody was told
        for m in s.scalars(select(Message).where(Message.kind == "task")):
            s.delete(m)
    assert service.notify_pending_reviews() == 1 and len(tasks("ceo")) == 1
    assert service.notify_pending_reviews() == 0


@pytest.mark.parametrize(("tier", "flag", "reviewed"), [
    ("senior", None, False), ("mid", None, True), ("junior", None, True),
    ("senior", "review", True),   # a manager blocks a senior report
    ("junior", "send", False),    # a manager delegates to a junior one
    ("mid", "nonsense", True)])
def test_who_needs_review(org, tier, flag, reviewed):
    a = hire(f"a-{tier}-{flag}", "ceo", tier=tier, **({"mail_autonomy": flag} if flag else {}))
    assert service.needs_review(a) is reviewed


def test_nothing_is_reviewed_in_dry_run_or_with_review_off(org):
    junior = hire("junior", "ceo", tier="junior")
    cfg.dry_run = True
    assert service.needs_review(junior) is False
    cfg.dry_run, cfg.require_approval = False, False
    assert service.needs_review(junior) is False


async def test_senior_sends_without_review(org):
    *_, fake = org
    fde = hire("fde", "ceo", tier="senior")
    assert (await write(fde)).startswith("sent") and len(fake.sent) == 1 and service.list_drafts() == []
