# ExpenseFlow

A small expense submission and approval API — a proof of concept, not a
production system. It covers one user journey: submit an expense, normalise
it to a base currency, and have someone approve or reject it. A Streamlit UI
in `ui/app.py` sits on top of the API for manual testing.

> **Note on currency conversion:** the FX conversion described in
> `docs/ARCHITECTURE.md` is not implemented yet. `POST /expenses` currently
> stores `base_amount_minor` as a straight copy of the submitted amount and
> `fx_rate_used` as the literal string `"1"` (see the `TODO` in
> `app/routes.py`). Treat every amount as already being in INR until that's
> wired up.

## Stack

- Python 3.12, [FastAPI](https://fastapi.tiangolo.com/) + [Uvicorn](https://www.uvicorn.org/)
- [SQLAlchemy](https://www.sqlalchemy.org/) ORM on SQLite (`expenseflow.db`)
- [httpx](https://www.python-httpx.org/) for outbound HTTP calls
- [pydantic](https://docs.pydantic.dev/) v2 for request/response models
- [anthropic](https://github.com/anthropics/anthropic-sdk-python) for the
  spending-insights endpoint
- [pytest](https://docs.pytest.org/) for tests
- [Streamlit](https://streamlit.io/) for the optional UI in `ui/app.py`

Money is always stored as integer minor units (paise/cents), never as a
float. Base currency is INR.

## Project layout

```
app/
  main.py      FastAPI app instance, creates tables on startup
  db.py        SQLAlchemy engine, session factory, declarative Base
  models.py    Expense ORM model
  schemas.py   pydantic request/response models
  routes.py    all API endpoints
  insights.py  Anthropic-backed spending insights helper
ui/
  app.py       Streamlit front end for the API
docs/
  ARCHITECTURE.md   schema, endpoint table, and edge-case notes
```

## Setup on Windows

These steps assume Python 3.12 is installed and on `PATH` (`python --version`
to check), using PowerShell or Command Prompt.

1. Clone the repo and open a terminal in the project folder:
   ```powershell
   cd path\to\expenseflow
   ```
2. Create a virtual environment:
   ```powershell
   python -m venv .venv
   ```
3. Activate it:
   ```powershell
   .venv\Scripts\activate
   ```
   (PowerShell may require `Set-ExecutionPolicy -Scope Process RemoteSigned`
   first if script execution is disabled.)
4. Install dependencies:
   ```powershell
   pip install fastapi uvicorn[standard] sqlalchemy httpx "pydantic>=2" python-dotenv pytest anthropic
   ```
   If you also want to run the Streamlit UI:
   ```powershell
   pip install streamlit
   ```

On macOS/Linux, the equivalent is `python3 -m venv .venv` and
`source .venv/bin/activate`.

## Configuring `.env`

The app loads environment variables via `python-dotenv`. Create a `.env` file
in the project root:

```
ANTHROPIC_API_KEY=your-key-here
```

- `ANTHROPIC_API_KEY` — used by `app/insights.py` to call the Anthropic API
  for the `GET /reports/insights` endpoint. If it's missing or the API call
  fails for any reason, that endpoint logs the error and returns a fallback
  message instead of raising.
- No other environment variables are read by the API. The Streamlit UI
  optionally reads `API_BASE` (see below) but that's set in your shell, not
  in `.env`.

Never commit `.env` or hardcode the key in source — it's already excluded
from things you should touch per the project conventions.

## Running the server

```powershell
python -m uvicorn app.main:app --reload
```

This starts the API on `http://127.0.0.1:8000` and creates `expenseflow.db`
(and its tables) automatically on startup if it doesn't already exist.

### Running the Streamlit UI

The UI defaults to calling the API at `http://127.0.0.1:8001`, so either
start the API on that port:

```powershell
python -m uvicorn app.main:app --reload --port 8001
```

or point the UI at wherever the API is actually running:

```powershell
set API_BASE=http://127.0.0.1:8000
```

Then, in a separate terminal (with the venv activated):

```powershell
streamlit run ui/app.py
```

## Running tests

```powershell
python -m pytest -q
```

(There are no test modules in the repo yet — this is the command to use once
they're added.)

## Endpoint reference

All request/response bodies are JSON. Amounts are always integer minor units
(e.g. `150000` = ₹1,500.00), never floats.

### `POST /expenses`

Submit a new expense. Status is set to `submitted`.

Request body:

| Field | Type | Notes |
|---|---|---|
| `description` | string | required |
| `amount_minor` | int | required, must be `> 0` |
| `currency` | string | required, 3-letter ISO 4217 code (case-insensitive, normalised to uppercase) |
| `category` | string | required |
| `submitted_by` | string | required |

Response: `201` with the full expense record (see `ExpenseOut` below).

### `GET /expenses`

List expenses, optionally filtered.

Query params (both optional):

| Param | Notes |
|---|---|
| `status` | exact match, e.g. `submitted`, `approved`, `rejected` |
| `category` | exact match |

Response: `200` with a list of expense records.

### `GET /expenses/{expense_id}`

Fetch a single expense by id.

Response: `200` with the expense record, or `404` if it doesn't exist.

### `POST /expenses/{expense_id}/approve`

Approve a submitted expense.

Request body:

| Field | Type | Notes |
|---|---|---|
| `decided_by` | string | required |

Response: `200` with the updated record (`status: "approved"`, `decided_by`
and `decided_at` set). `404` if the expense doesn't exist. `409` if it isn't
currently in `submitted` status.

### `POST /expenses/{expense_id}/reject`

Reject a submitted expense.

Request body:

| Field | Type | Notes |
|---|---|---|
| `decided_by` | string | required |
| `reason` | string | required |

Response: `200` with the updated record (`status: "rejected"`, `decided_by`,
`decided_at`, and `rejection_reason` set). `404` if the expense doesn't
exist. `409` if it isn't currently in `submitted` status.

### `GET /reports/insights`

Ask Claude for three short bullet-point insights across every expense in the
database (no filtering).

Response: `200` with `{"insight": "<generated text>"}`. If the Anthropic call
fails for any reason (missing/invalid key, network error, etc.), `insight`
falls back to `"Insights are unavailable right now. Please try again
later."` — this endpoint never raises on its own.

### Expense record shape (`ExpenseOut`)

Returned by every endpoint above that returns an expense:

```json
{
  "id": 1,
  "description": "Client dinner",
  "category": "meals",
  "submitted_by": "jane",
  "original_amount_minor": 250000,
  "original_currency": "USD",
  "fx_rate_used": "1",
  "base_amount_minor": 250000,
  "status": "submitted",
  "decided_by": null,
  "decided_at": null,
  "rejection_reason": null,
  "created_at": "2026-08-14T12:00:00"
}
```

`status` is one of `submitted`, `approved`, `rejected` (enforced by a
database `CHECK` constraint). `decided_by`, `decided_at`, and
`rejection_reason` are `null` until a decision is made.
