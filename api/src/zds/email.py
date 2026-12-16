"""Delivering sign-in codes.

``EMAIL_DRIVER=console`` prints the code to the API log instead of sending it.
That is the default for local development — the code appears in the terminal
running the API.
"""

from __future__ import annotations

import logging

from zds.config import Settings

log = logging.getLogger("zds.email")


async def send_sign_in_code(email: str, code: str, settings: Settings) -> None:
    if settings.email_driver == "console":
        minutes = settings.otp_ttl_seconds // 60
        log.warning(
            "\n"
            "  ───────────────────────────────────────────────\n"
            "   ZDS sign-in code for %s\n"
            "\n"
            "        %s      (valid for %s minutes)\n"
            "  ───────────────────────────────────────────────",
            email,
            code,
            minutes,
        )
        return

    raise NotImplementedError(
        "EMAIL_DRIVER=smtp is not wired up yet; SMTP_URL delivery comes with deployment"
    )
