"""Streamlit UI for the ExpenseFlow API: submit expenses, list them, and generate spending insights."""

import html
import os
from datetime import datetime

import httpx
import streamlit as st

API_BASE = os.environ.get("API_BASE", "http://127.0.0.1:8001").rstrip("/")
TIMEOUT = 10.0
INSIGHTS_TIMEOUT = 30.0

STATUS_META = {
    "submitted": {"label": "Pending", "css": "pending", "icon": "⏳"},
    "approved": {"label": "Approved", "css": "approved", "icon": "✓"},
    "rejected": {"label": "Rejected", "css": "rejected", "icon": "✕"},
}

CSS = """
<style>
:root {
    --ef-surface: #fcfcfb;
    --ef-ink: #0b0b0b;
    --ef-ink-secondary: #52514e;
    --ef-border: #e1e0d9;
    --ef-accent: #2a78d6;
    --ef-good: #0ca30c;
    --ef-warning: #fab219;
    --ef-critical: #d03b3b;
    --ef-hover: rgba(42, 120, 214, 0.05);
}
@media (prefers-color-scheme: dark) {
    :root {
        --ef-surface: #1a1a19;
        --ef-ink: #ffffff;
        --ef-ink-secondary: #c3c2b7;
        --ef-border: #2c2c2a;
        --ef-accent: #3987e5;
        --ef-hover: rgba(57, 135, 229, 0.08);
    }
}

.kpi-row { display: flex; gap: 12px; flex-wrap: wrap; margin: 4px 0 22px; }
.kpi-tile {
    flex: 1 1 150px;
    background: var(--ef-surface);
    border: 1px solid var(--ef-border);
    border-left: 4px solid var(--ef-tile-accent, var(--ef-accent));
    border-radius: 10px;
    padding: 14px 16px;
}
.kpi-tile .kpi-label {
    font-size: 0.75rem; font-weight: 600; letter-spacing: .03em;
    color: var(--ef-ink-secondary); text-transform: uppercase;
    margin-bottom: 6px;
}
.kpi-tile .kpi-value { font-size: 1.6rem; font-weight: 700; color: var(--ef-ink); }
.kpi-tile--info { --ef-tile-accent: var(--ef-accent); }
.kpi-tile--pending { --ef-tile-accent: var(--ef-warning); }
.kpi-tile--approved { --ef-tile-accent: var(--ef-good); }
.kpi-tile--rejected { --ef-tile-accent: var(--ef-critical); }

.status-badge {
    display: inline-flex; align-items: center; gap: 5px;
    padding: 3px 10px; border-radius: 999px;
    font-size: 0.82rem; font-weight: 600; color: var(--ef-ink);
    white-space: nowrap;
}
.status-badge--pending { background: rgba(250, 178, 25, 0.16); border: 1px solid rgba(250, 178, 25, 0.45); }
.status-badge--approved { background: rgba(12, 163, 12, 0.14); border: 1px solid rgba(12, 163, 12, 0.40); }
.status-badge--rejected { background: rgba(208, 59, 59, 0.14); border: 1px solid rgba(208, 59, 59, 0.40); }

.ef-table { width: 100%; border-collapse: collapse; font-size: 0.92rem; }
.ef-table th {
    text-align: left; font-weight: 600; color: var(--ef-ink-secondary);
    font-size: 0.75rem; text-transform: uppercase; letter-spacing: .03em;
    padding: 8px 10px; border-bottom: 1px solid var(--ef-border);
}
.ef-table td { padding: 9px 10px; border-bottom: 1px solid var(--ef-border); color: var(--ef-ink); }
.ef-table td.num { text-align: right; font-variant-numeric: tabular-nums; }
.ef-table tr:hover td { background: var(--ef-hover); }

.approval-row { padding: 10px 0; border-bottom: 1px solid var(--ef-border); }
.approval-row:last-child { border-bottom: none; }
.approval-row .approval-title { font-weight: 600; color: var(--ef-ink); }
.approval-row .approval-sub { font-size: 0.82rem; color: var(--ef-ink-secondary); }

div[class*="st-key-approve-btn-"] button {
    background-color: var(--ef-good);
    border-color: var(--ef-good);
}
div[class*="st-key-approve-btn-"] button:hover {
    background-color: #0b8f0b;
    border-color: #0b8f0b;
}
div[class*="st-key-approve-btn-"] button:active {
    background-color: #0a7a0a;
    border-color: #0a7a0a;
}
div[class*="st-key-approve-btn-"] button * { color: #ffffff; }

div[class*="st-key-reject-btn-"] button {
    background-color: var(--ef-critical);
    border-color: var(--ef-critical);
}
div[class*="st-key-reject-btn-"] button:hover {
    background-color: #b83030;
    border-color: #b83030;
}
div[class*="st-key-reject-btn-"] button:active {
    background-color: #a12c2c;
    border-color: #a12c2c;
}
div[class*="st-key-reject-btn-"] button * { color: #ffffff; }
</style>
"""


