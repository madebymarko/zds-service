"""Admins: an admin adds another, renames them or deactivates them."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.exc import IntegrityError

from zds.auth.deps import SessionDep, require_role
from zds.domain.errors import InvalidRequest
from zds.domain.states import Role
from zds.models import User
from zds.schemas.admins import AdminIn, AdminOut, AdminUpdateIn
from zds.services import accounts, admins

router = APIRouter(prefix="/admins", tags=["admins"])
AdminUser = Annotated[User, Depends(require_role(Role.office))]


@router.get("", response_model=list[AdminOut])
async def list_admins(_admin: AdminUser, session: SessionDep) -> list[AdminOut]:
    """Every admin, deactivated ones last."""
    return [AdminOut.model_validate(user) for user in await admins.list_admins(session)]


@router.post("", response_model=AdminOut, status_code=201)
async def add_admin(body: AdminIn, _admin: AdminUser, session: SessionDep) -> AdminOut:
    """Create an admin's account and email them an invitation."""
    try:
        user = await admins.add_admin(session, name=body.name, email=str(body.email))
        out = AdminOut.model_validate(user)
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise InvalidRequest(accounts.EMAIL_TAKEN) from exc
    return out


@router.patch("/{admin_id}", response_model=AdminOut)
async def update_admin(
    admin_id: uuid.UUID, body: AdminUpdateIn, admin: AdminUser, session: SessionDep
) -> AdminOut:
    """Rename, deactivate or reactivate. Nobody can deactivate themselves."""
    user = await admins.update_admin(
        session, admin_id, actor_id=admin.id, name=body.name, is_active=body.is_active
    )
    out = AdminOut.model_validate(user)
    await session.commit()
    return out
