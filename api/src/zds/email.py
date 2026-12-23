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


async def send_invitation(email: str, *, name: str, technician: str, settings: Settings) -> None:
    """Tell a client enrolled at installation that their account is ready.

    There is nothing to set up: they open the app and sign in with this address,
    by emailed code, like everyone else.
    """
    app_url = settings.cors_origins[0] if settings.cors_origins else "the ZDS app"
    if settings.email_driver == "console":
        log.warning(
            "\n"
            "  ───────────────────────────────────────────────\n"
            "   ZDS invitation for %s <%s>\n"
            "\n"
            "   %s has finished your installation and set up\n"
            "   your ZDS account. Open %s and sign in\n"
            "   with this address to report faults and to\n"
            "   rate the installation.\n"
            "  ───────────────────────────────────────────────",
            name,
            email,
            technician,
            app_url,
        )
        return

    raise NotImplementedError(
        "EMAIL_DRIVER=smtp is not wired up yet; SMTP_URL delivery comes with deployment"
    )
