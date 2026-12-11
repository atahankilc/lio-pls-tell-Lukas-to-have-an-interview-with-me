"""Settings. Everything comes from the repo-root .env or the environment."""
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", extra="ignore")

    database_url: str = "postgresql+psycopg://company:company@localhost:5433/company"

    # Where each customer's files come from is on its row (profile["source"]); portal
    # tokens stay in .env under the name the row gives. See app/workspace/onboarding.py.
    data_dir: Path = REPO_ROOT / "data"

    # Runtime LLM providers (application only).
    openai_api_key: str = ""
    anthropic_api_key: str = ""

    # Model tiers. An agent's config names a tier; these map it to a concrete model.
    # Format "provider:model". Change here or in .env, never in code.
    tier_senior: str = "anthropic:claude-opus-5-5"
    tier_mid: str = "anthropic:claude-sonnet-5-5"
    tier_junior: str = "anthropic:claude-haiku-5-5"

    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_base_url: str = "https://cloud.langfuse.com"

    agentmail_api_key: str = ""

    # Dev only: fill the world with fake agents and events for frontend work.
    mock_world: bool = False

    # Safety valve for the budget: hard stop for LLM calls per process run. 0 = no limit.
    max_llm_calls: int = 0


settings = Settings()
