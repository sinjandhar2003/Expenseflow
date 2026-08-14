# ExpenseFlow — Production Readiness Gap Analysis

ExpenseFlow is currently a PoC (see `CLAUDE.md`): one FastAPI process, one
SQLite file, no auth, no tests. This document audits it against a
production bar across ten dimensions. Each gap is classified **Blocking**
(must close before real users/data touch this) or **Deferrable** (acceptable
to ship without, revisit later), with a rough effort estimate.

---

## 1. Authentication and key rotation

**Gap.** No authentication on any endpoint. `submitted_by` and
`decided_by` (`app/schemas.py`) are free-text strings the caller supplies,
not verified identities — anyone can submit as anyone, and anyone can
approve or reject anyone else's expense (`app/routes.py`,
`approve_expense` / `reject_expense`). There is also no role separation:
the API has no concept of "approver" vs. "submitter" beyond whatever name
string is passed in.

The one real secret, `ANTHROPIC_API_KEY`, is read fresh from the
environment on every call (`app/insights.py`, `os.environ.get` inside
`generate_insight`), but it's loaded once into the process environment via
`load_dotenv()` at import time — rotating the key means updating `.env` and
restarting the process. There's no automated rotation path.

**Classification.** **Blocking.** Unauthenticated approve/reject on
financial data is disqualifying for anything beyond a demo.

**Effort.** Medium–Large. Adding an API-key or bearer-token auth layer plus
mapping `decided_by`/`submitted_by` to authenticated identities: ~3–5 days.
Full role-based authorization (only designated approvers can decide) adds
more design work on top of that. Key rotation via a secrets manager with
no-restart reload: ~1 day once the underlying secrets store is chosen.

---

## 2. Input validation

**Gap.** `ExpenseCreate` (`app/schemas.py`) validates `amount_minor > 0`
and that `currency` is a 3-letter alphabetic code, but:
- `description`, `category`, `submitted_by` have no length limit — a
  multi-megabyte string is accepted and written to SQLite as-is.
- `category` is free text, not validated against an allowed set, so
  reporting/filtering by category is only as reliable as caller
  discipline.
- `ExpenseReject.reason` and `ExpenseApprove.decided_by` have the same
  unbounded-length gap.
- The `status` and `category` query params on `GET /expenses`
  (`app/routes.py`, `list_expenses`) aren't validated against known values
  — an unrecognized status silently returns an empty list rather than a
  400, which can mask a caller's typo.
- No request body size limit is configured at the FastAPI/Uvicorn level.

**Classification.** **Blocking** for the length/size limits (resource
exhaustion risk from unbounded text fields); **Deferrable** for the
stricter category enum and query-param validation (a correctness /
usability issue, not a security one).

**Effort.** Small. Adding `Field(max_length=...)` constraints and a body
size limit: well under a day. Turning `category` into an enum or a
DB-backed lookup is a small product decision plus ~0.5 day of work.

---

## 3. Rate limiting

**Gap.** None. No middleware, no per-IP or per-caller throttling anywhere
in `app/main.py`. Two endpoints make this acute:
- `POST /expenses` — unbounded write volume straight into a single SQLite
  file with no backpressure.
- `GET /reports/insights` (`app/routes.py`) — every call triggers a live
  Anthropic API request (`app/insights.py`) with a real cost per call and
  no cap on call frequency. This is a direct cost/abuse vector, not just a
  load one.

**Classification.** **Blocking**, primarily because of the insights
endpoint's per-call external cost with zero access control or throttling.

**Effort.** Small–Medium. A basic per-IP or per-key rate limiter (e.g.
`slowapi`, or rate limiting at a reverse proxy in front of Uvicorn):
~1–2 days including tuning limits per endpoint.

---

## 4. Observability and logging

**Gap.** Logging exists in exactly one place: a single
`logger.error(...)` call in `app/insights.py` when the Anthropic call
fails, using the standard `logging` module with no handler configured (so
by default it goes nowhere unless the process wiring it up configures root
logging). There is:
- No structured/JSON logging.
- No request-level access logging beyond whatever Uvicorn's default
  console output provides.
- No correlation/request IDs threaded through handlers.
- No metrics (request counts, latency, error rates, SQLite write latency).
- No tracing.
- No audit trail of who approved/rejected what beyond the `decided_by`
  column in the DB itself — there's no separate log a reviewer can
  reconstruct after the fact if the DB is disputed.

**Classification.** **Blocking.** Without this, a production incident
(bad approval, stuck request, cost spike from the insights endpoint) is
undebuggable after the fact.

