# ZDS Service — Build Plan

> **Amendments agreed after this spec was written.** Where the two disagree, these win.
>
> 1. **Reporting ends with the charge.** The spec has the office quote a reported fault and
>    the client accept it as a separate errand. Instead `POST /faults` prices the fault in the
>    same request and returns the quote with it; the client sees the amount and the warranty
>    condition as the last step of reporting, and accepting is what files the report. Dispatch
>    is still gated on that acceptance, unchanged. The office's manual quote route survives for
>    a declined fault and for one automatic pricing could not price.
> 2. **Currency is USD**, not ZAR.
> 3. **Reopening creates a child fault** (§5), and the parent is refused any further transition
>    despite §4's state table allowing `reopened -> assigned/triaged`. One invoice per fault.

A mobile-first PWA for ZDS. Clients report faults on CCTV, gate, intercom or alarm
installations, agree the call-out charge before anyone is dispatched, and see the invoice
once the job is closed. Office schedules and quotes. Technicians work jobs and record
what they replaced.

This document is the build specification. Work through it in phases. Do not skip ahead:
later phases assume the invariants from earlier ones are enforced and tested.

---

## 0. The two invariants

These are the reason the system exists. Everything else is negotiable; these are not.

### Invariant 1 — nobody is dispatched until the client has agreed the charge

The fault state machine must make this structurally impossible, not merely discouraged
by the UI. A fault can only reach `triaged` from `accepted`, `assigned` or `reopened`.
A quote that was never accepted can never become a job.

This is enforced **server-side on every transition**, inside a database transaction,
with the fault row locked. Never in the client.

### Invariant 2 — the workmanship warranty is void the moment a part is replaced

Within 30 days of installation, a fault fixed with **no part replaced** is free.
Replace a part and it becomes equipment failure: the client pays the call-out and
the part.

Nobody knows whether a part is needed until a technician looks, so **the warranty
cannot be settled at quote time**. The sequence is:

| When | What happens |
|---|---|
| Client reports the fault | Chatbot troubleshoots; if unresolved, classifies the fault. Server states the call-out charge and states the warranty *condition* |
| Client accepts | Technician assigned based on availability and capability |
| Technician closes the job | The parts they logged decide the warranty, and the invoice is issued |

The reason is recorded in full on every invoice, covered or not, so a disputed charge
can be answered from the record. Example of the required output:

> Not covered by workmanship warranty: resolved 401 day(s) after installation, outside
> the 30-day window; and 1 part(s) were replaced, so the fault was equipment failure
> rather than workmanship.

The technician's close-job screen must warn them **before** they add a part that doing
so voids the client's warranty.

---

## 1. Stack — decided, do not substitute

| Layer | Choice |
|---|---|
| API | FastAPI, Python 3.13, `uvicorn` with `uvloop` + `httptools` |
| DB | PostgreSQL 17 |
| DB driver | `asyncpg` |
| ORM / migrations | SQLAlchemy 2.0 (async) + Alembic |
| Validation | Pydantic v2 |
| Client | Vite + React + TypeScript, `vite-plugin-pwa` |
| API types | `openapi-typescript` generated from the FastAPI schema, in CI |
| Live updates | `sse-starlette` + Postgres `LISTEN`/`NOTIFY` via asyncpg |
| Background work | Postgres outbox table + separate worker process, `FOR UPDATE SKIP LOCKED` |
| Web Push | `pywebpush` (VAPID) |
| Chatbot | Anthropic Python SDK, streaming, model from `CHAT_MODEL` env |
| Local dev | docker-compose (api, worker, db) |
| Prod | Single EC2 `t4g.small` in `af-south-1`, docker-compose, Cloudflare in front |
| IaC | Terraform |

**Explicitly not using:** Celery, Redis, RabbitMQ, Kubernetes, SQLModel, Next.js,
Lambda, API Gateway, ALB, NAT Gateway, an ORM other than SQLAlchemy. If you think one
of these is needed, stop and say why rather than adding it.

---

## 2. Repository layout

