"""The FastAPI application.

One handler maps every ``DomainError`` to its HTTP status, so routers never
raise ``HTTPException`` for a business-rule failure and the same rules hold for
any caller, HTTP or not.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from zds.config import get_settings
from zds.db import dispose_engine
from zds.domain.errors import DomainError
from zds.routers import (
    admins,
    auth,
    chat,
    clients,
    events,
    faults,
    feedback,
    installations,
    invoices,
    job_cards,
    jobs,
    push,
    sites,
    technicians,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("zds")


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    log.info("ZDS API starting")
    log.info("  database      %s", settings.database_url.split("@")[-1])
    log.info(
        "  chatbot       %s", "on" if settings.chat_enabled else "OFF — faults go to the office"
    )
    log.info("  web push      %s", "on" if settings.push_enabled else "off")
    if settings.email_driver == "smtp":
        log.info("  email         sent from %s via %s", settings.email_from, settings.smtp_host)
    else:
        log.info("  email         printed here, not sent (EMAIL_DRIVER=console)")
    if settings.session_secret == "dev-only-not-a-real-secret":
        log.warning("  SESSION_SECRET is the development placeholder. Do not deploy this.")
    yield
    await dispose_engine()
    log.info("ZDS API stopped")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="ZDS Service",
        version="0.1.0",
        summary=(
            "Fault reporting for CCTV, gate, intercom and alarm installations. "
            "Nobody is dispatched until the client has agreed the charge."
        ),
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(DomainError)
    async def domain_error_handler(_request: Request, exc: DomainError) -> JSONResponse:
        """The one place a business-rule failure becomes an HTTP status."""
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": type(exc).__name__, "detail": str(exc)},
        )

    @app.get("/health", tags=["meta"])
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(auth.router)
    app.include_router(faults.router)
    app.include_router(jobs.router)
    app.include_router(invoices.router)
    app.include_router(feedback.router)
    app.include_router(sites.router)
    app.include_router(technicians.router)
    app.include_router(admins.router)
    app.include_router(clients.router)
    app.include_router(installations.router)
    app.include_router(job_cards.router)
    app.include_router(chat.router)
    app.include_router(push.router)
    app.include_router(events.router)
    return app


app = create_app()