**Effort.** Medium. Structured logging + basic request/response logging
middleware + a metrics endpoint (e.g. Prometheus via
`starlette-exporter` or similar): ~2–3 days for a reasonable baseline.

---

## 5. Error handling

**Gap.** The four core CRUD-style endpoints handle their known failure
modes explicitly (404 on missing id, 409 on invalid state transition), which
is solid. Gaps:
- `app/insights.py` catches a bare `Exception` around the entire Anthropic
  call and always returns a fixed fallback string — this is a deliberate,
  reasonable choice for that one endpoint, but it means a misconfigured API
  key, a network outage, and a malformed response are all indistinguishable
  to the caller. There's no way to tell "insights are down" from "insights
  are down because someone deleted the API key."
- There is no global exception handler in `app/main.py`; any unhandled
  exception anywhere else (e.g. a DB connectivity failure) falls through to
  FastAPI's default handler. That's acceptable (FastAPI doesn't leak
  tracebacks by default), but there's also no consistent error response
  shape enforced across the app beyond the ad hoc `HTTPException(detail=...)`
  calls in `routes.py`.
- No retry/backoff anywhere (the FX provider call doesn't exist yet; when
  it's added, per `docs/ARCHITECTURE.md` §4, its failure handling needs to
  be designed, not just wrapped in a broad `except`).