def _friendly_error(exc: httpx.HTTPError) -> str:
    if isinstance(exc, httpx.ConnectError):
        return f"Could not connect to the API at {API_BASE}. Is it running?"
    if isinstance(exc, httpx.TimeoutException):
        return f"The API at {API_BASE} took too long to respond."
    return f"API request failed: {exc}"


def _format_minor(amount_minor: int, currency: str) -> str:
    """Render integer minor units (paise/cents) as a two-decimal currency string."""
    return f"{currency} {amount_minor / 100:,.2f}"


def _format_timestamp(value: str) -> str:
    try:
        return datetime.fromisoformat(value).strftime("%b %d, %Y · %H:%M")
    except ValueError:
        return value


def _status_badge(status: str) -> str:
    meta = STATUS_META.get(status, {"label": status.title(), "css": "pending", "icon": "•"})
    return (
        f'<span class="status-badge status-badge--{meta["css"]}">'
        f'{meta["icon"]} {html.escape(meta["label"])}</span>'
    )


def _decide_expense(expense_id: int, action: str, payload: dict) -> tuple[str, str]:
    """POST an approve/reject decision to the API and return a (kind, message) result tuple."""
    try:
        response = httpx.post(
            f"{API_BASE}/expenses/{expense_id}/{action}", json=payload, timeout=TIMEOUT
        )
        response.raise_for_status()
        verb = "approved" if action == "approve" else "rejected"
        return "success", f"Expense #{expense_id} {verb}."
    except httpx.HTTPStatusError as exc:
        detail = exc.response.json().get("detail", exc.response.text)
        return "error", f"API rejected the request: {detail}"
    except httpx.HTTPError as exc:
        return "error", _friendly_error(exc)


st.set_page_config(page_title="ExpenseFlow", page_icon="💰", layout="wide")
st.markdown(CSS, unsafe_allow_html=True)
st.title("ExpenseFlow")
st.caption("Submit, track, and review company expenses via the ExpenseFlow API.")

if "submitting" not in st.session_state:
    st.session_state.submitting = False
if "submit_result" not in st.session_state:
    st.session_state.submit_result = None

try:
    _overview_response = httpx.get(f"{API_BASE}/expenses", timeout=TIMEOUT)
    _overview_response.raise_for_status()
    expenses = _overview_response.json()
    fetch_error = None
except httpx.HTTPError as exc:
    expenses = []
    fetch_error = _friendly_error(exc)

if fetch_error:
    st.error(fetch_error)
else:
    total_count = len(expenses)
    total_minor = sum(expense["base_amount_minor"] for expense in expenses)
    pending_count = sum(1 for expense in expenses if expense["status"] == "submitted")
    approved_count = sum(1 for expense in expenses if expense["status"] == "approved")
    rejected_count = sum(1 for expense in expenses if expense["status"] == "rejected")

    tiles = [
        ("info", "Total expenses", str(total_count)),
        ("info", "Total amount", _format_minor(total_minor, "INR")),
        ("pending", "Pending", str(pending_count)),
        ("approved", "Approved", str(approved_count)),
        ("rejected", "Rejected", str(rejected_count)),
    ]
    tiles_html = "".join(
        f'<div class="kpi-tile kpi-tile--{variant}">'
        f'<div class="kpi-label">{html.escape(label)}</div>'
        f'<div class="kpi-value">{html.escape(value)}</div>'
        f"</div>"
        for variant, label, value in tiles
    )
    st.markdown(f'<div class="kpi-row">{tiles_html}</div>', unsafe_allow_html=True)

with st.container(border=True):
    st.subheader("🧾 Submit a new expense")
    with st.form("new_expense_form"):
        description = st.text_input("Description", disabled=st.session_state.submitting)
        amount = st.number_input(
            "Amount", min_value=0.01, step=0.01, format="%.2f", disabled=st.session_state.submitting
        )
        currency = st.text_input(
            "Currency", value="INR", max_chars=3, disabled=st.session_state.submitting
        )
        category = st.text_input("Category", disabled=st.session_state.submitting)
        submitted_by = st.text_input("Submitted by", disabled=st.session_state.submitting)
        submit = st.form_submit_button(
            "Submitting..." if st.session_state.submitting else "Submit expense",
            disabled=st.session_state.submitting,
        )

if submit:
    st.session_state.submitting = True
    st.session_state.pending_expense = {
        "description": description,
        "amount_minor": round(amount * 100),
        "currency": currency.upper(),
        "category": category,
        "submitted_by": submitted_by,
    }
    st.rerun()

