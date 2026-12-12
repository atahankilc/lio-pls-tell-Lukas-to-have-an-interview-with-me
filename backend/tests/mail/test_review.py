"""Doubled closings, and the founder's brake. Since D-023 managers do not review their reports' mail."""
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
    """ceo > lead > lea; mira also reports to ceo. The founder's brake is on."""
    _, fake = world
    cfg.require_approval = True
    ceo = hire("ceo")
    lead = hire("lead", "ceo")
    lea = hire("lea", "lead")
    mira = hire("mira", "ceo")
    return ceo, lead, lea, mira, fake


async def write(agent, body="Please confirm the price.", **kw):
    kw.setdefault("intent", "info_request")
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


async def test_brake_holds_mail_for_the_founder_not_the_manager(org):
    ceo, lead, lea, mira, fake = org  # noqa: RUF059
    out = await write(lea)
    assert "NOT sent" in out and "case panel" in out and fake.sent == []
    d = service.get_draft(1)
    assert d.intent == "info_request" and service.draft_dict(d)["reviewer"] == "human"
    assert tasks("lead") == [] and tasks("ceo") == []  # nobody in the org chart is asked to review
    await service.decide_draft(1, approve=True, by="human")
    assert len(fake.sent) == 1


@pytest.mark.parametrize("tier", ["senior", "mid", "junior"])
def test_rank_does_not_decide_review(org, tier):
    a = registry.update_agent("lea", {"tier": tier}, by="test", reason="t")
    assert service.needs_review(a) is True  # the brake holds everyone
    cfg.require_approval = False
    assert service.needs_review(a) is False


async def test_without_the_brake_mail_goes_out_at_once(org):
    ceo, lead, lea, mira, fake = org  # noqa: RUF059
    cfg.require_approval = False
    out = await write(lea)
    assert "sent" in out and len(fake.sent) == 1


def test_nothing_is_held_in_dry_run(org):
    cfg.dry_run = True
    assert service.needs_review(registry.get_agent("lea")) is False