**Classification.** **Deferrable.** Current behavior is safe (fails closed
with generic messages), just not diagnosable. Should be tightened
alongside observability work (#4), not necessarily before first
deployment.

**Effort.** Small–Medium. Differentiating error types in `insights.py` and
adding a global exception handler with a consistent error envelope: ~1 day.

---

## 6. Database migrations and pooling

**Gap.** There is no migration framework. `app/db.py`'s `init_db()` calls
`Base.metadata.create_all(bind=engine)` once at startup — this creates
tables that don't exist yet but never alters existing ones. Any future
schema change (new column, changed constraint) has no upgrade path; it
requires either manual `ALTER TABLE` outside the app or discarding the
database file, per `docs/HANDOFF.md`.

Separately, the database itself is SQLite
(`SQLALCHEMY_DATABASE_URL = "sqlite:///./expenseflow.db"` in `app/db.py`),
with `check_same_thread: False` but no real connection pool configuration
— SQLite serializes writes at the file level regardless of pool settings.
This is workable for a low-traffic PoC but is a structural limit, not a
tuning knob, once concurrent write load increases.

**Classification.** **Blocking** for the missing migration framework (any
schema change in production is currently unsafe). **Deferrable** for the
SQLite→Postgres move itself, *unless* expected concurrent write volume is
already known to exceed SQLite's comfort zone, in which case it's blocking
too.

**Effort.** Adding Alembic (or equivalent) against the current SQLite
setup: ~1–2 days. Migrating to Postgres with proper connection pooling
(e.g. via `sqlalchemy`'s `QueuePool` tuning): ~3–5 days including data
migration and re-validating the FX/rounding logic against a different
backend.

---

## 7. Secrets management

**Gap.** `ANTHROPIC_API_KEY` lives in a plaintext `.env` file, loaded via
`python-dotenv` (`app/insights.py`). A `.gitignore` now exists and covers
`.env` and `.venv`, so the credential itself is no longer one `git add .`
away from being committed — that part of the original gap is closed.
`expenseflow.db` is **not** covered by `.gitignore`, though, and it can
contain real financial/personal data (see #10); it's still exactly one
`git add .` away from being committed. Beyond that: there's no integration
with a secrets manager (Vault, cloud provider secret store, etc.), and no
documented rotation procedure beyond "edit `.env` and restart."

**Classification.** **Blocking** for adding `expenseflow.db` to
`.gitignore` (same reasoning as before — trivial fix, real risk).
**Deferrable** for secrets-manager integration and a formal rotation
runbook, now that the immediate leak risk is handled.

**Effort.** Trivial for the `.gitignore` addition (minutes). Small for
documenting a manual rotation runbook (~0.5 day). Medium for full secrets
manager integration if that's the target (~1–2 days depending on platform).

---

## 8. Tests and coverage

**Gap.** There are zero test files in the repository (`python -m pytest -q`
currently reports "no tests ran"), despite `pytest` being a declared
convention in `CLAUDE.md`. There is no coverage of:
- The one state machine in the app (submitted → approved/rejected, and the
  409 guard against double-deciding).
- Input validation edge cases (currency code normalization/rejection,
  `amount_minor` boundary at 0).
- The insights endpoint's fallback behavior when the Anthropic call fails.
- The `GET /expenses` filter combinations.

**Classification.** **Blocking.** This is the core business logic of the
whole app (the approve/reject lifecycle) with no regression safety net at
all.

**Effort.** Large relative to the codebase's size, but not in absolute
terms: a reasonably thorough suite (unit tests for schemas, integration
tests for all five endpoints plus insights, using FastAPI's `TestClient`
against a temp SQLite file) is roughly 3–5 days for solid coverage of the
current surface area.

---

## 9. Deployment and health checks

**Gap.** There is no `Dockerfile`, no CI configuration, and no process
manager guidance beyond the dev-mode command in `README.md`
(`uvicorn ... --reload`) — `--reload` is a development flag and should
never run in production (it watches the filesystem and restarts the
process, and typically runs single-worker). There is no `/health` or
`/ready` endpoint; the only thing an orchestrator could currently probe is
`GET /expenses`, which is not designed as a health check (it touches the
DB and returns real data). There is no documented multi-worker or
process-supervisor setup (e.g. Gunicorn managing multiple Uvicorn workers)
for horizontal scaling.

**Classification.** **Blocking.** No containerization, no CI, no health
endpoint, and a dev-only run command together mean there is currently no
defined path to running this anywhere but a developer's machine.

**Effort.** Medium. A `Dockerfile` + a dedicated lightweight `/health`
endpoint + a production run command (no `--reload`, explicit worker count):
~1–2 days. A CI pipeline (lint + test-on-push) adds another ~1 day once
tests exist (#8).

---

## 10. Data privacy for expense data

**Gap.** Expense records contain personal and financial data:
`submitted_by`, `decided_by` (names), `description` and
`rejection_reason` (free text that can easily contain client names,
personal circumstances, or other sensitive detail), and amounts. Gaps:
- **No access control on reads.** `GET /expenses` and
  `GET /expenses/{id}` return full records to any caller — there's no
  concept of "only see your own expenses" or "only approvers see
  everyone's." This compounds gap #1 (no auth) directly into a privacy
  problem, not just a security one.
- **No encryption at rest.** `expenseflow.db` is a plain SQLite file on
  disk; anyone with filesystem access reads everything unencrypted.
- **No data retention or deletion policy.** Nothing ever ages out or can
  be purged (no "right to be forgotten" mechanism, no TTL).
- One thing that *is* already handled well: `app/insights.py`'s
  `_summarize_expenses` only sends `base_amount_minor`, `category`, and
  `status` to the Anthropic API — it deliberately excludes `description`,
  `submitted_by`, and `rejection_reason`. That scoping is worth preserving
  explicitly as a constraint if this endpoint is ever modified, rather than
  something to fix.

**Classification.** **Blocking** for access control on reads (directly
follows from #1). **Deferrable** for encryption at rest and a formal
retention policy, unless a specific compliance regime (GDPR, etc.) already
applies to this data, in which case both become blocking.

**Effort.** Access control: bundled with the auth work in #1, no separate
estimate beyond that. Encryption at rest: small if handled at the
infrastructure layer (encrypted disk/volume), larger if field-level
encryption is required (~2–3 days). Retention/deletion policy: mostly a
product/legal decision; implementation once decided is small (~1 day for a
scheduled purge job).

---

## Summary

| # | Area | Verdict | Rough effort |
|---|---|---|---|
| 1 | Auth & key rotation | Blocking | 3–5 days (+ rotation infra) |
| 2 | Input validation | Blocking (limits) / Deferrable (enums) | <1 day |
| 3 | Rate limiting | Blocking | 1–2 days |
| 4 | Observability & logging | Blocking | 2–3 days |
| 5 | Error handling | Deferrable | ~1 day |
| 6 | Migrations & pooling | Blocking (migrations) / conditional (Postgres) | 1–2 days / 3–5 days |
| 7 | Secrets management | Blocking (`expenseflow.db` in `.gitignore`) / Deferrable (rotation, secrets manager) | minutes–2 days |
| 8 | Tests & coverage | Blocking | 3–5 days |
| 9 | Deployment & health checks | Blocking | 1–2 days (+1 day CI) |
| 10 | Data privacy | Blocking (access control) / conditional (rest) | bundled with #1 / 2–3 days |

Seven of ten areas are outright blocking, and two more are conditionally
blocking depending on data-sensitivity and compliance requirements not
specified in the current brief. This reflects the project's stated status
in `CLAUDE.md` — a PoC for one user journey, not a production system — and
should be treated as a punch list to work through deliberately rather than
evidence anything here was done carelessly.
