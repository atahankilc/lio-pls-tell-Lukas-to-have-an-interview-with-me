"""Email in and out: agents write to suppliers and customer staff and read the replies.

Tools: send_email, reply_email, list_email_threads, read_email_thread,
list_mail_drafts, review_mail_draft.
"""
import logging

from app.mail import models, poller, service, tools  # noqa: F401
from app.mail.api import router  # noqa: F401

log = logging.getLogger("app.mail")


def startup() -> None:
    # Review tasks go out when a draft is made; drafts from before that are briefed by
    # hand (`cli drafts`), so a restart never hands someone a draft another reviewer owns.
    changed = service.rerender_pending_drafts()
    if changed:
        log.info("mail: re-rendered %d pending draft(s)", changed)
    poller.startup()


shutdown = poller.shutdown
