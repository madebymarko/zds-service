# ZDS Service — Build Plan

> **Revision 2 (agreed 2026-12-22) replaces §0's two invariants and much of §3–§5 and §8.**
> Read [Revision 2](#revision-2--the-zds-workflow) first; where it disagrees with anything
> below, including the older amendments, Revision 2 wins.

> **Amendments agreed after this spec was written.** Where the two disagree, these win.
> (Amendment 1 is withdrawn by Revision 2: the client no longer agrees a charge before
> dispatch.)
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

---

## Revision 2 — the ZDS workflow

The owner's workflow, as agreed on 2026-12-22. It drops both of §0's invariants and adds
installation reports, self-signup, automatic assignment, client confirmation, ratings and
feedback, printable invoices and job cards.

### R2.0 What changed and why

| Before | Now | Decided by the owner |
|---|---|---|
| Client agrees the call-out charge before anyone is dispatched (Invariant 1) | Fault is logged, the admin is notified and a technician is assigned at once. The chatbot tells the client **before logging** that a call-out fee may be charged, plus the cost of any spare parts | "drop it but inform the client through the chatbot" |
| Invoice computed from the pinned fee schedule and the 30-day warranty rule (Invariant 2) | **The technician writes the invoice**: call-out fee, parts and their costs, and whether warranty applies. Every invoice is visible to the admin | "tech sets fee too and these invoices are seen by admin" |
| Warranty decided automatically from installation age and parts count | Warranty is the **technician's call** at invoicing, with a written reason | "lets drop the warranty. this can be determined by the tech" |
| Office closes the job after the technician resolves it | **The technician closes the job** by submitting the resolution report and invoice. The client is then asked whether it was fixed; "no" reopens it | "Tech closes" |

`domain/warranty.py` and the automatic invoice calculation are retired. The fee schedule
stays, append-only, as the **standard rate**: the chatbot quotes it in its notice, and the
technician's invoice form starts from it. The technician can change it.

> **2026-12-23, the owner: "call out fee is determined by the technician when invoicing
> customer after fault resolution."** The charge notice names no amount, the close form's
> call-out starts empty with no reason needed, and `fee_schedules` now supplies only the
> currency. Wherever R2 below says "standard rate", read this. The return visit keeps its
> rule: the call-out starts at $0 and charging one needs a reason.

### R2.1 The new rules

These replace §0. They are what the tests protect.

**Rule 1: no fault is logged without the charge notice.** The report the client files
records the exact notice text they were shown (`faults.charge_notice_text`) and when
(`charge_notice_shown_at`). `POST /faults` refuses a report without it. The notice reads, for
example: *"A call-out fee may be charged (standard rate $45.00), plus the cost of any spare
parts installed. The technician confirms the final amount on the invoice."* It is
built by the server from the fee schedule, never written by the model, so it is the same
with or without `ANTHROPIC_API_KEY`.

**Rule 2: the invoice is what the technician wrote, and the admin sees all of it.** Every
invoice records who wrote it, the call-out amount, each part and its cost, whether warranty
was applied, and the technician's reason (required when warranty is applied or the call-out
differs from the standard rate). Every issued invoice notifies the admin in real time.
Invoices are immutable once issued. The admin can **void and reissue**, which keeps the voided
one, but never edit one in place.

Unchanged from before: state changes only in `services/transitions.py`, with the row locked,
an audit row per transition and outbox rows in the same transaction. Access is scoped in the
query, and a guessed id returns 404. One invoice per fault (voided ones excepted). Reopening
creates a child fault.

### R2.2 State machine (replaces §4)

```
reported  -> assigned, cancelled            system (auto-assign) or admin
assigned  -> assigned, in_progress, cancelled   admin reassigns; technician starts
in_progress -> closed, cancelled            technician closes with report + invoice
closed    -> reopened                       client ("not fixed") or admin
reopened  -> (nothing; the child fault carries the work)
cancelled -> (nothing)
```

`quoted`, `accepted`, `declined`, `triaged` and `resolved` leave the state machine. The
Postgres enum keeps the old labels, because removing enum values is a table rewrite. The
migration moves any live faults to the nearest new state, and `LEGAL` no longer reaches
the old ones. `assigned -> assigned` is the admin override: it writes an audit row naming
the old and new technician.

Roles:
- **Client:** reports (creating at `reported`), reopens a closed fault of their own. Never
  closes.
