from __future__ import annotations

import re
from typing import Any, Callable

from app.database import (
    get_document_pages,
    get_pages_range,
    search_document_pages,
)
from app.financial_tools import (
    analyze_cash_flow,
    calculate_leverage_ratios,
    calculate_liquidity_ratios,
    calculate_profit_margins,
    calculate_return_ratios,
    calculate_yoy_growth,
)

MAX_READ_PAGES = 5

# Row labels that must NOT be mistaken for Debt, EBITDA, or Interest Expense.
_NON_DEBT_LABELS = (
    "total liabilities",
    "total current liabilities",
    "total non-current liabilities",
    "other current liabilities",
    "other non-current liabilities",
    "total assets",
    "total current assets",
    "total non-current assets",
    "stockholders' equity",
    "stockholders’ equity",
    "shareholders' equity",
    "shareholders’ equity",
)

_DEBT_ROW_KEYWORDS = (
    "commercial paper",
    "term debt",
    "short-term debt",
    "long-term debt",
    "short-term borrowings",
    "long-term borrowings",
    "notes payable",
    "current portion of long-term debt",
    "senior notes",
    "revolving credit",
)


def get_report_overview(document_id: str) -> dict[str, Any]:
    """Return total page count and the opening snippet of every page."""
    pages = get_document_pages(document_id)
    summaries = []
    for page in pages:
        first_lines = " ".join(page.text_content.splitlines()[:3]).strip()
        preview = first_lines[:180] + ("..." if len(first_lines) > 180 else "")
        summaries.append({"page": page.page_number, "preview": preview})
    return {"total_pages": len(pages), "pages": summaries}


def search_report(document_id: str, query: str, limit: int = 5) -> dict[str, Any]:
    """Search the uploaded report for pages matching `query`."""
    safe_limit = max(1, min(limit, 10))
    matches = search_document_pages(document_id, query, limit=safe_limit)
    return {
        "query": query,
        "matches": [
            {
                "page": page.page_number,
                "excerpt": page.text_content[:500]
                + ("..." if len(page.text_content) > 500 else ""),
            }
            for page in matches
        ],
    }


def read_pages(document_id: str, start_page: int, end_page: int) -> dict[str, Any]:
    """Read the full extracted text of pages from `start_page` to `end_page`."""
    if start_page < 1 or end_page < start_page:
        raise ValueError("Invalid page range: ensure 1 <= start_page <= end_page.")

    capped_end = min(end_page, start_page + MAX_READ_PAGES - 1)
    pages = get_pages_range(document_id, start_page, capped_end)
    return {
        "start_page": start_page,
        "end_page": capped_end,
        "pages": [
            {"page": page.page_number, "text": page.text_content}
            for page in pages
        ],
    }


def _number_variants(value: float) -> set[str]:
    num = int(value) if float(value).is_integer() else value
    return {str(num), f"{num:,}" if isinstance(num, int) else str(num)}


def _extract_row_labels_for_number(document_id: str, value: float) -> list[str]:
    """Find Markdown table row labels that contain `value` so we can catch wrong line items."""
    raw_variants = _number_variants(value)
    labels: list[str] = []

    for page in get_document_pages(document_id):
        for line in page.text_content.splitlines():
            if "|" not in line:
                continue
            cells = [c.strip() for c in line.strip("|").split("|")]
            if len(cells) < 2 or not cells[0]:
                continue
            # Check numeric cells after the row label.
            row_values_text = " ".join(cells[1:])
            tokens = set(re.findall(r"[\d,]+(?:\.\d+)?", row_values_text))
            if tokens & raw_variants:
                labels.append(cells[0])
    return labels


def _find_candidate_debt_rows(document_id: str) -> list[str]:
    """Locate explicit debt rows in Markdown tables so error hints can point to real debt figures."""
    found: list[str] = []
    for page in get_document_pages(document_id):
        for line in page.text_content.splitlines():
            if "|" not in line:
                continue
            cells = [c.strip() for c in line.strip("|").split("|")]
            if len(cells) < 2 or not cells[0]:
                continue
            label_lower = cells[0].lower()
            if any(bad in label_lower for bad in _NON_DEBT_LABELS):
                continue
            if any(kw in label_lower for kw in _DEBT_ROW_KEYWORDS):
                nums = re.findall(r"[\d,]+(?:\.\d+)?", " ".join(cells[1:]))
                if nums:
                    found.append(f"{cells[0]} (Page {page.page_number}): {nums[0]}")
    return found


