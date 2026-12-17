# ZDS Service

Clients report faults on their CCTV, gate, intercom or alarm installation, agree the call-out
charge before anyone is dispatched, and see the invoice once the job is closed. The office
schedules and quotes; technicians work jobs and record what they replaced.

`PLAN.md` is the full build specification. This file is the short version: the two invariants
and the conventions, so a session does not need to re-read the whole plan.

## The two invariants

These are the reason the system exists. Everything else is negotiable.

**1 — A fault is not reported until the client has agreed the call-out charge.** The charge is
the last step of reporting, not an errand for later. `POST /faults` creates the fault *and*
prices it in the same request and hands back the quote with it, so the client's next screen is
the amount and the warranty condition; their acceptance is what files the report. A fault left
at `quoted` is an unfinished report, and the office is told nothing until the client accepts —
an abandoned report must not page anyone. Reopening is reporting, so it ends the same way: the
child fault comes back priced at nothing, bar any part, for the client to agree.

Dispatch stays structurally impossible before that acceptance, not merely discouraged by the
UI: `triaged` (where a technician starts work) is reachable only from `accepted`, `assigned`
and `reopened`, and `accepted` has exactly one way in — `quoted`, by the client alone. Enforced
server-side on every transition, inside a transaction, with the fault row locked, never in the
client. Both properties are asserted against the `LEGAL` and `ROLE_PERMISSIONS` tables
themselves in `tests/unit/test_states.py`, so an edit that widens either fails loudly.

The fee comes from the fee schedule, never from the chatbot, so reporting ends with the charge
whether or not `ANTHROPIC_API_KEY` is set. The office's `POST /faults/{id}/quote` remains for
the two cases automatic pricing cannot cover: a fault the client declined, and one where
pricing failed (no fee schedule in force, or an installation with no commissioning date).

**2 — The workmanship warranty is void the moment a part is replaced.** Within 30 days of
installation, a fault fixed with no part replaced is free. Replace a part and it becomes
equipment failure: the client pays the call-out and the part. Nobody knows whether a part is
needed until a technician looks, so **the warranty is never settled at quote time** — it is
decided by the parts logged at close. The reason is recorded in full on every invoice, covered
or not, so a disputed charge can be answered from the record.

## Conventions

- Type hints everywhere. `mypy --strict` on `src/zds/domain` at minimum.
- `ruff` for lint and format. Line length 100.
- All money as integer minor units (cents), in USD. Never floats. The currency lives on the
  `fee_schedules` row and is pinned by the quote, so it travels with the amount rather than
  being assumed at the edges — `money()` in `web/src/api/client.ts` only defaults to it.
- All timestamps `timestamptz`, stored UTC, rendered in `Africa/Johannesburg`.
- Dates driving the warranty (`installed_on`, resolution date) are `date`, not `timestamp` —
  the 30-day window is counted in whole days.
- Domain errors are a distinct exception type (`zds.domain.errors.DomainError`), mapped to HTTP
  codes by one handler. Routers do not raise `HTTPException` for business-rule failures.
- Access is scoped in the query, never in the UI. A guessed fault id returns 404 — not 403, and
  never someone else's data.

## Do not

- Do not add Redis, Celery or a message broker. The `notification_outbox` table is the queue.
- Do not change fault state anywhere except `services/transitions.py`.
- Do not work a fault that was reopened. Reopening creates a **child** fault
  (`reopened_from`, `parent_call_out_waived`) which carries the work and the waived
  call-out; the parent moves to `reopened` only to record that it happened and is
  refused any further transition. One invoice per fault, always.
- Do not use `BackgroundTasks` for push delivery — it dies with the process.
- Do not mutate or delete `fee_schedules` rows, or read "current" fees on an invoice. The quote
  pins a version; the invoice reads the pinned version.
- Do not resolve the warranty at quote time.
- Do not filter access in the client. Scope it in the query.
- Do not store session tokens in localStorage.
- Do not provision a NAT Gateway or an ALB.
- Do not add a feature that is not in `PLAN.md` without raising it first.

## Stack — decided, do not substitute

FastAPI on Python 3.13 · PostgreSQL 17 · asyncpg · SQLAlchemy 2.0 async + Alembic · Pydantic v2
· Vite + React + TypeScript with `vite-plugin-pwa` · `sse-starlette` with Postgres
`LISTEN`/`NOTIFY` · a Postgres outbox table drained by a separate worker · `pywebpush` ·
Anthropic Python SDK. **Not** Celery, Redis, RabbitMQ, Kubernetes, SQLModel, Next.js, Lambda,
API Gateway, ALB or NAT Gateway.

## Layout

```
api/src/zds/
  domain/      states · warranty · pricing · classification   ← pure functions, no I/O
  models/      SQLAlchemy models
  schemas/     Pydantic request/response models
  services/    transitions (the ONLY place faults change state) · outbox · assignment
  routers/     auth · faults · quotes · jobs · invoices · chat · events (SSE) · push
  auth/        OTP issue/verify · session cookie · role deps
  chat/        Anthropic client, troubleshooting knowledge, classification
worker/        outbox drain loop
web/           Vite PWA: client · office · tech
infra/         terraform · compose
```

## Commands

```bash
# Postgres on its own. This is all compose is needed for day to day.
docker compose -f infra/compose/docker-compose.yml up -d db
# Or the whole stack in containers: Postgres, the API, the outbox worker.
docker compose -f infra/compose/docker-compose.yml up

cd api
uv run uvicorn zds.main:app --reload --port 8000 --loop uvloop --http httptools
uv run alembic upgrade head               # or `downgrade base` to start over
uv run pytest tests/unit                  # no database needed
uv run ruff check . && uv run ruff format --check .
uv run mypy --strict src/zds/domain
DATABASE_URL=... uv run pytest tests/integration
uv run python -m zds.seed                 # idempotent
uv run python -m zds.vapid                # a VAPID key pair for Web Push

cd ../worker
uv run python -m worker.main              # the outbox drain loop

cd ../web
npm run api:types                         # regenerate from a running API
npm run dev                               # proxies /api to localhost:8000
npm run typecheck && npm run build
npm run preview                           # the real service worker, on :4173
```

Run the API with `uv run uvicorn` against the dockerised Postgres for day-to-day work:
it reloads on save with no image rebuild, and the sign-in codes and the pricing log land
in the terminal rather than in `docker logs`. Compose is for Postgres, for the worker if
you are not running it under `uv`, and for checking the whole thing runs in containers
before a deploy. Both read the same database, so don't run two APIs on :8000 at once.

The integration tests TRUNCATE the fault tables, so they wipe anything you reported
by hand in the dev database. Seed data (clients, sites, users, fees) survives.
`fee_schedules` is append-only, so changing the seeded fee or its currency means
`alembic downgrade base && alembic upgrade head && python -m zds.seed`, not an UPDATE.

Secrets live in a gitignored repo-root `.env`. Compose reads it into the API and worker,
and `Settings` reads it as `../.env` so `uv run` from `api/` finds the same file.
Without `ANTHROPIC_API_KEY` the chatbot is off and faults are classified by the office —
the charge is unaffected, since the fee comes from the fee schedule. Without the VAPID
keys push is off. Both are supported paths, and both are tested.
