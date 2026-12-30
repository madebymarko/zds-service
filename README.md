# ZDS Service

A mobile-first web app for a company that installs and repairs CCTV, gate motors, intercoms
and alarm systems. Clients report faults, technicians fix them and write the invoice, and the
admin sees everything as it happens.

## What it does

**Clients**
- Sign up and list their sites and systems
- Try safe checks with a chatbot, then log a fault
- Get a notification when a technician is assigned, starts work and finishes
- Confirm the fix, rate the job and view or print invoices

**Technicians**
- Receive jobs automatically, matched by skill and then by workload
- Close a job with a resolution report and invoice
- File installation reports, which can enrol a new client

**Admin**
- Watches a live board of faults and can reassign or cancel them
- Finds and edits clients, and emails one of them or the whole mailing list
- Adds technicians and other admins, sets technicians' skills, and deactivates accounts
- Sees every invoice, and can void and reissue one
- Reads client feedback, installation reports and job cards

It installs to a phone's home screen as a PWA and sends push notifications to every role.

## How a fault moves

```
reported -> assigned -> in_progress -> closed -> reopened
```

A fault can be cancelled at any point before it is closed. It stays at `reported` only when no
technician has the right skill. Reopening creates a new child fault that carries the return visit.

## Stack

| Part | Built with |
|---|---|
| API | Python 3.13, FastAPI, SQLAlchemy 2 (async), Alembic |
| Database | PostgreSQL 17, which is also the job queue and the live-update channel |
| Worker | A Python process that sends push notifications and invitations, and writes job cards |
| Web | React 19, TypeScript, Vite, `vite-plugin-pwa` |
| AI | Claude, for the fault chatbot and job card summaries (optional) |

```
Phone / browser ──> Web (Vite) ──/api──> API (FastAPI) ──> PostgreSQL
       ^                                                        │
       └────────────── Web Push <────────── Worker <────────────┘
```

## Getting started

You need [Docker](https://docs.docker.com/get-docker/), [uv](https://docs.astral.sh/uv/) and
Node 22 (or [mise](https://mise.jdx.dev/), which installs it from `mise.toml`).

```bash
git clone https://github.com/madebymarko/zds-service.git
cd zds-service
cp .env.example .env

# Database
docker compose -f infra/compose/docker-compose.yml up -d db

# API: http://localhost:8000
cd api
uv sync --extra dev
uv run alembic upgrade head
uv run python -m zds.seed
uv run uvicorn zds.main:app --reload --port 8000 --loop uvloop --http httptools
```

In a second terminal, the worker:

```bash
cd worker
uv run python -m worker.main
```

In a third, the web app:

```bash
cd web
npm ci
npm run api:types      # needs the API running
npm run dev            # http://localhost:5173
```

### Signing in

There are no passwords. Enter an email and a six-digit code is printed in the API terminal, or
emailed once email is set up. Codes for the accounts below are always printed.
The seed data creates these accounts:

| Role | Email |
|---|---|
| Admin | `office@zds.example` |
| Technician | `tendai@zds.example`, `farai@zds.example` |
| Client | `caretaker@bluestone.example`, `ops@acme.example` |

### Optional features

All are off until configured in `.env`, and the app runs without them.

- **Chatbot and AI job cards:** set `ANTHROPIC_API_KEY`.
- **Email:** set `EMAIL_DRIVER=smtp`, `EMAIL_FROM`, the `SMTP_*` values and `APP_URL`. Then test it
  with `uv run python -m zds.email you@your-domain.com` from `api/`.
- **Push notifications:** run `uv run python -m zds.vapid` from `api/`, copy both keys into
  `.env`, and set `VAPID_SUBJECT` to a real domain. Apple rejects placeholder domains.

Restart the API and worker after changing `.env`.

### Testing on a phone

Push needs HTTPS. With the API and worker running, serve the production build through a
temporary Cloudflare tunnel:

```bash
cd web && npm run build && npm run preview          # port 4173
cloudflared tunnel --url http://localhost:4173      # in another terminal
```

On an iPhone, open the link in Safari and add it to the Home Screen first. iOS only allows push
from there.

## Tests

```bash
cd api
uv run pytest tests/unit                            # no database needed
uv run ruff check . && uv run ruff format --check .
uv run mypy --strict src/zds/domain

cd ../web
npm run typecheck && npm run build
```

The integration tests delete data, so they use a separate database. Create it once:

```bash
docker compose -f infra/compose/docker-compose.yml exec db createdb -U zds zds_test
cd api
export DATABASE_URL=postgresql+asyncpg://zds:zds@localhost:5432/zds_test
uv run alembic upgrade head
uv run python -m zds.seed
PYTHONPATH=../worker/src uv run pytest
```

Run `unset DATABASE_URL` afterwards, or the API will use the test database in that terminal.

## Project layout

```
api/       FastAPI app, database models, migrations and tests
worker/    Push notifications, invitations and job cards
web/       React PWA: client, admin and technician screens
infra/     Docker Compose for local development
PLAN.md    Full specification. "Revision 2" is the current one
CLAUDE.md  Short version of the rules and conventions
```

## Contributing and licence

Please open an issue and wait for a reply before starting work. The code is source-available under
[PolyForm Noncommercial 1.0.0](LICENSE.md). Commercial use needs my written agreement.

## Status

A trial runs at https://zds.codepoint.space. Deploy the current commit with
`infra/deploy/deploy.sh`, which needs the server's SSH key.
