"""Email: what is written, how it is sent, and what is never sent."""

from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage
from typing import Any, ClassVar

import pytest
from pydantic import ValidationError
from starlette.requests import Request

from zds import email as mailer
from zds.config import Settings, is_reserved_domain
from zds.routers.auth import _client_ip

SMTP = {
    "email_driver": "smtp",
    "email_from": "projects@zds-mail.com",
    "smtp_host": "smtp.zds-mail.com",
    "smtp_username": "projects@zds-mail.com",
    "smtp_password": "app-password-123",
    "app_url": "https://app.zds-mail.com",
}


def settings(**overrides: Any) -> Settings:
    return Settings(_env_file=None, **{**SMTP, **overrides})  # type: ignore[call-arg]


class FakeServer:
    calls: ClassVar[list[Any]] = []
    fail: ClassVar[Exception | None] = None

    def __init__(self, host: str, port: int, **_: Any) -> None:
        self.calls.append((type(self).__name__, host, port))

    def __enter__(self) -> FakeServer:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def starttls(self, **_: Any) -> None:
        self.calls.append("starttls")

    def login(self, user: str, password: str) -> None:
        self.calls.append(("login", user, password))
        if FakeServer.fail:
            raise FakeServer.fail

    def send_message(self, message: EmailMessage) -> None:
        self.calls.append(message)


class FakeTlsServer(FakeServer):
    pass


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> type[FakeServer]:
    FakeServer.calls.clear()
    FakeServer.fail = None
    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeServer)
    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", FakeTlsServer)
    return FakeServer


async def test_a_code_is_sent_over_tls_with_the_code_in_both_parts(
    server: type[FakeServer],
) -> None:
    await mailer.send_sign_in_code("thandi@client.com", "048213", settings())
    opened, login, message = server.calls
    assert opened == ("FakeTlsServer", "smtp.zds-mail.com", 465)
    assert login == ("login", "projects@zds-mail.com", "app-password-123")
    assert message["To"] == "thandi@client.com"
    assert message["From"] == "ZDS Service <projects@zds-mail.com>"
    assert message["Subject"] == "048213 is your ZDS sign-in code"
    plain = message.get_body(("plain",)).get_content()
    rich = message.get_body(("html",)).get_content()
    assert "048213" in plain and "048213" in rich
    assert "10 minutes" in plain


async def test_other_ports_upgrade_before_the_password_is_sent(server: type[FakeServer]) -> None:
    await mailer.send_sign_in_code("thandi@client.com", "048213", settings(smtp_port=587))
    assert server.calls[0] == ("FakeServer", "smtp.zds-mail.com", 587)
    assert server.calls[1] == "starttls"
    assert server.calls[2][0] == "login"


async def test_seed_addresses_are_printed_never_sent(
    server: type[FakeServer], caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger="zds.email"):
        await mailer.send_sign_in_code("office@zds.example", "048213", settings())
    assert server.calls == []
    assert "048213" in caplog.text


async def test_a_refused_login_is_logged_without_the_code_or_password(
    server: type[FakeServer], caplog: pytest.LogCaptureFixture
) -> None:
    server.fail = smtplib.SMTPAuthenticationError(535, b"Authentication Failed")
    await mailer.send_sign_in_code("thandi@client.com", "048213", settings())  # does not raise
    assert "NOT sent" in caplog.text and "SMTP_PASSWORD" in caplog.text
    assert "048213" not in caplog.text
    assert "app-password-123" not in caplog.text


def test_names_are_escaped_in_html() -> None:
    mail = mailer.client_invitation(
        "a@client.com", name="<b>Eve</b>", technician="Farai", settings=settings()
    )
    assert "<b>Eve" not in mail.html
    assert "&lt;b&gt;Eve" in mail.html
    assert "https://app.zds-mail.com" in mail.text


@pytest.mark.parametrize("missing", ["smtp_host", "smtp_username", "smtp_password"])
def test_smtp_refuses_to_start_half_configured(missing: str) -> None:
    with pytest.raises(ValidationError, match=missing.upper()) as raised:
        settings(**{missing: ""})
    assert "app-password-123" not in str(raised.value)


def test_smtp_needs_a_real_sender() -> None:
    with pytest.raises(ValidationError, match="EMAIL_FROM"):
        settings(email_from="no-reply@zds.example")


@pytest.mark.parametrize(
    ("error", "permanent"),
    [
        (smtplib.SMTPRecipientsRefused({"a@b.com": (550, b"no such user")}), True),
        (smtplib.SMTPRecipientsRefused({"a@b.com": (451, b"try later")}), False),
        (smtplib.SMTPAuthenticationError(535, b"bad password"), False),
        (smtplib.SMTPDataError(554, b"rejected"), True),
        (smtplib.SMTPServerDisconnected("gone"), False),
        (TimeoutError(), False),
    ],
)
def test_only_a_refusal_is_permanent(error: Exception, permanent: bool) -> None:
    assert mailer.is_permanent(error) is permanent


def test_reserved_domains() -> None:
    assert is_reserved_domain("office@zds.example")
    assert is_reserved_domain("a@example.com")
    assert not is_reserved_domain("projects@codepoint.space")


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        ({"x-forwarded-for": "6.6.6.6, 41.0.0.9"}, "41.0.0.9"),
        ({"x-forwarded-for": "6.6.6.6", "cf-connecting-ip": "41.0.0.9"}, "41.0.0.9"),
        ({}, "127.0.0.1"),
    ],
)
def test_a_caller_cannot_choose_their_own_ip(headers: dict[str, str], expected: str) -> None:
    request = Request(
        {
            "type": "http",
            "headers": [(k.encode(), v.encode()) for k, v in headers.items()],
            "client": ("127.0.0.1", 5000),
        }
    )
    assert _client_ip(request) == expected


def test_a_message_to_the_list_can_be_unsubscribed_from() -> None:
    def written(token: str | None) -> EmailMessage:
        mail = mailer.client_message(
            "a@b.com",
            subject="Hours",
            body="Line one\nline <two>\n\nBye",
            unsubscribe_token=token,
            settings=settings(),
        )
        return mailer.build_message(mail, settings())

    listed = written("tok")
    page = "https://app.zds-mail.com/unsubscribe?token=tok"
    post = "https://app.zds-mail.com/api/mailing/unsubscribe/one-click?token=tok"
    assert listed["List-Unsubscribe"] == f"<{post}>"
    assert listed["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    html = listed.get_body(("html",)).get_content()  # type: ignore[union-attr]
    assert page in html
    assert "Line one<br>line &lt;two&gt;" in html

    personal = written(None)
    assert personal["List-Unsubscribe"] is None
    assert personal["Auto-Submitted"] is None
    assert "nsubscribe" not in personal.as_string()
    assert "background" not in personal.as_string()  # an ordinary email, not a newsletter
    assert personal["Date"].endswith("+0000")
