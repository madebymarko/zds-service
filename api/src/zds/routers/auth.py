"""Sign in with an emailed one-time code. No passwords anywhere."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Request, Response

from zds.auth import otp
from zds.auth import session as session_cookie
from zds.auth.deps import CurrentUser, SessionDep, SettingsDep
from zds.domain.errors import NotAuthenticated
from zds.email import send_sign_in_code
from zds.schemas.auth import Me, RequestCodeIn, RequestCodeOut, VerifyIn
from zds.schemas.common import Ok

log = logging.getLogger("zds.auth")
router = APIRouter(prefix="/auth", tags=["auth"])


def _client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


@router.post("/request-code", response_model=RequestCodeOut)
async def request_code(
    body: RequestCodeIn,
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
) -> RequestCodeOut:
    """Always 200, whether or not the address belongs to an account.

    Rate limited per email and per IP. Do not leak account existence.
    """
    issued = await otp.request_code(
        session, email=str(body.email), settings=settings, ip=_client_ip(request)
    )
    if issued.code is not None:
        await send_sign_in_code(issued.email, issued.code, settings)
    return RequestCodeOut()


@router.post("/verify", response_model=Me)
async def verify(
    body: VerifyIn,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
) -> Me:
    """Exchange a good code for a session cookie."""
    user_id = await otp.verify_code(
        session, email=str(body.email), code=body.code, settings=settings
    )
    if user_id is None:
        raise NotAuthenticated("that code is not valid")

    from sqlalchemy import select

    from zds.models import User

    user = await session.scalar(select(User).where(User.id == user_id))
    assert user is not None  # verify_code only returns ids of active users

    response.set_cookie(
        key=settings.session_cookie_name,
        value=session_cookie.issue(user_id, settings),
        max_age=settings.session_max_age_seconds,
        httponly=True,
        secure=settings.secure_cookies,
        samesite="lax",
        domain=settings.session_cookie_domain,
        path="/",
    )
    return Me.model_validate(user)


@router.get("/me", response_model=Me)
async def me(user: CurrentUser) -> Me:
    return Me.model_validate(user)


@router.post("/sign-out", response_model=Ok)
async def sign_out(response: Response, settings: SettingsDep) -> Ok:
    response.delete_cookie(
        key=settings.session_cookie_name,
        httponly=True,
        secure=settings.secure_cookies,
        samesite="lax",
        domain=settings.session_cookie_domain,
        path="/",
    )
    return Ok(message="Signed out.")
