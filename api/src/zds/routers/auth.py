"""Sign in with an emailed one-time code. No passwords anywhere."""

from __future__ import annotations

import logging

from fastapi import APIRouter, BackgroundTasks, Request, Response
from sqlalchemy.exc import IntegrityError

from zds.auth import otp
from zds.auth import session as session_cookie
from zds.auth.deps import CurrentUser, SessionDep, SettingsDep
from zds.domain.errors import NotAuthenticated
from zds.email import send_sign_in_code
from zds.models import InstallationSource
from zds.schemas.accounts import SignUpIn, SignUpOut
from zds.schemas.auth import Me, RequestCodeIn, RequestCodeOut, VerifyIn
from zds.schemas.common import Ok
from zds.services import accounts

log = logging.getLogger("zds.auth")
router = APIRouter(prefix="/auth", tags=["auth"])


def _client_ip(request: Request) -> str | None:
    """The caller's address, for rate limiting.

    Cloudflare sets ``CF-Connecting-IP`` itself, replacing anything the caller
    sent. In ``X-Forwarded-For`` only the last entry was added by our proxy; the
    earlier ones are whatever the caller claimed.
    """
    cloudflare = request.headers.get("cf-connecting-ip")
    if cloudflare:
        return cloudflare.strip()
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[-1].strip()
    return request.client.host if request.client else None


@router.post("/request-code", response_model=RequestCodeOut)
async def request_code(
    body: RequestCodeIn,
    request: Request,
    background: BackgroundTasks,
    session: SessionDep,
    settings: SettingsDep,
) -> RequestCodeOut:
    """Always 200, whether or not the address belongs to an account.

    Rate limited per email and per IP. Do not leak account existence: the mail
    goes after the response, so a known address does not answer more slowly.
    """
    issued = await otp.request_code(
        session, email=str(body.email), settings=settings, ip=_client_ip(request)
    )
    if issued.code is not None:
        background.add_task(send_sign_in_code, issued.email, issued.code, settings)
    return RequestCodeOut()


@router.post("/signup", response_model=SignUpOut)
async def signup(
    body: SignUpIn,
    request: Request,
    background: BackgroundTasks,
    session: SessionDep,
    settings: SettingsDep,
) -> SignUpOut:
    """A client creates their own account, site and systems, then signs in by code.

    Says the same thing whether or not the address already has an account. For an
    address that does, nothing is created: the owner simply gets a sign-in code,
    as if they had asked for one. Requests count against the same per-IP limit as
    sign-in codes, so the form cannot be used to mint accounts in bulk.
    """
    ip = _client_ip(request)
    _, by_ip = await otp.recent_requests(session, email=str(body.email), ip=ip)
    if ip and by_ip >= settings.otp_requests_per_ip_per_hour:
        return SignUpOut()

    if await accounts.user_by_email(session, str(body.email)) is None:
        account = await accounts.create_client_account(
            session,
            person=body.name,
            email=str(body.email),
            phone=body.phone,
            organisation=body.organisation,
        )
        site, _ = await accounts.add_site(
            session,
            client_id=account.client.id,
            name=body.site.name,
            address=body.site.address,
            kinds=body.site.systems,
            source=InstallationSource.client,
            installed_on=None,
        )
        await accounts.tell_office(
            session,
            kind="client.signed_up",
            client_id=account.client.id,
            site=site,
            kinds=body.site.systems,
        )
        try:
            await session.commit()
        except IntegrityError:
            # The same address signed up twice at once; the other request won.
            await session.rollback()
        else:
            log.info("client signed up: %s", account.client.id)

    issued = await otp.request_code(session, email=str(body.email), settings=settings, ip=ip)
    if issued.code is not None:
        background.add_task(send_sign_in_code, issued.email, issued.code, settings)
    return SignUpOut()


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