```
zds-service/
├── api/
│   ├── pyproject.toml
│   ├── Dockerfile
│   ├── alembic/
│   │   └── versions/
│   ├── src/zds/
│   │   ├── main.py              # FastAPI app factory, routers, lifespan
│   │   ├── config.py            # pydantic-settings
│   │   ├── db.py                # async engine, session factory
│   │   ├── models/              # SQLAlchemy models
│   │   ├── schemas/             # Pydantic request/response models
│   │   ├── domain/
│   │   │   ├── states.py        # state machine: states + legal transitions
│   │   │   ├── warranty.py      # warranty determination + reason text
│   │   │   └── pricing.py       # fee schedule resolution, invoice totals
│   │   ├── routers/
│   │   │   ├── auth.py
│   │   │   ├── faults.py
│   │   │   ├── quotes.py
│   │   │   ├── jobs.py
│   │   │   ├── invoices.py
│   │   │   ├── chat.py
│   │   │   ├── events.py        # SSE
│   │   │   └── push.py          # subscription registration
│   │   ├── services/
│   │   │   ├── transitions.py   # the ONLY place faults change state
│   │   │   ├── outbox.py
│   │   │   └── assignment.py
│   │   └── auth/                # OTP issue/verify, session cookie, role deps
│   └── tests/
│       ├── unit/                # pricing, warranty, state machine
│       └── integration/         # real DB, skipped unless DATABASE_URL set
├── worker/
│   └── src/worker/main.py       # outbox drain loop
├── web/
│   ├── package.json
│   ├── vite.config.ts
│   └── src/
│       ├── api/generated/       # openapi-typescript output, gitignored
│       ├── routes/
│       │   ├── client/
│       │   ├── office/
│       │   └── tech/
│       └── sw.ts                # service worker: push + shell caching
├── infra/
│   ├── terraform/
│   └── compose/
│       ├── docker-compose.yml       # local dev
│       └── docker-compose.prod.yml
├── CLAUDE.md
└── PLAN.md
```

---

## 3. Data model

Tables and the columns that matter. Add `id` (UUID), `created_at`, `updated_at` to all.

**`clients`** — name, contact details.

**`sites`** — `client_id`, address, `installed_on` (date). The warranty clock runs from
`installed_on`. A client may have several sites.

**`installations`** — `site_id`, `kind` (`cctv` | `gate` | `intercom` | `alarm`),
`installed_on`, notes. Faults attach to an installation.

**`users`** — email, `role` (`client` | `office` | `technician`), `client_id` (null unless
role is client), `is_active`.

**`technician_skills`** — `user_id`, `kind`. Drives assignment.

**`fee_schedules`** — **append-only**. `version` (int, monotonic), `effective_from`,
`call_out_fee`, `currency`, `created_by`. Changing a fee *inserts a new row*. Never update
or delete. Add a DB trigger that raises on UPDATE or DELETE against this table.

**`faults`** — `installation_id`, `client_id` (denormalised for query scoping), `state`,
`reported_by`, `description`, `classification`, `assigned_to`, `reopened_from` (nullable
self-FK), `parent_call_out_waived` (bool).

**`fault_transitions`** — append-only audit. `fault_id`, `from_state`, `to_state`,
`actor_id`, `reason`, `occurred_at`. Every transition writes one row. No exceptions.

**`quotes`** — `fault_id`, `fee_schedule_version` (**pinned at creation**),
`call_out_fee`, `warranty_condition_text`, `issued_at`, `accepted_at`, `declined_at`.
The pinned version means history never rewrites itself.

**`parts_replaced`** — `fault_id`, `description`, `part_cost`, `logged_by`, `logged_at`.
The existence of any row here for a fault is what voids the warranty.

**`invoices`** — `fault_id`, `call_out_amount`, `parts_amount`, `total`,
`warranty_applied` (bool), `reason_text` (**full text, always populated**), `issued_at`.

**`notification_outbox`** — `id`, `kind`, `payload` (jsonb), `target_user_id`,
`available_at`, `attempts`, `locked_at`, `delivered_at`, `last_error`.

**`push_subscriptions`** — `user_id`, `endpoint`, `p256dh`, `auth`, `user_agent`,
`created_at`, `failed_at`.

**`otp_codes`** — `email`, `code_hash`, `expires_at`, `consumed_at`, `attempts`.

---

## 4. The state machine

Define in `domain/states.py` as data, not as scattered `if` statements:

```python
States: reported, quoted, accepted, declined, assigned, triaged,
        resolved, closed, reopened, cancelled

LEGAL: dict[State, frozenset[State]] = {
    reported:  {quoted, cancelled},
    quoted:    {accepted, declined, cancelled},
    accepted:  {assigned, triaged, cancelled},
    declined:  {quoted, cancelled},
    assigned:  {triaged, cancelled},
    triaged:   {resolved, cancelled},
    resolved:  {closed},
    closed:    {reopened},
    reopened:  {triaged, assigned, cancelled},
    cancelled: frozenset(),
}
```

Note that the only states with `triaged` in their target set are `accepted`, `assigned`
and `reopened`. That is Invariant 1, expressed as data. A test must assert this property
directly by inspecting the table, so that a future edit which breaks it fails loudly.

**Every transition goes through `services/transitions.py`** and nowhere else:

