"""Clients: the admin finds, edits and emails them. And the unsubscribe link.

``GET /clients``, the short list technicians pick from, is in ``installations``.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from zds.auth import unsubscribe
from zds.auth.deps import SessionDep, SettingsDep, require_role
from zds.domain.errors import InvalidRequest
from zds.domain.states import Role
from zds.models import Site, User
from zds.routers.sites import sites_out
from zds.schemas.accounts import SiteOut
from zds.schemas.clients import (
    ClientDetailOut,
    ClientOut,
    ClientUpdateIn,
    MessageIn,
    MessageOut,
    SiteUpdateIn,
    UnsubscribeIn,
)
from zds.schemas.common import Ok
from zds.services import accounts, clients

router = APIRouter(tags=["clients"])
AdminUser = Annotated[User, Depends(require_role(Role.office))]


async def _detail(session: SessionDep, client_id: uuid.UUID) -> ClientDetailOut:
    client = await clients.get_client(session, client_id)
    sites = await session.scalars(
        select(Site).where(Site.client_id == client_id).order_by(Site.name)
    )
    return ClientDetailOut(
        client=ClientOut.model_validate(client),
        sites=await sites_out(session, list(sites.all())),
        messages=[
            MessageOut.model_validate(row)
            for row in await clients.list_messages(session, client_id)
        ],
    )


@router.get("/clients/directory", response_model=list[ClientOut])
async def directory(_admin: AdminUser, session: SessionDep) -> list[ClientOut]:
    """Every client with their contact details."""
    return [ClientOut.model_validate(row) for row in await clients.list_clients(session)]


@router.get("/clients/{client_id}", response_model=ClientDetailOut)
async def get_client(
    client_id: uuid.UUID, _admin: AdminUser, session: SessionDep
) -> ClientDetailOut:
    return await _detail(session, client_id)


@router.patch("/clients/{client_id}", response_model=ClientDetailOut)
async def update_client(
    client_id: uuid.UUID, body: ClientUpdateIn, _admin: AdminUser, session: SessionDep
) -> ClientDetailOut:
    """Correct their details. Changing the email changes what they sign in with."""
    try:
        await clients.update_client(session, client_id, body.model_dump(exclude_unset=True))
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise InvalidRequest(accounts.EMAIL_TAKEN) from exc
    return await _detail(session, client_id)


@router.patch("/sites/{site_id}", response_model=SiteOut)
async def update_site(
    site_id: uuid.UUID, body: SiteUpdateIn, _admin: AdminUser, session: SessionDep
) -> SiteOut:
    """Correct a site's name or address."""
    site = await clients.update_site(session, site_id, name=body.name, address=body.address)
    out = (await sites_out(session, [site]))[0]
    await session.commit()
    return out


@router.post("/clients/{client_id}/messages", response_model=list[MessageOut], status_code=202)
async def email_client(
    client_id: uuid.UUID,
    body: MessageIn,
    admin: AdminUser,
    session: SessionDep,
    settings: SettingsDep,
) -> list[MessageOut]:
    """Queue an email to one client. The worker sends it."""
    await clients.send_message(
        session,
        message_id=body.id,
        client_id=client_id,
        subject=body.subject,
        body=body.body,
        sent_by=admin.id,
        interval_seconds=settings.mailing_interval_seconds,
    )
    await session.commit()
    return [
        MessageOut.model_validate(row) for row in await clients.list_messages(session, client_id)
    ]


@router.get("/mailing", response_model=list[MessageOut])
async def list_mailings(_admin: AdminUser, session: SessionDep) -> list[MessageOut]:
    """Emails sent to the whole list, with how far each has got."""
    return [MessageOut.model_validate(row) for row in await clients.list_messages(session)]


@router.post("/mailing", response_model=list[MessageOut], status_code=202)
async def email_everyone(
    body: MessageIn, admin: AdminUser, session: SessionDep, settings: SettingsDep
) -> list[MessageOut]:
    """Queue an email to every client on the mailing list, one each, spaced out."""
    await clients.send_message(
        session,
        message_id=body.id,
        client_id=None,
        subject=body.subject,
        body=body.body,
        sent_by=admin.id,
        interval_seconds=settings.mailing_interval_seconds,
    )
    await session.commit()
    return [MessageOut.model_validate(row) for row in await clients.list_messages(session)]


async def _unsubscribe(token: str, session: SessionDep, settings: SettingsDep) -> Ok:
    client_id = unsubscribe.read(token, settings)
    if client_id is None:
        raise InvalidRequest("this unsubscribe link is not valid")
    await clients.unsubscribe(session, client_id)
    await session.commit()
    return Ok(message="You have been taken off the mailing list.")


@router.post("/mailing/unsubscribe", response_model=Ok)
async def unsubscribe_by_page(
    body: UnsubscribeIn, session: SessionDep, settings: SettingsDep
) -> Ok:
    """From the unsubscribe page. Public: the signed token says who it is."""
    return await _unsubscribe(body.token, session, settings)


@router.post("/mailing/unsubscribe/one-click", response_model=Ok)
async def unsubscribe_by_mail_app(token: str, session: SessionDep, settings: SettingsDep) -> Ok:
    """From the unsubscribe button Gmail and others show (RFC 8058)."""
    return await _unsubscribe(token, session, settings)
