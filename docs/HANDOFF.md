# ExpenseFlow — Deployment Handoff

## What it does

ExpenseFlow is a small API for one user journey: submit an expense, normalise
it to a base currency (INR), and have someone approve or reject it. It's a
proof of concept — there is no authentication, no multi-tenancy, and no
production hardening. A Streamlit UI (`ui/app.py`) is included for manually
exercising the API but is not required to run it.

## How it works

**Stack:** FastAPI + Uvicorn, SQLAlchemy ORM on a single SQLite file
(`expenseflow.db`), pydantic v2 for validation, httpx for outbound calls,
and the Anthropic API for one feature (spending insights).

**Request flow:**

1. `app/main.py` builds the FastAPI app and, on startup, calls
   `init_db()` (`app/db.py`), which runs
   `Base.metadata.create_all(bind=engine)`. There is no migration
   framework — the schema is created directly from the ORM model the first
   time the app starts against a given database file, and is never altered
   afterward. Changing a column means editing `app/models.py` and manually
   migrating (or discarding) the existing `expenseflow.db`.
2. Every request gets its own `Session` via the `get_db` FastAPI dependency
   (`app/db.py`), closed after the request finishes.
3. All five business endpoints plus the insights endpoint live in
   `app/routes.py` — there's no service layer between routes and the ORM.
4. Money is always integer minor units (paise/cents), never float. See
   [ADR 0001](adr/0001-money-as-integer-minor-units.md) for why.

**Data model:** one table, `expenses`, with a DB-level `CHECK` constraint
restricting `status` to `submitted` / `approved` / `rejected`. Full column
rationale is in `ARCHITECTURE.md`.

**Endpoints:** `POST /expenses`, `GET /expenses`, `GET /expenses/{id}`,
`POST /expenses/{id}/approve`, `POST /expenses/{id}/reject`,
`GET /reports/insights`. Full reference in `README.md`.

## Known gap: FX conversion is not implemented

`docs/ARCHITECTURE.md` describes calling an FX provider and converting
`original_amount_minor` into `base_amount_minor` at write time. That call
does not exist yet — see the `TODO` in `create_expense`
(`app/routes.py`). Today, `POST /expenses` sets `base_amount_minor` equal to
`original_amount_minor` and hardcodes `fx_rate_used = "1"`, regardless of
`currency`. **Every amount in the database today is effectively treated as
already being in INR.** Anyone relying on `base_amount_minor` for reporting
or approval thresholds should know this before trusting the numbers.

## What a deployment engineer needs to know

**Secrets.** The only secret is `ANTHROPIC_API_KEY`, read from the
environment via `python-dotenv` (`app/insights.py`). It's used solely by
`GET /reports/insights`; every other endpoint works with no environment
variables set. If the key is absent or the Anthropic call fails for any
reason, that endpoint logs the error and returns a fixed fallback string
instead of a 5xx — it never brings the rest of the API down. Do not commit
`.env`; inject the key through your deployment platform's secret manager.

**Database.** SQLite, single file, path hardcoded as `./expenseflow.db`
relative to the process's working directory (`app/db.py`,
`SQLALCHEMY_DATABASE_URL`). There is no environment variable to override
this. Practically:
- The file must live on persistent storage that survives restarts/redeploys
  — an ephemeral filesystem (e.g. most container platforms without a
  mounted volume) will silently reset all data.
- SQLite serializes writes; this is fine for a PoC's traffic but will not
  scale to concurrent write-heavy production load. There's no connection
  pooling configuration beyond `check_same_thread: False`.
- There's no backup/restore tooling — back up the `.db` file directly if
  data needs to persist across environments.

**Ports.** The API has no hardcoded port (`uvicorn` default is 8000). The
Streamlit UI defaults to calling the API at `http://127.0.0.1:8001`
(`ui/app.py`, `API_BASE`), overridable via the `API_BASE` env var. If you
deploy the API and UI separately, make sure `API_BASE` is set on the UI's
side to point at wherever the API actually lands.

**No auth.** Every endpoint is open — `submitted_by` and `decided_by` are
free-text fields, not authenticated identities, and nothing stops one caller
from approving another's expense or impersonating any name. If this goes
anywhere beyond a demo, an auth layer sits in front of this, not inside it.

**No CORS configuration.** `app/main.py` does not add
`CORSMiddleware`. If the UI or any other browser client is served from a
different origin than the API, cross-origin requests will fail until that's
added.

**Health checks.** There is no `/health` or `/ready` endpoint. Use
`GET /expenses` (cheap, always 200) as a liveness probe if your platform
needs one, or add a dedicated endpoint before relying on this in an
orchestrator that expects one.

**Logging.** Only `app/insights.py` logs anything (a single `logger.error`
on Anthropic call failure), via the standard `logging` module with no
handler configured — so by default this goes nowhere unless the process
that runs Uvicorn configures root logging. There is no access logging
beyond whatever Uvicorn provides by default.

**Dependencies.** There is no `requirements.txt` or `pyproject.toml` in the
repo — see `README.md` for the explicit `pip install` list. If you add a
dependency-locking step to a deployment pipeline, that file needs to be
created first (and per `CLAUDE.md`, any *new* third-party dependency beyond
what's already imported should be raised with the project owner first).

**Tests.** `python -m pytest -q` is the documented test command, but there
are no test modules in the repo yet — a deploy pipeline should not assume
test coverage exists today.
