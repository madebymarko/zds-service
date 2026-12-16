"""Email one-time sign-in codes. No passwords anywhere in the system.

Three things keep this safe without an account-existence oracle:

- ``request_code`` always reports success, whether or not the email is known.
- Codes are stored only as a keyed hash, compared in constant time.
- Every code has an expiry and an attempt cap, and requests are rate limited per
  email and per IP.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from zds.config import Settings
from zds.models import OtpCode, User

CODE_LENGTH = 6


def generate_code() -> str:
    """A six-digit code, from a cryptographically secure source."""
    return f"{secrets.randbelow(10**CODE_LENGTH):0{CODE_LENGTH}d}"


def hash_code(code: str, *, email: str, secret: str) -> str:
    """Keyed hash, bound to the email so a code cannot be replayed elsewhere."""
    message = f"{email.strip().lower()}:{code}".encode()
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


@dataclass(frozen=True, slots=True)
class IssuedCode:
    """What the caller needs to deliver the code. Never returned over HTTP."""

    email: str
    code: str | None
    """None when no code was issued — an unknown email, or a rate limit hit."""


async def _recent_requests(session: AsyncSession, *, email: str, ip: str | None) -> tuple[int, int]:
    since = datetime.now(UTC) - timedelta(hours=1)
    by_email = await session.scalar(
        select(func.count())
        .select_from(OtpCode)
        .where(OtpCode.email == email, OtpCode.created_at >= since)
    )
    by_ip = 0
    if ip:
        by_ip = (
            await session.scalar(
                select(func.count())
                .select_from(OtpCode)
                .where(OtpCode.requested_ip == ip, OtpCode.created_at >= since)
            )
            or 0
        )
    return by_email or 0, by_ip


async def request_code(
    session: AsyncSession,
    *,
    email: str,
    settings: Settings,
    ip: str | None = None,
) -> IssuedCode:
    """Issue a code if the email belongs to an active user and limits allow.

    The caller reports success either way — do not leak account existence.
    """
    normalised = email.strip().lower()

    by_email, by_ip = await _recent_requests(session, email=normalised, ip=ip)
    if by_email >= settings.otp_requests_per_email_per_hour:
        return IssuedCode(email=normalised, code=None)
    if ip and by_ip >= settings.otp_requests_per_ip_per_hour:
        return IssuedCode(email=normalised, code=None)

    user = await session.scalar(
        select(User).where(User.email == normalised, User.is_active.is_(True))
    )
    if user is None:
        # Still record the attempt, so a probe cannot use timing or the rate
        # limit itself to tell a known address from an unknown one.
        session.add(
            OtpCode(
                email=normalised,
                code_hash="",
                expires_at=datetime.now(UTC),
                consumed_at=datetime.now(UTC),
                requested_ip=ip,
            )
        )
        await session.commit()
        return IssuedCode(email=normalised, code=None)

    code = generate_code()
    session.add(
        OtpCode(
            email=normalised,
            code_hash=hash_code(code, email=normalised, secret=settings.session_secret),
            expires_at=datetime.now(UTC) + timedelta(seconds=settings.otp_ttl_seconds),
            requested_ip=ip,
        )
    )
    await session.commit()
    return IssuedCode(email=normalised, code=code)


async def verify_code(
    session: AsyncSession, *, email: str, code: str, settings: Settings
) -> uuid.UUID | None:
    """Return the user id if the code is good, else None.

    Consumes the code on success. Counts the attempt either way, and stops
    accepting a code once the attempt cap is reached.
    """
    normalised = email.strip().lower()
    now = datetime.now(UTC)

    row = await session.scalar(
        select(OtpCode)
        .where(
            OtpCode.email == normalised,
            OtpCode.consumed_at.is_(None),
            OtpCode.expires_at > now,
            OtpCode.attempts < settings.otp_max_attempts,
            OtpCode.code_hash != "",
        )
        .order_by(OtpCode.created_at.desc())
        .with_for_update()
        .limit(1)
    )
    if row is None:
        await session.commit()
        return None

    row.attempts += 1
    expected = hash_code(code, email=normalised, secret=settings.session_secret)
    if not hmac.compare_digest(row.code_hash, expected):
        await session.commit()
        return None

    user = await session.scalar(
        select(User).where(User.email == normalised, User.is_active.is_(True))
    )
    if user is None:
        await session.commit()
        return None

    row.consumed_at = now
    await session.commit()
    return user.id
