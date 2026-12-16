"""The session cookie.

A signed, httpOnly, Secure, SameSite=Lax cookie on the shared parent domain, so
``api.`` and ``app.`` see the same session. No tokens in localStorage — ever.
"""

from __future__ import annotations

import uuid

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from zds.config import Settings

SALT = "zds.session.v1"


def _serializer(settings: Settings) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.session_secret, salt=SALT)


def issue(user_id: uuid.UUID, settings: Settings) -> str:
    return _serializer(settings).dumps(str(user_id))


def read(token: str, settings: Settings) -> uuid.UUID | None:
    """The user id the cookie carries, or None if it is missing, bad or stale."""
    try:
        raw = _serializer(settings).loads(token, max_age=settings.session_max_age_seconds)
    except (BadSignature, SignatureExpired):
        return None
    try:
        return uuid.UUID(str(raw))
    except ValueError:
        return None