- **Admin** (the `office` role, renamed in the UI): assigns, reassigns, cancels, reopens,
  voids and reissues invoices.
- **Technician:** starts and closes faults assigned to them, and only those.
- **System:** the actor for auto-assignment. Audited as `actor_role = system`.

### R2.3 Reporting a fault

1. A client without an account signs up (R2.6). A client with one signs in.
2. They pick the site and system (CCTV, gate motor, intercom or alarm) and describe the
   problem to the chatbot, which walks through the safe checks in
   `chat/knowledge/troubleshooting.md` for that system.
3. If the checks don't fix it, the chatbot shows the charge notice (Rule 1). The client
   taps "Log the fault".
4. In the same transaction: the fault is created, a technician is chosen (R2.4), the fault
   moves to `assigned`, and outbox rows go to the admin ("new fault, assigned to X") and the
   technician ("new job").
5. If no capable technician is active, the fault stays `reported` and the admin is told
   "new fault, **unassigned**".

Without `ANTHROPIC_API_KEY` the chat step is a static checklist rendered from the same
knowledge file, and the admin classifies the fault. Everything else is identical.

The knowledge file has **no intercom section**. Until ZDS supplies intercom tips, an
intercom report skips straight to the notice.

### R2.4 Assignment

"The chatbot assigns" means the server assigns as part of logging the fault, using
`services/assignment.py`: capable first (`technician_skills`), then least-loaded (open
faults in `assigned` / `in_progress`), and ties broken by name. The model does not choose. A
deterministic rule is faster, costs nothing per fault, and works without an API key. The
admin can override at any time before `closed`. Both the old and the new technician are
notified.

### R2.5 Working and closing a job

The technician taps **Start** (`assigned -> in_progress`, stamping `started_at`), then
**Close job**, which submits in one request:

- **Resolution report**: fault as found, how it was resolved, spare parts installed.
- **Time spent**: minutes, prefilled from `started_at` to now, and editable.
- **Invoice**: call-out fee (prefilled from the standard rate, or $0 on a reopened child),
  each part with its cost, warranty applied yes/no, and reason.

This moves the fault to `closed`, writes `fault_reports` and `invoices` and the invoice
lines, and puts outbox rows in for the admin ("job closed, invoice $X"), the client
("invoice ready, was it fixed?") and the job-card generator (R2.8).

**Printable invoice.** `GET /invoices/{id}` renders as a print-styled page. "Download PDF"
uses the browser's print-to-PDF. No PDF library on the server. Clients, the
technician who wrote it, and the admin can all open it, scoped in the query as usual.

### R2.6 Accounts, sites and installations

**Self-signup.** `POST /auth/signup` takes the client's name, email and phone, and sends a
sign-in code (same OTP flow, same rate limits, and it still never reveals whether an email
exists). On first verify it creates the `clients` row and a `client`-role user. The client
then adds sites (name, address) and the systems at each site. Their `installed_on` is
optional, since it no longer drives anything automatic. Self-added installations are marked
`source = client`.

**Installation report** (technician). A technician who has finished an install files a
report: the client (existing, found by email, or new), the site, the systems installed
(`source = zds`, `installed_on` = the report date), the work done and the time spent. If the
client is new, this **enrolls** them: it creates the client and user and emails an invitation
to sign in. Filing notifies the admin and queues a job card.

### R2.7 Confirmation, ratings and feedback

