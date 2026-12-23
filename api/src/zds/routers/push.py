"""Web Push subscription registration.

Delivery itself is the worker's job — never a request handler's. These routes
only record where to send.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Header
from sqlalchemy import select

from zds.auth.deps import CurrentUser, SessionDep, SettingsDep
from zds.models import PushSubscription
from zds.schemas.common import Ok
from zds.schemas.push import PushConfigOut, SubscribeIn

router = APIRouter(prefix="/push", tags=["push"])


@router.get("/config", response_model=PushConfigOut)
async def config(settings: SettingsDep, user: CurrentUser) -> PushConfigOut:
    """The VAPID public key the browser needs to subscribe."""
    return PushConfigOut(
        enabled=settings.push_enabled,
        public_key=settings.vapid_public_key if settings.push_enabled else None,
    )


@router.post("/subscribe", response_model=Ok, status_code=201)
async def subscribe(
    body: SubscribeIn,
    user: CurrentUser,
    session: SessionDep,
    # Which device this is ("Android Chrome", "iPhone"), for support only.
    user_agent: Annotated[str | None, Header()] = None,
) -> Ok:
    """Register this browser, or revive it if the endpoint is already known."""
    existing = await session.scalar(
        select(PushSubscription).where(PushSubscription.endpoint == body.endpoint)
    )
    if existing is not None:
        existing.user_id = user.id
        existing.p256dh = body.keys.p256dh
        existing.auth = body.keys.auth
        existing.failed_at = None
        existing.user_agent = user_agent
    else:
        session.add(
            PushSubscription(
                user_id=user.id,
                endpoint=body.endpoint,
                p256dh=body.keys.p256dh,
                auth=body.keys.auth,
                user_agent=user_agent,
            )
        )
    await session.commit()
    return Ok(message="This device will receive notifications.")


@router.post("/unsubscribe", response_model=Ok)
async def unsubscribe(body: SubscribeIn, user: CurrentUser, session: SessionDep) -> Ok:
    subscription = await session.scalar(
        select(PushSubscription).where(
            PushSubscription.endpoint == body.endpoint, PushSubscription.user_id == user.id
        )
    )
    if subscription is not None:
        await session.delete(subscription)
        await session.commit()
    return Ok(message="This device will no longer receive notifications.")
