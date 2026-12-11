"""Email in and out: agents write to suppliers and customer staff and read the replies.

Tools: send_email, reply_email, list_email_threads, read_email_thread.
"""
from app.mail import models, poller, service, tools  # noqa: F401
from app.mail.api import router  # noqa: F401

startup = poller.startup
shutdown = poller.shutdown