def _find_column_indices_on_page(
    page_text: str, value: float
) -> set[int]:
    """Return 1-based Markdown column indices where `value` appears on a page."""
    raw_variants = _number_variants(value)
    indices: set[int] = set()
    for line in page_text.splitlines():
        if "|" not in line:
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 2:
            continue
        for idx, cell in enumerate(cells[1:], start=1):
            tokens = set(re.findall(r"[\d,]+(?:\.\d+)?", cell))
            if tokens & raw_variants:
                indices.add(idx)
    return indices


def _number_exists_in_document(document_id: str, value: float) -> bool:
    """Return True if `value` appears in any page of the uploaded report."""
    variants = _number_variants(value)
    for page in get_document_pages(document_id):
        tokens = set(re.findall(r"[\d,]+(?:\.\d+)?", page.text_content))
        if tokens & variants:
            return True
    return False


def _validate_margins_arguments(
    document_id: str, arguments: dict[str, Any]
) -> str | None:
    """Verify revenue exists in the report and figures come from the same period column."""
    revenue = arguments.get("revenue")
    if isinstance(revenue, (int, float)) and not _number_exists_in_document(
        document_id, float(revenue)
    ):
        return (
            f"Revenue {float(revenue):g} was not found in the report. "
            "Use `read_pages` or `search_report` to locate the exact Total Revenue figure from the Income Statement."
        )

    current_keys = ("revenue", "gross_profit", "operating_income", "net_income")
    current_vals = [
        (k, float(arguments[k]))
        for k in current_keys
        if isinstance(arguments.get(k), (int, float))
    ]
    if len(current_vals) < 2:
        return None

    for page in get_document_pages(document_id):
        cols_by_key = {
            k: _find_column_indices_on_page(page.text_content, val)
            for k, val in current_vals
        }
        # Only enforce if all provided figures appear on this statement page.
        if all(cols_by_key[k] for k in cols_by_key):
            common = set.intersection(*cols_by_key.values())
            if not common:
                return (
                    f"Column mismatch on Page {page.page_number}: the provided revenue and profit figures "
                    "come from different period columns (for example, Three Months Ended vs Nine Months Ended). "
                    "Pass all figures from the exact same column."
                )
    return None


def _validate_leverage_arguments(
    document_id: str, arguments: dict[str, Any]
) -> str | None:
    """Reject obvious line-item mistakes and surface real debt row hints."""
    debt_values: list[float] = []
    for key in (
        "commercial_paper",
        "short_term_debt",
        "long_term_debt",
        "other_debt",
        "total_debt",
    ):
        if isinstance(arguments.get(key), (int, float)):
            debt_values.append(float(arguments[key]))
    if isinstance(arguments.get("debt_items"), list):
        debt_values.extend(
            float(v) for v in arguments["debt_items"] if isinstance(v, (int, float))
        )

    candidate_rows = _find_candidate_debt_rows(document_id)
    hint_suffix = (
        f" Debt rows found in report (latest period column first): {'; '.join(candidate_rows)}."
        if candidate_rows
        else ""
    )

    for val in debt_values:
        labels = _extract_row_labels_for_number(document_id, val)
        for label in labels:
            lower = label.lower()
            if any(bad in lower for bad in _NON_DEBT_LABELS):
                return (
                    f"{val:g} belongs to row '{label}', which is NOT debt."
                    f"{hint_suffix}"
                )

    ebitda = arguments.get("ebitda")
    if isinstance(ebitda, (int, float)):
        labels = _extract_row_labels_for_number(document_id, float(ebitda))
        if labels and not any("ebitda" in lbl.lower() for lbl in labels):
            return (
                f"{ebitda:g} belongs to row '{labels[0]}', NOT EBITDA. "
                "Omit ebitda if EBITDA is not explicitly reported."
            )

    interest = arguments.get("interest_expense")
    if isinstance(interest, (int, float)):
        labels = _extract_row_labels_for_number(document_id, float(interest))
        if labels and not any("interest" in lbl.lower() for lbl in labels):
            return (
                f"{interest:g} belongs to row '{labels[0]}', NOT interest expense. "
                "Omit interest_expense if it is not explicitly reported."
            )

    return None