After an installation report or a fault closure, the client is asked, in the app and by
push:
- for a fault: **"Was the fault resolved?"** Yes or No. No reopens it as a child fault
  (call-out prefilled at $0 on the child's invoice) and alerts the admin.
- a **rating** of 1–5 and optional written feedback.

One `feedback` row per (client, subject), where the subject is a fault or an installation
report. Every submission notifies the admin in real time. The admin has a feedback list with
ratings, filterable by technician and system type.

### R2.8 Job cards

A job card is a short summary of one installation report or one fault report: what was
done, time spent, parts used, and the outcome. It goes to the admin.

- The **worker** generates it from an outbox row (`kind = job_card`), never the request
  handler, so closing a job never waits on the model.
- With `ANTHROPIC_API_KEY`, Claude (`CHAT_MODEL`) writes the summary from the report's
  stored fields. Without one, or if the call fails after retries, a plain template fills it
  from the same fields. A job card always arrives.
- Stored in `job_cards` (subject, technician, minutes, parts, summary text, generator =
  `model` or `template`). The admin sees a list and a weekly view per technician.

### R2.9 Data model additions

- `faults`: `charge_notice_text`, `charge_notice_shown_at`, `started_at`.
- `installations`: `installed_on` becomes nullable; add `source` (`zds` | `client`).
- `installation_reports`: `technician_id`, `client_id`, `site_id`, `work_done`,
  `minutes_spent`, `filed_at`, and links to the installations it created.
- `fault_reports`: `fault_id` (unique), `technician_id`, `found`, `resolution`,
  `minutes_spent`, `filed_at`.
- `invoices`: add `written_by`, `voided_at`, `voided_by`, `void_reason`, `replaces_id`.
  `warranty_applied` and `reason_text` are now entered by the technician. The unique
  constraint on `fault_id` becomes partial: unique where `voided_at IS NULL`.
- `invoice_lines`: `invoice_id`, `kind` (`call_out` | `part`), `description`, `amount`.
  These replace `parts_replaced` for new work. The old table is kept read-only for history.
- `feedback`: `client_id`, `subject_kind`, `subject_id`, `resolved` (nullable bool, faults
  only), `rating` (1–5), `comment`, `submitted_at`. Unique on (`subject_kind`, `subject_id`).
- `job_cards`: `subject_kind`, `subject_id`, `technician_id`, `minutes_spent`,
  `summary`, `generator`, `generated_at`.
- `quotes` is no longer written. It is kept for history.

### R2.10 Speed and scale

The stack in §1 stands. One `t4g.small` with Postgres comfortably serves a single
installer's clients and staff. The things that keep it fast are already rules: no model
call on a request path except the client's own chat stream, push and job cards in the
worker, and SSE over `LISTEN`/`NOTIFY` with no broker. Add the indexes the new lists need
(feedback by technician, job cards by technician and week, invoices by `written_by`).

### R2.11 Build phases (after Phase 8)

Each phase ends with unit and integration tests green, and `npm run typecheck && build`.

- **Phase 9: rules and state machine.** New `LEGAL`/`ROLE_PERMISSIONS` and tests, the
  migration that moves live faults to the new states, the charge notice on `POST /faults`,
  and removal of the quote step from the client UI.
- **Phase 10: auto-assignment.** Assignment inside the report transaction, the admin
  override, and notifications to the admin and to the old and new technician.
  *Done together with Phase 9*, since without the quote step a fault had no other way to
  reach a technician. Phase 9 also moved closing to the technician; until Phase 11 the
  invoice is still computed from the standard rate in force on the day the fault was
  logged, plus parts, with the old warranty rule.
- **Phase 11: closing a job.** Fault report, time spent, technician-written invoice with
  lines, admin notification, void and reissue, and the print view.
  *Done.* The automatic warranty rule (`domain/warranty.py`, `WARRANTY_WINDOW_DAYS`) and
  the warranty preview are gone; `domain/invoicing.py` checks what the technician wrote.
  Parts are invoice lines, entered on the close form; `parts_replaced` is read-only
  history. Decisions made while building it: a **paid** invoice cannot be voided (the
  replacement would ask the client to pay again); a database trigger enforces
  immutability (only `paid_at` and the void columns may be set, once); on reissue the
  reason starts empty, since the old one explained the old amounts.
- **Phase 12: confirmation and feedback.** "Was it fixed?", reopen on No, ratings, and the
  admin feedback list.
  *Done.* "No" reopens the fault and records the answer in **one** transaction with the
  parent locked (`transitions.reopen_fault`); before, reopening was two transactions and
  two concurrent reopens could make two children. Feedback is client-only; technicians
  do not see it. `feedback` copies the technician and system kind so the admin's list
  filters without joins; its totals cover every matching row, not just those listed.
  The client app reopens through feedback only. `POST /faults/{id}/reopen` still accepts
  a client or the admin, so a reopen without feedback is possible through the API.
- **Phase 13: self-signup and sites.** Signup, adding sites and systems.
  *Done.* `POST /auth/signup` answers the same for a known address (which just gets a
  sign-in code, nothing created) and counts against the per-IP code limit.
  `installed_on` is nullable on sites and installations; `installations.source` says who
  added a system (`zds` or `client`). A site cannot list the same kind twice.
- **Phase 14: installation reports.** Filing, enrolling a new client, the invitation
  email, and feedback on installations.
  *Done.* One transaction creates the client and user (if new), the site (if new), the
  systems and the report; the invitation (console driver) goes after commit. A system
  the client listed themselves is **taken over** by the report (becomes `zds`, gets the
  date) rather than duplicated; one ZDS already installed is refused. An address that
  already has an account is refused, so the technician picks the existing client.
- **Phase 15: job cards.** Worker generation with Claude and the template fallback, and the
  admin views.
  *Done.* Closing a job or filing an installation adds a `job_card` outbox row with no
  target user (`target_user_id` is nullable only for that kind, by a check constraint).
  The worker runs a second loop for these, one row at a time, so a model call never
  delays a push. `JOB_CARD_MODEL` (default `claude-haiku-5-5`, low effort, server-side
  refusal fallbacks) writes the text and is told not to state money or time; the card
  shows those from the database. No key, an API error, a timeout, a refusal or a reply
  naming money falls back to the template. Writing is idempotent per subject. The admin
  is notified; `/job-cards/week` gives per-technician totals.
- **Phase 16: real email.** Asked for by the owner on 2026-12-29.
  *Done.* `EMAIL_DRIVER=smtp` sends through the `SMTP_*` account (Zoho). Sign-in codes go
  from the API just after the response, so timing does not reveal who has an account; they
  are not queued, because only a code's hash is stored. Invitations are `email.*` outbox
  rows, sent by a third worker loop with retries. Reserved domains (`.example`) are always
  printed, never sent. The per-IP limit no longer trusts an address the caller supplies.
- **Phase 17: technicians.** Asked for by the owner on 2026-12-29.
  *Done.* The admin adds a technician (name, email, skills), who is invited by email,
  changes their name and skills, and deactivates or reactivates them, at `/technicians`
  from the account page. Deactivating signs them out and is refused while they hold open
  jobs. The email cannot be changed: it is how they sign in. Nobody is ever deleted.
- **Phase 18: admins, and going live.** Asked for by the owner on 2026-12-30.
  *Done.* An admin adds, renames, deactivates and reactivates other admins at `/admins`.
  Nobody can deactivate themselves, so one always remains. The live trial runs at
  https://zds.codepoint.space on one Lightsail server (1 GB, eu-west-2) with Docker Compose
  and Caddy (`infra/deploy`). This replaces §7's EC2, Terraform and Cloudflare for now.
  The server is shared with the hotspot hub (repo `codepoint-mikhmon-basic`,
  https://hub.codepoint.space): ZDS's Caddy also serves the sites in `/opt/zds/sites`.
  `zds.setup` gives an empty live database its call-out fee and first admin; the demo seed
  never runs there.
- **Phase 19: clients.** Asked for by the owner on 2026-12-30.
  *Done.* The admin searches clients at `/clients`, sees their contact details, sites, faults
  and emails, and corrects their details and site addresses. Changing a client's email changes
  their sign-in. The admin can email one client, or everyone on the mailing list: one copy
  each through the outbox, `MAILING_INTERVAL_SECONDS` apart (30), because the same Zoho
  account sends sign-in codes and Zoho blocks bulk senders. List emails carry a signed
  unsubscribe link; `clients.unsubscribed_at` never stops codes or personal emails.

Required integration tests replacing §10's warranty and quote tests:
- `POST /faults` without the charge notice is refused, and with it the fault lands
  `assigned` to the least-loaded capable technician, with outbox rows for admin and tech.
- No capable technician: the fault stays `reported`, and the admin is told it is unassigned.
- Admin override writes an audit row and notifies both technicians.
- A technician cannot start or close a fault not assigned to them (404).
- A client cannot close their own fault.
- Closing without a report or invoice is refused. Closing writes exactly one live invoice
  and notifies the admin.
- An issued invoice cannot be edited. Void and reissue keeps both.
- "Not fixed" creates a child fault with the call-out prefilled at $0.
- A client cannot rate another client's fault (404) or rate the same subject twice.
- A job card is produced with and without `ANTHROPIC_API_KEY`.
- Two concurrent closes produce one state change and one invoice.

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
| `EMAIL_DRIVER` | `console` prints email to the log; `smtp` sends it |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `EMAIL_FROM`, `EMAIL_FROM_NAME` | The sending account |
| `APP_URL` | Where links in emails point |
| `VAPID_PUBLIC_KEY` / `VAPID_PRIVATE_KEY` / `VAPID_SUBJECT` | Web Push |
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