if st.session_state.submitting:
    try:
        response = httpx.post(
            f"{API_BASE}/expenses", json=st.session_state.pending_expense, timeout=TIMEOUT
        )
        response.raise_for_status()
        st.session_state.submit_result = ("success", f"Expense #{response.json()['id']} submitted.")
    except httpx.HTTPStatusError as exc:
        detail = exc.response.json().get("detail", exc.response.text)
        st.session_state.submit_result = ("error", f"API rejected the request: {detail}")
    except httpx.HTTPError as exc:
        st.session_state.submit_result = ("error", _friendly_error(exc))
    finally:
        st.session_state.submitting = False
    st.rerun()

if st.session_state.submit_result:
    kind, message = st.session_state.submit_result
    getattr(st, kind)(message)
    st.session_state.submit_result = None

if "decision_result" not in st.session_state:
    st.session_state.decision_result = None

if st.session_state.decision_result:
    kind, message = st.session_state.decision_result
    getattr(st, kind)(message)
    st.session_state.decision_result = None

with st.container(border=True):
    st.subheader("✅ Pending approvals")
    if fetch_error:
        st.error(fetch_error)
    else:
        pending_expenses = [expense for expense in expenses if expense["status"] == "submitted"]
        if not pending_expenses:
            st.info("Nothing waiting on a decision.")
        else:
            reviewer = st.text_input("Reviewer name", value="Finance Admin", key="reviewer_name")
            for expense in pending_expenses:
                st.markdown(
                    '<div class="approval-row">'
                    f'<div class="approval-title">#{expense["id"]} · {html.escape(expense["description"])}'
                    f' — {_format_minor(expense["original_amount_minor"], expense["original_currency"])}</div>'
                    f'<div class="approval-sub">{html.escape(expense["category"])} · submitted by'
                    f' {html.escape(expense["submitted_by"])}</div>'
                    "</div>",
                    unsafe_allow_html=True,
                )
                reason_col, approve_col, reject_col = st.columns([3, 1, 1])
                reason_key = f"reason-{expense['id']}"
                reason_col.text_input(
                    "Rejection reason (optional)",
                    key=reason_key,
                    label_visibility="collapsed",
                    placeholder="Reason if rejecting...",
                )
                with approve_col:
                    with st.container(key=f"approve-btn-{expense['id']}"):
                        if st.button(
                            "✓ Approve", key=f"approve-{expense['id']}", use_container_width=True
                        ):
                            st.session_state.decision_result = _decide_expense(
                                expense["id"], "approve", {"decided_by": reviewer}
                            )
                            st.rerun()
                with reject_col:
                    with st.container(key=f"reject-btn-{expense['id']}"):
                        if st.button(
                            "✕ Reject", key=f"reject-{expense['id']}", use_container_width=True
                        ):
                            reason = st.session_state.get(reason_key, "").strip() or "No reason provided"
                            st.session_state.decision_result = _decide_expense(
                                expense["id"],
                                "reject",
                                {"decided_by": reviewer, "reason": reason},
                            )
                            st.rerun()

with st.container(border=True):
    st.subheader("📋 Existing expenses")
    if fetch_error:
        st.error(fetch_error)
    elif not expenses:
        st.info("No expenses submitted yet.")
    else:
        rows_html = "".join(
            "<tr>"
            f'<td>{expense["id"]}</td>'
            f'<td>{html.escape(expense["description"])}</td>'
            f'<td>{html.escape(expense["category"])}</td>'
            f'<td>{html.escape(expense["submitted_by"])}</td>'
            f'<td class="num">{_format_minor(expense["original_amount_minor"], expense["original_currency"])}</td>'
            f'<td class="num">{_format_minor(expense["base_amount_minor"], "INR")}</td>'
            f'<td>{_status_badge(expense["status"])}</td>'
            f'<td>{html.escape(_format_timestamp(expense["created_at"]))}</td>'
            "</tr>"
            for expense in expenses
        )
        table_html = (
            '<table class="ef-table"><thead><tr>'
            "<th>ID</th><th>Description</th><th>Category</th><th>Submitted by</th>"
            '<th class="num">Original amount</th><th class="num">Amount (INR)</th>'
            "<th>Status</th><th>Submitted</th>"
            "</tr></thead><tbody>" + rows_html + "</tbody></table>"
        )
        st.markdown(table_html, unsafe_allow_html=True)

with st.container(border=True):
    st.subheader("✨ Spending insights")
    if st.button("Generate insights"):
        try:
            response = httpx.get(f"{API_BASE}/reports/insights", timeout=INSIGHTS_TIMEOUT)
            response.raise_for_status()
            st.markdown(response.json()["insight"])
        except httpx.HTTPError as exc:
            st.error(_friendly_error(exc))
