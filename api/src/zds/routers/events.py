"""Live in-app updates over SSE, backed by Postgres LISTEN/NOTIFY.

Every API replica listens to the same Postgres, so this needs no broker.

**Channels are scoped by role on connect**, never filtered in the browser: a
client listens only to their own client channel, a technician to their own, and
the office to the office channel. A heartbeat comment every 25 seconds keeps
proxies from dropping an idle connection.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import AsyncIterator

import asyncpg
from fastapi import APIRouter, Request
from sse_starlette.sse import EventSourceResponse

from zds.auth.deps import CurrentUser, SettingsDep
from zds.config import Settings
from zds.domain.states import Role
from zds.models import User
from zds.services import outbox

log = logging.getLogger("zds.events")
router = APIRouter(tags=["events"])

HEARTBEAT_SECONDS = 25


def channels_for(user: User) -> list[str]:
    """The channels this user is entitled to. Decided here, on the server."""
    if user.role is Role.office:
        return [outbox.OFFICE_CHANNEL]
    if user.role is Role.technician:
        return [outbox.technician_channel(user.id)]
    if user.client_id is not None:
        return [outbox.client_channel(user.client_id)]
    return []


def _raw_dsn(settings: Settings) -> str:
    """asyncpg wants a plain Postgres URL, without SQLAlchemy's driver suffix."""
    return settings.database_url.replace("postgresql+asyncpg://", "postgresql://")


@router.get("/events")
async def events(request: Request, user: CurrentUser, settings: SettingsDep) -> EventSourceResponse:
    channels = channels_for(user)

    async def stream() -> AsyncIterator[dict[str, str]]:
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=100)
        connection = await asyncpg.connect(dsn=_raw_dsn(settings))

        def on_notify(_conn: object, _pid: int, _channel: str, payload: str) -> None:
            with contextlib.suppress(asyncio.QueueFull):
                queue.put_nowait(payload)

        try:
            for channel in channels:
                await connection.add_listener(channel, on_notify)
            log.info("SSE open for %s on %s", user.email, channels)

            yield {
                "event": "ready",
                "data": json.dumps({"channels": channels}),
            }

            while True:
                if await request.is_disconnected():
                    break
                try:
                    payload = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_SECONDS)
                except TimeoutError:
                    # A comment, so proxies keep the connection open.
                    yield {"comment": "keep-alive"}
                    continue
                yield {"event": "fault", "data": payload}
        finally:
            for channel in channels:
                with contextlib.suppress(Exception):
                    await connection.remove_listener(channel, on_notify)
            await connection.close()
            log.info("SSE closed for %s", user.email)

    return EventSourceResponse(stream())
