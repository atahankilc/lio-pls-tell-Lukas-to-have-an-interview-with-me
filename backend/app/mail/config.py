"""Mail settings. Kept here until the main session moves them into core settings.

Environment (or the repo-root .env): MAIL_DRY_RUN, MAIL_DAILY_CAP,
MAIL_COOLDOWN_SECONDS, MAIL_ALLOWLIST, MAIL_POLL_SECONDS, MAIL_INBOX_USERNAME,
MAIL_INBOX_DISPLAY_NAME, MAIL_INBOX_ADDRESS.
"""
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.config import REPO_ROOT


class MailSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", env_prefix="MAIL_", extra="ignore")

    # Store and emit everything, but never hand a message to the provider. The user
    # turns this off; sending is outward-facing.
    dry_run: bool = True
    daily_cap: int = 80  # sends per rolling 24 hours, across all agents
    cooldown_seconds: int = 60  # per counterpart: no second mail without a reply in between
    # Comma-separated extra recipients: full addresses, or "@domain" for a whole domain.
    allowlist: str = ""
    poll_seconds: float = 15.0
    inbox_username: str = ""  # optional local part for the shared inbox; random if empty
    inbox_display_name: str = "Procurement Team"
    inbox_address: str = ""  # which existing inbox to use: its address or a distinctive part of it


cfg = MailSettings()
