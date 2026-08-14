# ExpenseFlow Architecture

PoC expense submission and approval API. One user journey: submit an expense,
convert it to base currency (INR), approve or reject it.

## 1. `expenses` table schema

| Column | Type | Null? | Why it exists |
|---|---|---|---|
| `id` | INTEGER PK, autoincrement | no | Stable identifier for the approve/reject lifecycle. |
| `description` | TEXT | no | Human-readable reason for the spend; required for any approver to make a decision. |
| `category` | TEXT | no | Expense category (e.g. `"travel"`, `"meals"`); lets approvers and reporting group spend by type. |
| `submitted_by` | TEXT | no | Accountability — who is claiming this expense. No auth system in the brief, so this is a plain identifier field, not a FK to a users table. |
| `original_amount_minor` | INTEGER | no | The amount as entered, in minor units of the *original* currency. Integer per the money rule — never float. |
| `original_currency` | TEXT (ISO 4217, e.g. `"USD"`) | no | Needed to know what was converted and to re-derive/audit the conversion later. |
| `fx_rate_used` | TEXT (exact decimal string as returned by provider) | no | Audit trail. Stored as text, not REAL, because it's the *evidence* of a conversion, not a value we do further arithmetic on — text preserves exact precision from the FX provider's response instead of introducing float error at rest. |
| `base_amount_minor` | INTEGER | no | The normalized INR amount, integer minor units. This is the number every downstream decision (approve/reject, reporting) actually uses — original amount is provenance, this is the operative value. |
| `status` | TEXT, CHECK IN ('submitted','approved','rejected') | no, default `'submitted'` | Drives the one lifecycle in the brief. A CHECK constraint instead of a free string prevents typo'd states from ever landing in the DB. |
| `decided_by` | TEXT | yes | Who approved/rejected. Null until a decision is made. |
| `decided_at` | DATETIME | yes | When the decision was made. Null until decided. |
| `rejection_reason` | TEXT | yes | Only meaningful on rejection; feedback to the submitter. |
| `created_at` | DATETIME, default CURRENT_TIMESTAMP | no | Audit / ordering. |

No `updated_at` column — the only mutation this table ever undergoes is the
single submitted→decided transition, and `decided_at` already captures that.

## 2. Endpoints

| Method | Path | Request body | Response |
|---|---|---|---|
| `POST` | `/expenses` | `{ amount_minor: int, currency: str, description: str, category: str, submitted_by: str }` | `201` — full expense record (`id`, `status: "submitted"`, `base_amount_minor`, `fx_rate_used`, etc.) |
| `GET` | `/expenses/{id}` | — | `200` — full expense record, or `404` |
| `GET` | `/expenses` | query params: optional `status` and `category` filters | `200` — list of expense records |
| `POST` | `/expenses/{id}/approve` | `{ decided_by: str }` | `200` — updated record with `status: "approved"`, or `409` if not currently `submitted` |
| `POST` | `/expenses/{id}/reject` | `{ decided_by: str, reason: str }` | `200` — updated record with `status: "rejected"`, or `409` if not currently `submitted` |

## 3. File layout

- **`app/db.py`** — SQLAlchemy engine + session factory for `expenseflow.db`, declarative `Base`.
- **`app/models.py`** — the `Expense` ORM model matching the schema above.
- **`app/schemas.py`** — pydantic v2 models: `ExpenseCreate`, `ExpenseOut`, `ExpenseApprove`, `ExpenseReject`.
- **`app/routes.py`** — all five endpoints. Also owns the httpx call to the FX provider (a small helper function within the file) and the conversion/rounding logic, run before insert.
- **`app/main.py`** — FastAPI app instance, includes the router, creates tables on startup.

## 4. Edge-case decisions

**1. The FX provider call fails or times out mid-submission.**
Call the FX provider *before* touching the database, with an explicit httpx
timeout. If the call fails, return `502`/`503` and write nothing. The insert
is the last step of the handler, not the first, so no half-written
`submitted` row with a missing `base_amount_minor` can ever exist.

**2. Rounding when converting original minor units into base minor units.**
`original_amount_minor * fx_rate` will not land on a whole minor unit in the
general case. Apply one explicit, documented rounding rule at write time
(round-half-up to the nearest paisa). `fx_rate_used` is stored precisely so a
disputed amount can be recomputed and verified later instead of trusted
blindly.

**3. Double-decision races on approve/reject.**
The approve/reject handlers only transition rows currently in
`status = 'submitted'`; the UPDATE is conditioned on that status, not just
matched by `id`. Anything already decided returns `409 Conflict` instead of
silently overwriting the prior decision. This also makes decisions terminal —
no path back to `submitted` in this API surface.
