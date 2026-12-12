"""Mail settings. Kept here until the main session moves them into core settings.

Environment (or the repo-root .env): MAIL_DRY_RUN, MAIL_DAILY_CAP,
MAIL_COOLDOWN_SECONDS, MAIL_ALLOWLIST, MAIL_POLL_SECONDS, MAIL_INBOX_USERNAME,
MAIL_INBOX_DISPLAY_NAME, MAIL_INBOX_ADDRESS, MAIL_REQUIRE_APPROVAL, MAIL_HOLD_BY_POLICY,
MAIL_COMPANY_NAME, MAIL_COMPANY_URL, MAIL_SIGNATURE_TEMPLATE, MAIL_DISCLOSE_AI,
MAIL_PROVIDER, MAIL_DOMAIN, MAIL_PROVIDER_DAILY_QUOTA, RESEND_API_KEY.
"""
from pydantic import Field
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
    # A real send by an agent first becomes a draft that a human approves in the UI.
    # Has no effect in dry run, where nothing is delivered anyway.
    require_approval: bool = True
    # D-054: mail of an intent whose policy says hold (action_policies.hold) waits for a person after it passed every
    # check. MAIL_REQUIRE_APPROVAL above holds everything regardless of the policy.
    hold_by_policy: bool = True
    # Who we are, and how agents sign. Placeholders: {name} {title} {ai} {company}
    # {customer} {url}. "\\n" in an environment value is a line break. Empty lines are dropped.
    company_name: str = "Atem"
    company_url: str = "atem-lab.com"
    signature_template: str = ("Best regards,\n{name}\n{title}{ai}, {company}\n"
                               "on behalf of {customer} Procurement\n{url}")
    disclose_ai: bool = True  # adds " (AI agent)" after the title
    inbox_address: str = ""  # which existing inbox to use: its address or a distinctive part of it

    # Which provider new inboxes and new threads use: "agentmail" or "resend". Threads that
    # began at the other provider keep being read and answered there while its key is set.
    provider: str = "agentmail"
    domain: str = ""  # our own domain for Resend inboxes, e.g. a subdomain with receiving on
    resend_api_key: str = Field(default="", validation_alias="RESEND_API_KEY")
    # Mail per UTC day that the provider counts against the account, sent and received
    # together (Resend's free plan: 100). 0 means the provider has no such quota.
    provider_daily_quota: int = 90


cfg = MailSettings()