1. Open a transaction.
2. `SELECT ... FOR UPDATE` on the fault row. This is not optional — without it two
   concurrent requests can both read `accepted` and both write `triaged`.
3. Check `to_state in LEGAL[fault.state]`; raise a domain error if not.
4. Check the actor's role is permitted to make this specific transition.
5. Apply the state change.
6. Insert the `fault_transitions` row.
7. Insert any `notification_outbox` rows **in the same transaction**.
8. `NOTIFY` on the fault channel.
9. Commit.

Role permissions per transition, as a table alongside `LEGAL`:
- Client may: `reported`→`quoted` (by reporting), accept or decline a quote, reopen a
  closed fault. A client may **never** close their own fault.
- Office may: quote, assign, cancel, close.
- Technician may: `triaged`, `resolved` — and only on faults assigned to them.

---

## 5. Warranty and pricing

`domain/warranty.py` — a pure function, no DB access, fully unit-testable:

```python
def determine(installed_on: date, resolved_on: date,
              parts_count: int, window_days: int = 30) -> WarrantyOutcome
```

Returns `applied: bool` and `reason_text: str`. The reason text is generated for
**both** outcomes — covered and not covered — and must name every factor that was
considered: days elapsed, whether that was inside the window, and the part count.
Match the tone of the example in section 0.

`domain/pricing.py` — resolves the fee schedule version in force on a given date, and
computes invoice totals. Also a pure function. The quote pins the version; the invoice
reads the pinned version, never "current".

**A reopened fault carries no second call-out fee.** When creating a fault with
`reopened_from` set, carry `parent_call_out_waived = True` and have pricing return a
zero call-out for it. Parts on a reopened fault are still charged.

---

## 6. Auth

Email one-time codes. No passwords anywhere in the system.

- `POST /auth/request-code` — rate limited per email and per IP. Always returns 200
  regardless of whether the email exists; do not leak account existence.
- `POST /auth/verify` — compares against the stored hash, enforces expiry and an attempt
  cap, marks the code consumed, issues the session.
- Session is a signed httpOnly, Secure, SameSite=Lax cookie on the shared parent domain
  (`api.` and `app.` subdomains). **No tokens in localStorage.**
- `EMAIL_DRIVER=console` prints the code to the server log instead of sending it. This is
  the default for local dev — the code appears in the terminal running the API.

**Access is scoped in the query, never in the UI.** A client's fault lookup filters by
their own `client_id`; a technician's by assignment. A guessed fault id must return 404,
not 403 and not someone else's data. Write the dependency that enforces this once and use
it on every fault-scoped route. Integration-test it directly.

Seed accounts for development:

| Role | Email |
|---|---|
| Client | `caretaker@bluestone.example`, `ops@acme.example` |
| Office | `office@zds.example` |
| Technician | `tendai@zds.example`, `farai@zds.example` |

---

## 7. Real-time

**Two layers, different problems, different mechanisms.**

*Live in-app updates* — `GET /events` as SSE via `sse-starlette`. On connect, the handler
registers an asyncpg `LISTEN` on channels the user is entitled to, and streams events as
they arrive. Every replica listens to the same Postgres, so this works without a broker.
Scope channel subscriptions by role on connect; never filter in the browser.
Send a heartbeat comment every 25 seconds so proxies don't drop idle connections.

*Background notifications* — Web Push via `pywebpush`.

Rules for push, both non-negotiable:
- **Never send push from a request handler.** The handler writes to
  `notification_outbox` in the same transaction as the state change. A separate worker
  drains it.
- The worker claims rows with `SELECT ... FOR UPDATE SKIP LOCKED LIMIT n`, attempts
  delivery, and on failure backs off exponentially via `available_at`. A `410 Gone` from
  the push service means the subscription is dead — mark `failed_at` and stop retrying
  that endpoint.

**iOS requires the home screen.** Safari only delivers Web Push once the app has been
added to the Home Screen. Installing it is therefore part of the technician handover, not
an optional extra. The account screen must walk the client through installation, with
iOS-specific instructions detected from the user agent.

---

## 8. Chatbot

Anthropic Python SDK, streaming responses to the client.

Purpose: troubleshoot with the client first; if the problem persists, classify the fault
so the server can quote it. The bot does not set prices — it classifies, and the server
states the call-out charge and warranty condition from the fee schedule.

**The app must work without `ANTHROPIC_API_KEY`.** With no key, faults route to the
office for manual quoting rather than dead-ending. This is both the degraded mode and the
circuit breaker when the API is slow or down. Treat it as a first-class path and test it.

Cap conversation length in code — a token limit and a turn limit — since this is the only
line in the cost model that scales with usage rather than uptime.

---

## 9. Build phases

Each phase ends at a checkpoint that must pass before moving on.

