"""Sending email: sign-in codes and invitations.

``EMAIL_DRIVER=smtp`` sends through the mail account in the ``SMTP_*`` settings.
``EMAIL_DRIVER=console`` prints to the log instead, which is the default for
local development. An address on a reserved domain (the ``.example`` seed
accounts) can never receive mail, so it is always printed: sending would only
bounce, and bounces hurt the mail account's reputation.

Who calls this:

- The API sends sign-in codes, just after it has answered the request. They are
  not queued in the outbox because only a code's hash is ever stored.
- The worker sends invitations from the outbox, so a mail outage delays one
  rather than losing it.

Check the settings with a real message::

    uv run python -m zds.email you@your-domain.com
"""

from __future__ import annotations

import asyncio
import html
import logging
import re
import smtplib
import ssl
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import format_datetime, make_msgid

from zds.config import Settings, get_settings, is_reserved_domain

log = logging.getLogger("zds.email")

TIMEOUT_SECONDS = 20
IMPLICIT_TLS_PORT = 465
WHY_LISTED = "You are getting this because you are a ZDS client."
RULE = "  ───────────────────────────────────────────────"


@dataclass(frozen=True, slots=True)
class Mail:
    to: str
    subject: str
    paragraphs: tuple[str, ...]
    code: str | None = None
    """Shown large, after the first paragraph."""
    link: str | None = None
    link_text: str = "Open ZDS"
    automatic: bool = True
    """False for one a person wrote."""
    unsubscribe_page: str | None = None
    unsubscribe_post: str | None = None
    """For mail to the whole list: a page to open, and an address mail apps post to."""

    @property
    def text(self) -> str:
        first, *rest = self.paragraphs
        parts = [first]
        if self.code:
            parts.append(f"    {self.code}")
        parts.extend(rest)
        if self.link:
            parts.append(f"{self.link_text}: {self.link}")
        if self.unsubscribe_page:
            parts.append(f"--\n{WHY_LISTED}\nUnsubscribe: {self.unsubscribe_page}")
        return "\n\n".join(parts) + "\n"

    @property
    def html(self) -> str:
        def p(words: str) -> str:
            return f'<p style="margin:0 0 16px">{html.escape(words).replace(chr(10), "<br>")}</p>'

        first, *rest = self.paragraphs
        body = p(first)
        if self.code:
            body += (
                '<p style="margin:0 0 16px;font-size:32px;font-weight:700;letter-spacing:6px">'
                f"{html.escape(self.code)}</p>"
            )
        body += "".join(p(words) for words in rest)
        if self.link:
            body += (
                f'<p style="margin:24px 0"><a href="{html.escape(self.link, quote=True)}" '
                'style="background:#1d4ed8;color:#ffffff;padding:12px 20px;border-radius:10px;'
                f'text-decoration:none;font-weight:600">{html.escape(self.link_text)}</a></p>'
            )
        if not self.automatic and not self.unsubscribe_page:
            # One person writing to another. Boxed and styled like a newsletter,
            # spam filters are more likely to treat it as one.
            return f"<!doctype html><html><body>{body}</body></html>"
        if self.unsubscribe_page:
            body += (
                '<p style="margin:24px 0 0;font-size:13px;color:#475569">'
                f'{WHY_LISTED} <a href="{html.escape(self.unsubscribe_page, quote=True)}">'
                "Unsubscribe</a></p>"
            )
        return (
            '<!doctype html><html><body style="margin:0;padding:24px;background:#f8fafc">'
            '<div style="max-width:480px;margin:0 auto;padding:24px;background:#ffffff;'
            "border:1px solid #e2e8f0;border-radius:14px;color:#0f172a;"
            'font:16px/1.5 system-ui,-apple-system,Segoe UI,sans-serif">'
            f"{body}</div></body></html>"
        )


def sign_in_mail(email: str, code: str, settings: Settings) -> Mail:
    minutes = settings.otp_ttl_seconds // 60
    return Mail(
        to=email,
        subject=f"{code} is your ZDS sign-in code",
        paragraphs=(
            "Your ZDS sign-in code is:",
            f"It is valid for {minutes} minutes.",
            "If you did not ask for this, you can ignore it. Never share this code with anyone.",
        ),
        code=code,
    )


def client_invitation(email: str, *, name: str, technician: str, settings: Settings) -> Mail:
    """For a client enrolled at installation. There is no password to set up."""
    return Mail(
        to=email,
        subject="Your ZDS account is ready",
        paragraphs=(
            f"Hello {name},",
            f"{technician} has finished your installation and set up your ZDS account. "
            "Use it to report faults and to rate the installation.",
            f"Sign in with this address, {email}. We will email you a code; there is no password.",
        ),
        link=settings.public_url,
    )


def technician_invitation(email: str, *, name: str, settings: Settings) -> Mail:
    """For a technician the admin has added."""
    return Mail(
        to=email,
        subject="You have been added to ZDS as a technician",
        paragraphs=(
            f"Hello {name},",
            "You have been added to ZDS as a technician. New jobs will be assigned to you "
            "in the app.",
            f"Sign in with this address, {email}. We will email you a code; "
            "there is no password. Turn on notifications so you hear about new jobs.",
        ),
        link=settings.public_url,
    )


def admin_invitation(email: str, *, name: str, settings: Settings) -> Mail:
    """For an admin another admin has added."""
    return Mail(
        to=email,
        subject="You have been added to ZDS as an admin",
        paragraphs=(
            f"Hello {name},",
            "You have been added to ZDS as an admin. You can see every fault, invoice and "
            "installation, and manage technicians and other admins.",
            f"Sign in with this address, {email}. We will email you a code; there is no password.",
        ),
        link=settings.public_url,
    )


