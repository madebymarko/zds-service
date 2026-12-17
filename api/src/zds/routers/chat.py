"""The fault-logging chatbot.

Without ``ANTHROPIC_API_KEY`` — or when the API is unreachable — these routes
report that the assistant is unavailable and the client reports the fault
directly, for the office to quote by hand. That path is tested; it is not an
error state.
"""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import AsyncIterator

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from zds.auth.deps import CurrentUser, SessionDep, SettingsDep
from zds.chat import service as chat
from zds.domain.classification import InstallationKind
from zds.domain.errors import NotFound
from zds.domain.states import Role
from zds.models import Installation, Site, User
from zds.schemas.chat import ChatIn, ChatStatusOut, ClassifyOut

log = logging.getLogger("zds.chat")
router = APIRouter(prefix="/chat", tags=["chat"])

OFFICE_FALLBACK = (
    "The assistant is not available right now, so we will skip the usual checks. "
    "Describe the problem in your own words — you will still see the call-out charge "
    "before you finish, and nobody is sent out until you have agreed it."
)


async def _installation_kind(
    session: AsyncSession, installation_id: uuid.UUID, user: User
) -> InstallationKind:
    """The installation's kind, scoped to what the caller may see."""
    query = (
        select(Installation.kind)
        .join(Site, Site.id == Installation.site_id)
        .where(Installation.id == installation_id)
    )
    if user.role is Role.client:
        query = query.where(Site.client_id == user.client_id)
    kind = await session.scalar(query)
    if kind is None:
        raise NotFound("no such installation")
    return kind


@router.get("/status", response_model=ChatStatusOut)
async def status(settings: SettingsDep, user: CurrentUser) -> ChatStatusOut:
    if chat.available(settings):
        return ChatStatusOut(
            available=True,
            message="The assistant can try a few safe checks with you before logging a fault.",
        )
    return ChatStatusOut(available=False, message=OFFICE_FALLBACK)


@router.post("/reply")
async def reply(
    body: ChatIn,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
) -> StreamingResponse:
    """Stream the assistant's next troubleshooting message.

    Server-sent events: ``delta`` events carry text, a final ``done`` event
    closes, and an ``unavailable`` event tells the client to fall back to the
    office.
    """
    kind = await _installation_kind(session, body.installation_id, user)
    history = [chat.Turn(role=t.role, content=t.content) for t in body.history]

    async def events() -> AsyncIterator[str]:
        if not chat.available(settings):
            yield _sse("unavailable", {"message": OFFICE_FALLBACK})
            return
        try:
            async for text in chat.stream_reply(history, kind=kind, settings=settings):
                yield _sse("delta", {"text": text})
        except chat.ChatUnavailable as exc:
            log.info("chat fell back to the office: %s", exc)
            yield _sse("unavailable", {"message": OFFICE_FALLBACK})
            return
        yield _sse("done", {})

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.post("/classify", response_model=ClassifyOut)
async def classify(
    body: ChatIn,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
) -> ClassifyOut:
    """Turn the conversation into a classification the office can quote from.

    If the assistant cannot be reached, the fault is still reportable — it just
    arrives unclassified and the office quotes it by hand.
    """
    kind = await _installation_kind(session, body.installation_id, user)
    history = [chat.Turn(role=t.role, content=t.content) for t in body.history]

    if not chat.available(settings):
        return ClassifyOut(
            classification=None,
            summary=_client_words(history),
            routed_to_office=True,
        )
    try:
        summary = await chat.classify(history, kind=kind, settings=settings)
    except chat.ChatUnavailable as exc:
        log.info("classification fell back to the office: %s", exc)
        return ClassifyOut(
            classification=None,
            summary=_client_words(history),
            routed_to_office=True,
        )

    return ClassifyOut(
        classification=summary.classification,
        summary=summary.summary,
        client_checks_exhausted=summary.client_checks_exhausted,
        urgent=summary.urgent,
        routed_to_office=False,
    )


def _client_words(history: list[chat.Turn]) -> str:
    """What the client typed, when there is no model to summarise it."""
    said = [turn.content for turn in history if turn.role == "user"]
    return "\n\n".join(said) if said else "No description given."


def _sse(event: str, data: dict[str, object]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"
