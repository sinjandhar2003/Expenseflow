"""Generate short spending insights from expense records via the Anthropic API."""

import logging
import os

import anthropic
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

_FALLBACK_INSIGHT = "Insights are unavailable right now. Please try again later."


def _summarize_expenses(expenses: list[dict]) -> str:
    """Build a compact one-line-per-expense summary for the prompt."""
    lines = [
        f"{expense.get('base_amount_minor')} paise, "
        f"category={expense.get('category')}, status={expense.get('status')}"
        for expense in expenses
    ]
    return "\n".join(lines)


def generate_insight(expenses: list[dict]) -> str:
    """Ask Claude for three short bullet insights about the given expenses.

    Returns a safe fallback string if the API call fails for any reason.
    """
    summary = _summarize_expenses(expenses)
    prompt = (
        "Here is a list of expenses, one per line, as "
        "\"<amount in paise>, category=<category>, status=<status>\":\n"
        f"{summary}\n\n"
        "Give exactly three short bullet insights about this spending."
    )

    try:
        api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
        client = anthropic.Anthropic(api_key=api_key)
        response = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=300,
            messages=[{"role": "user", "content": prompt}],
        )
        for block in response.content:
            if block.type == "text":
                return block.text
        return _FALLBACK_INSIGHT
    except Exception as exc:
        logger.error("Failed to generate spending insight: %s", exc)
        return _FALLBACK_INSIGHT
