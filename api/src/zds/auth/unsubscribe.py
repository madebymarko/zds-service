"""The signed link that takes a client off the mailing list without signing in."""

from __future__ import annotations

import uuid

from itsdangerous import BadSignature, URLSafeSerializer

from zds.config import Settings

SALT = "zds.unsubscribe.v1"


def issue(client_id: uuid.UUID | str, settings: Settings) -> str:
    """Does not expire: an old email's link must still work."""
    return str(URLSafeSerializer(settings.session_secret, salt=SALT).dumps(str(client_id)))


def read(token: str, settings: Settings) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(URLSafeSerializer(settings.session_secret, salt=SALT).loads(token)))
    except (BadSignature, ValueError):
        return None
