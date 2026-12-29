"""Configuration, from the environment.

Every variable in the build spec's configuration table lives here. The app must
start and work with only ``DATABASE_URL`` and ``SESSION_SECRET`` set: no
Anthropic key means a fault goes in unclassified — still priced, still
acceptable by the client — and no VAPID keys mean push delivery is skipped
rather than crashing the worker.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    # Two candidates, nearest last so it wins: the repo-root ``.env`` holds the
    # shared local secrets, and running ``uv run uvicorn`` from ``api/`` must
    # still find it. An ``api/.env`` overrides it for a one-off.
    model_config = SettingsConfigDict(env_file=("../.env", ".env"), extra="ignore")

    database_url: str = "postgresql+asyncpg://zds:zds@localhost:5432/zds"
    session_secret: str = "dev-only-not-a-real-secret"

    anthropic_api_key: str | None = None
    chat_model: str = "claude-haiku-5-5"
    chat_max_turns: int = 12
    chat_max_tokens: int = 1024
    # Job cards are written by the worker, never on a request path.
    job_card_model: str = "claude-haiku-5-5"
    job_card_timeout_seconds: float = 60.0
    chat_conversation_token_cap: int = 24_000

    email_driver: Literal["console", "smtp"] = "console"
    email_from: str = "no-reply@zds.example"
    smtp_url: str | None = None

    vapid_public_key: str | None = None
    vapid_private_key: str | None = None
    vapid_subject: str = "mailto:office@zds.example"

    # NoDecode: pydantic-settings would otherwise JSON-decode this before the
    # validator below gets a chance, so a plain comma-separated CORS_ORIGINS
    # would fail to parse.
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:5173"]
    )

    session_cookie_name: str = "zds_session"
    session_cookie_domain: str | None = None
    session_max_age_seconds: int = 60 * 60 * 24 * 30
    secure_cookies: bool = True

    otp_ttl_seconds: int = 600
    otp_max_attempts: int = 5
    otp_requests_per_email_per_hour: int = 5
    otp_requests_per_ip_per_hour: int = 20

    timezone: str = "Africa/Johannesburg"

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @property
    def chat_enabled(self) -> bool:
        """Whether the chatbot can run at all.

        False is a supported, tested path — not a failure. The fault goes in
        unclassified, and reporting still ends with the charge: the fee comes
        from the fee schedule, not from the model.
        """
        return bool(self.anthropic_api_key)

    @property
    def push_enabled(self) -> bool:
        return bool(self.vapid_public_key and self.vapid_private_key)


@lru_cache
def get_settings() -> Settings:
    return Settings()