**Phase 1 — domain core, no web layer.**
`states.py`, `warranty.py`, `pricing.py` as pure functions. Unit tests covering the
pricing and warranty rules, and tests asserting the state machine rejects every illegal
move — generate the illegal set from the full state product, don't hand-pick cases.
*Checkpoint:* `pytest tests/unit` green, no database needed.

**Phase 2 — schema and migrations.**
SQLAlchemy models, Alembic initial migration, the append-only trigger on `fee_schedules`,
seed script with the accounts and a couple of sites at different installation ages.
*Checkpoint:* migrate up and down cleanly; seed runs; the trigger rejects an UPDATE.

**Phase 3 — transitions service.**
`services/transitions.py` with row locking, the audit row and the outbox write.
*Checkpoint:* integration tests prove dispatch is unreachable without client acceptance,
and that a concurrent double-transition attempt results in exactly one state change.

**Phase 4 — API surface.**
Routers, auth, the query-scoping dependency. OpenAPI schema clean.
*Checkpoint:* the integration suite below passes end to end.

**Phase 5 — worker and push.**
Outbox drain, VAPID setup, subscription registration, retry and backoff.
*Checkpoint:* kill the worker mid-delivery; restart; the notification still arrives
exactly once.

**Phase 6 — client.**
Vite PWA, three role-gated areas, generated API types, service worker, install prompt.
*Checkpoint:* installs to home screen on Android and iOS; shell loads offline; a push
arrives on a locked phone.

**Phase 7 — SSE.**
Live updates for the office board and technician job list.
*Checkpoint:* a transition made in one browser appears in another within a second,
and a dropped connection reconnects without duplicating events.

**Phase 8 — infrastructure.**
docker-compose for prod, Terraform for the `af-south-1` instance, Cloudflare in front,
`pg_dump` to S3 on a cron, EBS snapshots via Data Lifecycle Manager, unattended upgrades.
*Checkpoint:* restore a dump into a scratch container and confirm the data comes back.
An untested backup is not a backup.

---

## 10. Required integration tests

Skipped unless `DATABASE_URL` is set. These drive real faults through the real database
and assert the outcomes that matter:

- recent install, no parts → `$0`, warranty applied, reason text names the window
- recent install, one part → charged in full, reason recorded as equipment failure
- old install → charged
- dispatch unreachable without client acceptance
- a client cannot close their own fault
- a reopened fault carries no second call-out fee
- a client requesting another client's fault id gets 404
- a technician requesting an unassigned fault gets 404
- changing the call-out fee does not alter an existing quote's pinned amount
- two concurrent transitions to `triaged` produce one state change and one audit row

---

## 11. Configuration

| Variable | Notes |
|---|---|
| `DATABASE_URL` | Postgres connection string |
| `SESSION_SECRET` | HMAC key for the session cookie. Generate a real one for production |
| `ANTHROPIC_API_KEY` | For the fault-logging chatbot. Without it the app still works — faults route to the office for manual quoting |
| `CHAT_MODEL` | Defaults to `claude-haiku-5-5` |
| `EMAIL_DRIVER` | `console` prints sign-in codes to the log |
| `VAPID_PUBLIC_KEY` / `VAPID_PRIVATE_KEY` / `VAPID_SUBJECT` | Web Push |
| `WARRANTY_WINDOW_DAYS` | Defaults to 30 |
| `CORS_ORIGINS` | The client origin |

---

## 12. Conventions

- Type hints everywhere. `mypy --strict` on `src/zds/domain` at minimum.
- `ruff` for lint and format.
- All money as integer minor units (cents). Never floats.
- All timestamps `timestamptz`, stored UTC, rendered in `Africa/Johannesburg`.
- Dates that drive the warranty (`installed_on`, resolution date) are `date`, not
  `timestamp` — the 30-day window is counted in whole days.
- Domain errors are a distinct exception type, mapped to HTTP codes by one handler.
  Routers do not raise `HTTPException` for business-rule failures.
- Write `CLAUDE.md` in phase 1 recording these conventions and the two invariants, so
  later sessions do not need this whole document re-read.

---

## 13. Do not

- Do not add Redis, Celery or a message broker. The outbox table is the queue.
- Do not change fault state anywhere except `services/transitions.py`.
- Do not use `BackgroundTasks` for push delivery — it dies with the process.
- Do not mutate or delete `fee_schedules` rows, or read "current" fees on an invoice.
- Do not resolve the warranty at quote time. It is decided by the parts logged at close.
- Do not filter access in the client. Scope it in the query.
- Do not store session tokens in localStorage.
- Do not provision a NAT Gateway or an ALB.
- Do not add a feature that is not in this document without raising it first.