def client_message(
    email: str, *, subject: str, body: str, unsubscribe_token: str | None, settings: Settings
) -> Mail:
    """What an admin wrote, word for word. A token means it went to the whole list."""
    paragraphs = tuple(p.strip() for p in re.split(r"\n\s*\n", body.replace("\r\n", "\n").strip()))
    site = settings.public_url
    listed = unsubscribe_token is not None and site is not None
    return Mail(
        to=email,
        subject=subject,
        paragraphs=paragraphs,
        automatic=False,
        unsubscribe_page=f"{site}/unsubscribe?token={unsubscribe_token}" if listed else None,
        unsubscribe_post=(
            f"{site}/api/mailing/unsubscribe/one-click?token={unsubscribe_token}"
            if listed
            else None
        ),
    )


def build_message(mail: Mail, settings: Settings) -> EmailMessage:
    message = EmailMessage()
    message["From"] = Address(settings.email_from_name, addr_spec=settings.email_from)
    message["To"] = Address(addr_spec=mail.to)
    message["Subject"] = mail.subject
    message["Date"] = format_datetime(datetime.now(UTC))
    message["Message-ID"] = make_msgid(domain=settings.email_from.rsplit("@", 1)[-1])
    if mail.automatic:
        message["Auto-Submitted"] = "auto-generated"
    if mail.unsubscribe_post:
        message["List-Unsubscribe"] = f"<{mail.unsubscribe_post}>"
        message["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    message.set_content(mail.text)
    message.add_alternative(mail.html, subtype="html")
    return message


def _deliver(message: EmailMessage, settings: Settings) -> None:
    """Send one message. Blocking — call it in a thread."""
    assert settings.smtp_host and settings.smtp_username and settings.smtp_password
    context = ssl.create_default_context()
    server: smtplib.SMTP
    if settings.smtp_port == IMPLICIT_TLS_PORT:
        server = smtplib.SMTP_SSL(
            settings.smtp_host, settings.smtp_port, timeout=TIMEOUT_SECONDS, context=context
        )
    else:
        server = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=TIMEOUT_SECONDS)
    with server:
        if settings.smtp_port != IMPLICIT_TLS_PORT:
            server.starttls(context=context)
        server.login(settings.smtp_username, settings.smtp_password.get_secret_value())
        server.send_message(message)


async def send(mail: Mail, settings: Settings) -> None:
    """Send, or print it.

    Raises:
        smtplib.SMTPException, OSError: It could not be sent.
    """
    if settings.email_driver == "console" or is_reserved_domain(mail.to):
        indented = "\n".join(f"   {line}".rstrip() for line in mail.text.rstrip().splitlines())
        log.warning("\n%s\n   To: %s\n   %s\n\n%s\n%s", RULE, mail.to, mail.subject, indented, RULE)
        return
    await asyncio.to_thread(_deliver, build_message(mail, settings), settings)
    log.info("sent email to %s", mail.to)


def is_permanent(error: Exception) -> bool:
    """Whether sending again would fail the same way: the address was refused.

    A refused login is not permanent: it works once the password is fixed.
    """
    if isinstance(error, smtplib.SMTPRecipientsRefused):
        return all(code >= 500 for code, _ in error.recipients.values())
    if isinstance(error, smtplib.SMTPAuthenticationError):
        return False
    return isinstance(error, smtplib.SMTPResponseException) and error.smtp_code >= 500


async def send_sign_in_code(email: str, code: str, settings: Settings) -> None:
    """Send a code. Runs after the response, so a failure is logged, never raised.

    The person sees "a code is on its way" whatever happens here; saying
    otherwise would reveal which addresses have accounts.
    """
    try:
        await send(sign_in_mail(email, code, settings), settings)
    except smtplib.SMTPAuthenticationError as exc:
        log.error(
            "sign-in code NOT sent: %s refused the login for %s (%s). Check SMTP_PASSWORD.",
            settings.smtp_host,
            settings.smtp_username,
            exc.smtp_code,
        )
    except (smtplib.SMTPException, OSError) as exc:
        log.error("sign-in code NOT sent to %s: %s", email, exc)


def main() -> int:
    """Send a test message with the settings in ``.env``."""
    if len(sys.argv) != 2:
        print("usage: python -m zds.email <address to send a test to>")
        return 2
    settings = get_settings()
    if settings.email_driver != "smtp":
        print("EMAIL_DRIVER is not smtp, so nothing would be sent. Set it in .env first.")
        return 1
    mail = Mail(
        to=sys.argv[1],
        subject="ZDS email is working",
        paragraphs=("This is a test from ZDS. Sign-in codes will arrive like this one.",),
        link=settings.public_url,
    )
    if is_reserved_domain(mail.to):
        print(f"{mail.to} is on a reserved domain and can never receive mail.")
        return 1
    try:
        asyncio.run(send(mail, settings))
    except smtplib.SMTPAuthenticationError as exc:
        print(f"{settings.smtp_host} refused the login for {settings.smtp_username}: {exc}")
        print("Use an app-specific password if the account has two-factor sign-in.")
        return 1
    except (smtplib.SMTPException, OSError) as exc:
        print(f"Not sent: {exc}")
        return 1
    print(f"Sent to {mail.to} from {settings.email_from}. Check the inbox, and spam.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