# Tool descriptions in standard JSON Schema format (compatible with Ollama / OpenAI tool calling).
TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_report_overview",
            "description": "List total pages and a short preview of each page to locate sections of the report.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_report",
            "description": "Search the report for keywords (e.g. 'revenue', 'balance sheet', 'debt') and return matching pages.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search words to look for."},
                    "limit": {"type": "integer", "description": "Max pages to return (1-10)."},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_pages",
            "description": f"Read full text of specific report pages (up to {MAX_READ_PAGES} pages per call).",
            "parameters": {
                "type": "object",
                "properties": {
                    "start_page": {"type": "integer", "description": "First page number (starts at 1)."},
                    "end_page": {"type": "integer", "description": "Last page number."},
                },
                "required": ["start_page", "end_page"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calculate_yoy_growth",
            "description": "Compute absolute change and percentage growth between current and previous values.",
            "parameters": {
                "type": "object",
                "properties": {
                    "current_value": {"type": "number"},
                    "previous_value": {"type": "number"},
                },
                "required": ["current_value", "previous_value"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calculate_profit_margins",
            "description": (
                "Compute revenue YoY growth (%) and gross, operating, and net margins (%) for one consistent period "
                "(include `period_label` and pass all figures from the SAME period column)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "period_label": {"type": "string", "description": "Period name, e.g. 'Nine Months Ended June 27, 2026'."},
                    "revenue": {"type": "number"},
                    "gross_profit": {"type": "number"},
                    "operating_income": {"type": "number"},
                    "net_income": {"type": "number"},
                    "previous_revenue": {"type": "number"},
                    "previous_gross_profit": {"type": "number"},
                    "previous_operating_income": {"type": "number"},
                    "previous_net_income": {"type": "number"},
                },
                "required": ["revenue"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calculate_liquidity_ratios",
            "description": "Compute Current Ratio and Quick Ratio from current assets, current liabilities, and inventory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "current_assets": {"type": "number"},
                    "current_liabilities": {"type": "number"},
                    "inventory": {"type": "number"},
                },
                "required": ["current_assets", "current_liabilities"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calculate_leverage_ratios",
            "description": (
                "Compute Debt-to-Equity from commercial_paper, short_term_debt, and long_term_debt "
                "(NEVER pass Total Liabilities as debt). Only pass ebitda or interest_expense if explicitly labeled in the report."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "total_equity": {"type": "number"},
                    "commercial_paper": {"type": "number", "description": "Commercial paper balance, if listed."},
                    "short_term_debt": {"type": "number", "description": "Current term debt / short-term borrowings."},
                    "long_term_debt": {"type": "number", "description": "Non-current / long-term term debt."},
                    "total_liabilities": {"type": "number"},
                    "ebitda": {"type": "number"},
                    "interest_expense": {"type": "number"},
                },
                "required": ["total_equity"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calculate_return_ratios",
            "description": "Compute Return on Equity (ROE %) and Return on Assets (ROA %).",
            "parameters": {
                "type": "object",
                "properties": {
                    "net_income": {"type": "number"},
                    "total_equity": {"type": "number"},
                    "total_assets": {"type": "number"},
                },
                "required": ["net_income"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "analyze_cash_flow",
            "description": "Compute Operating Cash Flow YoY %, Free Cash Flow, and clear generated/used directions for investing and financing cash flows.",
            "parameters": {
                "type": "object",
                "properties": {
                    "operating_cash_flow": {"type": "number"},
                    "previous_operating_cash_flow": {"type": "number"},
                    "investing_cash_flow": {"type": "number"},
                    "previous_investing_cash_flow": {"type": "number"},
                    "financing_cash_flow": {"type": "number"},
                    "previous_financing_cash_flow": {"type": "number"},
                    "capex": {"type": "number"},
                },
                "required": ["operating_cash_flow"],
            },
        },
    },
]

_CALCULATION_HANDLERS: dict[str, Callable[..., dict[str, Any]]] = {
    "calculate_yoy_growth": calculate_yoy_growth,
    "calculate_profit_margins": calculate_profit_margins,
    "calculate_liquidity_ratios": calculate_liquidity_ratios,
    "calculate_leverage_ratios": calculate_leverage_ratios,
    "calculate_return_ratios": calculate_return_ratios,
    "analyze_cash_flow": analyze_cash_flow,
}


def execute_tool(
    tool_name: str,
    arguments: dict[str, Any],
    *,
    document_id: str,
) -> dict[str, Any]:
    """Run the requested report or financial tool safely and return a result dict."""
    try:
        if tool_name == "get_report_overview":
            return get_report_overview(document_id)
        if tool_name == "search_report":
            return search_report(document_id, **arguments)
        if tool_name == "read_pages":
            return read_pages(document_id, **arguments)
        if tool_name in _CALCULATION_HANDLERS:
            if tool_name == "calculate_profit_margins":
                margin_error = _validate_margins_arguments(document_id, arguments)
                if margin_error:
                    return {"error": margin_error}
            if tool_name == "calculate_leverage_ratios":
                guard_error = _validate_leverage_arguments(document_id, arguments)
                if guard_error:
                    return {"error": guard_error}
            return _CALCULATION_HANDLERS[tool_name](**arguments)
        return {"error": f"Unknown tool: {tool_name}"}
    except (TypeError, ValueError) as exc:
        return {"error": str(exc)}
