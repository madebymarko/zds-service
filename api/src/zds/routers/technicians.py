"""Technicians: the admin adds them, sets their skills and deactivates them."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.exc import IntegrityError

from zds.auth.deps import SessionDep, require_role
from zds.domain.errors import InvalidRequest
from zds.domain.states import Role
from zds.schemas.technicians import TechnicianIn, TechnicianOut, TechnicianUpdateIn
from zds.services import accounts, technicians

router = APIRouter(
    prefix="/technicians",
    tags=["technicians"],
    dependencies=[Depends(require_role(Role.office))],
)


@router.get("", response_model=list[TechnicianOut])
async def list_technicians(session: SessionDep) -> list[TechnicianOut]:
    """Every technician, deactivated ones last."""
    return [
        TechnicianOut.model_validate(row) for row in await technicians.list_technicians(session)
    ]


@router.post("", response_model=TechnicianOut, status_code=201)
async def add_technician(body: TechnicianIn, session: SessionDep) -> TechnicianOut:
    """Create a technician's account and email them an invitation."""
    try:
        technician_id = await technicians.add_technician(
            session, name=body.name, email=str(body.email), skills=body.skills
        )
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise InvalidRequest(accounts.EMAIL_TAKEN) from exc
    return TechnicianOut.model_validate(
        (await technicians.list_technicians(session, technician_id))[0]
    )


@router.patch("/{technician_id}", response_model=TechnicianOut)
async def update_technician(
    technician_id: uuid.UUID, body: TechnicianUpdateIn, session: SessionDep
) -> TechnicianOut:
    """Rename, change skills, deactivate or reactivate."""
    await technicians.update_technician(
        session,
        technician_id,
        name=body.name,
        skills=body.skills,
        is_active=body.is_active,
    )
    await session.commit()
    return TechnicianOut.model_validate(
        (await technicians.list_technicians(session, technician_id))[0]
    )
