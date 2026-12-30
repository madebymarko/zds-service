"""Configuration, from the environment.

Every variable in the build spec's configuration table lives here. The app must
start and work with only ``DATABASE_URL`` and ``SESSION_SECRET`` set: no
Anthropic key means a fault goes in unclassified — still priced, still
acceptable by the client — and no VAPID keys mean push delivery is skipped
rather than crashing the worker.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

RESERVED_DOMAINS = (".example", ".test", ".invalid", ".localhost", ".local")


def is_reserved_domain(address: str) -> bool:
    """Whether an address is on a domain that can never receive mail."""
    host = address.rsplit("@", 1)[-1].strip().lower()
    return host in {"localhost", "example.com", "example.org", "example.net"} or host.endswith(
        RESERVED_DOMAINS
    )


class Settings(BaseSettings):
    # Two candidates, nearest last so it wins: the repo-root ``.env`` holds the
    # shared local secrets, and running ``uv run uvicorn`` from ``api/`` must
    # still find it. An ``api/.env`` overrides it for a one-off.
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        extra="ignore",
        # A validation error must not print the other settings: some are secrets.
        hide_input_in_errors=True,
    )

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
    email_from_name: str = "ZDS Service"
    smtp_host: str | None = None
    smtp_port: int = 465
    """465 is TLS from the start; any other port upgrades with STARTTLS."""
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    app_url: str | None = None
    """Where people open the app. Links in emails point here."""

    mailing_interval_seconds: int = 30
    """Between emails to the whole client list. The same mail account sends sign-in
    codes, and mail providers block an account that sends in bursts."""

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

    @model_validator(mode="after")
    def _smtp_is_complete(self) -> Self:
        """Refuse to start half configured, rather than fail at the first sign-in."""
        if self.email_driver != "smtp":
            return self
        password = self.smtp_password.get_secret_value() if self.smtp_password else ""
        missing = [
            name
            for name, value in (
                ("SMTP_HOST", self.smtp_host),
                ("SMTP_USERNAME", self.smtp_username),
                ("SMTP_PASSWORD", password),
            )
            if not value
        ]
        if missing:
            raise ValueError(f"EMAIL_DRIVER=smtp also needs {', '.join(missing)}")
        if is_reserved_domain(self.email_from):
            raise ValueError("EMAIL_DRIVER=smtp needs EMAIL_FROM to be a real address")
        return self

    @property
    def public_url(self) -> str | None:
        return self.app_url or (self.cors_origins[0] if self.cors_origins else None)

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
