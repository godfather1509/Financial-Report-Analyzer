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
    "current portion of debt",
    "debt and finance lease",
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
    """Search the uploaded report semantically for pages matching `query` (with keyword fallback)."""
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


def _clean_cell(cell: str) -> str:
    """Normalize `<br>` tags and redundant spaces inside Markdown table cells."""
    return re.sub(r"\s+", " ", re.sub(r"<br\s*/?>", " ", cell)).strip()


def _split_md_row(line: str) -> list[str]:
    """Split a Markdown table row while preserving empty leading/trailing cells."""
    stripped = line.strip()
    parts = stripped.split("|")
    if stripped.startswith("|") and parts:
        parts = parts[1:]
    if stripped.endswith("|") and parts:
        parts = parts[:-1]
    return [_clean_cell(c) for c in parts]


def _number_variants(value: float) -> set[str]:
    abs_val = abs(value)
    num = int(abs_val) if float(abs_val).is_integer() else abs_val
    return {str(num), f"{num:,}" if isinstance(num, int) else str(num)}


def _extract_row_labels_for_number(document_id: str, value: float) -> list[str]:
    """Find Markdown table row labels that contain `value` so we can catch wrong line items."""
    raw_variants = _number_variants(value)
    labels: list[str] = []

    for page in get_document_pages(document_id):
        for line in page.text_content.splitlines():
            if "|" not in line:
                continue
            cells = _split_md_row(line)
            if len(cells) < 2 or not cells[0]:
                continue
            # Check numeric cells after the row label.
            row_values_text = " ".join(cells[1:])
            tokens = set(re.findall(r"[\d,]+(?:\.\d+)?", row_values_text))
            if tokens & raw_variants:
                labels.append(cells[0])
    return labels


def _find_candidate_debt_rows(
    document_id: str, target_col: int | None = None
) -> list[str]:
    """Locate explicit debt rows in Markdown tables, picking `target_col` when known."""
    found: list[str] = []
    for page in get_document_pages(document_id):
        for line in page.text_content.splitlines():
            if "|" not in line:
                continue
            cells = _split_md_row(line)
            if len(cells) < 2 or not cells[0]:
                continue
            label_lower = cells[0].lower()
            if any(bad in label_lower for bad in _NON_DEBT_LABELS):
                continue
            if any(kw in label_lower for kw in _DEBT_ROW_KEYWORDS):
                picked_val: str | None = None
                if target_col is not None and target_col < len(cells):
                    col_nums = re.findall(r"[\d,]+(?:\.\d+)?", cells[target_col])
                    if col_nums:
                        picked_val = col_nums[0]
                if not picked_val:
                    nums = re.findall(r"[\d,]+(?:\.\d+)?", " ".join(cells[1:]))
                    if nums:
                        picked_val = nums[0]
                if picked_val:
                    found.append(f"{cells[0]} (Page {page.page_number}): {picked_val}")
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
        cells = _split_md_row(line)
        if len(cells) < 2:
            continue
        for idx, cell in enumerate(cells[1:], start=1):
            tokens = set(re.findall(r"[\d,]+(?:\.\d+)?", cell))
            if tokens & raw_variants:
                indices.add(idx)
    return indices


def _extract_column_summary(
    page_text: str, col_idx: int, max_items: int = 18
) -> list[str]:
    """Return `Label: Value` rows from one specific 1-based column on a Markdown page."""
    summary: list[str] = []
    for line in page_text.splitlines():
        if "|" not in line:
            continue
        cells = _split_md_row(line)
        if len(cells) <= col_idx:
            continue
        if all(set(c) <= {"-", ":"} for c in cells if c):
            continue
        label = cells[0] or "Period"
        val = cells[col_idx]
        if not val:
            continue
        summary.append(f"{label}: {val}")
        if len(summary) >= max_items:
            break
    return summary


def _number_exists_in_document(document_id: str, value: float) -> bool:
    """Return True if `value` appears in any page of the uploaded report."""
    variants = _number_variants(value)
    for page in get_document_pages(document_id):
        tokens = set(re.findall(r"[\d,]+(?:\.\d+)?", page.text_content))
        if tokens & variants:
            return True
    return False


_MONTH_NUMS = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3,
    "april": 4, "apr": 4, "may": 5, "june": 6, "jun": 6,
    "july": 7, "jul": 7, "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
}


def _verify_numbers_exist(
    document_id: str, items: list[tuple[str, float]], context_hint: str
) -> str | None:
    """Reject hallucinated numbers that do not appear anywhere in the uploaded report."""
    for key, val in items:
        if not _number_exists_in_document(document_id, val):
            return (
                f"{key}={val:g} was not found in the report. "
                f"{context_hint} Never guess or invent numbers."
            )
    return None


def _parse_header_date_score(text: str) -> tuple[int, int, int] | None:
    """Parse `(year, month, day)` from quarterly or date table column headers."""
    # Quarter header e.g. 'Q3-2026', 'Q1 2025', 'Q3-26'
    q_match = re.findall(r"\bq([1-4])\s*[-/]?\s*(20\d{2}|\d{2})\b", text, flags=re.IGNORECASE)
    if q_match:
        scores = []
        for q_str, y_str in q_match:
            year = int(y_str) if len(y_str) == 4 else 2000 + int(y_str)
            scores.append((year, int(q_str) * 3, 0))
        return max(scores)

    # Month + day/year e.g. '30-Sep-26', 'June 27, 2026', 'March 31, 2025'
    m_names = "|".join(_MONTH_NUMS)
    dmy = re.findall(
        rf"\b(?:(\d{{1,2}})[-/,\s]+)?({m_names})[a-z]*[-/,\s]+(?:(\d{{1,2}})[,\s]+)?(20\d{{2}}|\d{{2}})\b",
        text,
        flags=re.IGNORECASE,
    )
    if dmy:
        scores = []
        for d1, mon_str, d2, y_str in dmy:
            year = int(y_str) if len(y_str) == 4 else 2000 + int(y_str)
            month = _MONTH_NUMS.get(mon_str.lower(), 0)
            day = int(d1 or d2 or 0)
            scores.append((year, month, day))
        return max(scores)

    years = [int(y) for y in re.findall(r"\b(20\d{2})\b", text)]
    if not years:
        return None
    lowered_tokens = re.findall(r"[a-z]+", text.lower())
    month = max((_MONTH_NUMS.get(tok, 0) for tok in lowered_tokens), default=0)
    return (max(years), month, 0)


def infer_column_pair(page_text: str) -> tuple[int | None, int | None, str | None]:
    """Identify `(latest_col, yoy_prior_col, prompt_hint)` from a Markdown table header."""
    header_texts: dict[int, list[str]] = {}
    table_lines_seen = 0
    for line in page_text.splitlines():
        if "|" not in line:
            continue
        cells = _split_md_row(line)
        if len(cells) < 3:
            continue
        if all(set(c) <= {"-", ":"} for c in cells if c):
            table_lines_seen += 1
            continue
        has_money = any(
            re.search(r"[\$€£]|\d{1,3},\d{3}", c) for c in cells[1:]
        )
        if has_money or table_lines_seen >= 5:
            break
        for idx, cell in enumerate(cells[1:], start=1):
            if cell:
                header_texts.setdefault(idx, []).append(cell)
        table_lines_seen += 1

    if len(header_texts) < 2:
        return None, None, None

    col_scores: dict[int, tuple[int, int, int]] = {}
    for idx, parts in header_texts.items():
        score = _parse_header_date_score(" ".join(parts))
        if score is not None:
            col_scores[idx] = score

    if len(col_scores) < 2 or len(set(col_scores.values())) <= 1:
        return None, None, None

    best_score = max(col_scores.values())
    latest_cols = sorted(idx for idx, score in col_scores.items() if score == best_score)
    if len(latest_cols) == 1:
        best_col = latest_cols[0]
        label = " ".join(header_texts.get(best_col, []))
        yoy_col: int | None = None
        prior_year_cols = [
            idx for idx, score in col_scores.items() if score[0] == best_score[0] - 1
        ]
        if best_score[1] > 0:
            exact_month = [
                idx for idx in prior_year_cols if col_scores[idx][1] == best_score[1]
            ]
            if len(exact_month) == 1:
                yoy_col = exact_month[0]
        if yoy_col is None and len(prior_year_cols) == 1:
            yoy_col = prior_year_cols[0]

        yoy_note = ""
        if yoy_col is not None:
            yoy_label = " ".join(header_texts.get(yoy_col, []))
            yoy_note = f"; use Column {yoy_col} ({yoy_label}) for YoY prior-year comparison"
        return best_col, yoy_col, (
            f"IMPORTANT: Use Column {best_col} ({label}) for all current-period figures"
            f"{yoy_note}"
        )

    older_cols = sorted(idx for idx, score in col_scores.items() if score != best_score)
    return None, None, (
        f"Latest-year columns ({best_score[0]}): Column(s) {latest_cols}; "
        f"prior-year Column(s) {older_cols}"
    )


def infer_latest_column_info(page_text: str) -> tuple[int | None, str | None]:
    """Identify the latest period column in a Markdown table header, if clear."""
    latest_col, _, hint = infer_column_pair(page_text)
    return latest_col, hint


def _format_pair_column_rows(
    page_text: str, page_number: int, target_col: int, yoy_col: int | None
) -> str:
    """Format exact row values for `target_col` (and `yoy_col` if different)."""
    cur_rows = _extract_column_summary(page_text, target_col, max_items=28)
    parts: list[str] = []
    if cur_rows:
        parts.append(
            f"Exact column {target_col} rows on Page {page_number}: " + " | ".join(cur_rows)
        )
    if yoy_col is not None and yoy_col != target_col:
        yoy_rows = _extract_column_summary(page_text, yoy_col, max_items=24)
        if yoy_rows:
            parts.append(
                f"YoY prior-year column {yoy_col} rows on Page {page_number}: "
                + " | ".join(yoy_rows)
            )
    return " ".join(parts)


def _check_same_column(
    document_id: str, values: list[tuple[str, float]]
) -> str | None:
    """Return an error with exact latest/anchor column values if figures sit in disjoint columns."""
    if len(values) < 2:
        return None
    for page in get_document_pages(document_id):
        cols_by_key = {
            k: _find_column_indices_on_page(page.text_content, val)
            for k, val in values
        }
        present = {k: cols for k, cols in cols_by_key.items() if cols}
        anchor_key = values[0][0]
        anchor_cols = cols_by_key.get(anchor_key)
        if len(present) >= 2 and anchor_cols:
            common = set.intersection(*present.values())
            if not common:
                latest_col, yoy_col, _ = infer_column_pair(page.text_content)
                target_col = latest_col if latest_col is not None else sorted(anchor_cols)[-1]
                col_summary = ", ".join(
                    f"{k}=col {sorted(cols)}" for k, cols in present.items()
                )
                hint_rows = _format_pair_column_rows(
                    page.text_content, page.page_number, target_col, yoy_col
                )
                suffix = f" {hint_rows}" if hint_rows else ""
                return (
                    f"Column mismatch on Page {page.page_number} ({col_summary}): "
                    f"figures come from different period columns.{suffix}"
                )
    return None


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

    # Catch sub-segment revenue (e.g. 'Automotive sales') when 'Total revenues' exists on the same page.
    if isinstance(revenue, (int, float)):
        rev_variants = _number_variants(float(revenue))
        for page in get_document_pages(document_id):
            rev_rows: list[str] = []
            total_rev_row: str | None = None
            for line in page.text_content.splitlines():
                if "|" not in line:
                    continue
                cells = _split_md_row(line)
                if len(cells) < 2 or not cells[0]:
                    continue
                lbl_low = cells[0].lower()
                if re.sub(r"\s+", " ", lbl_low) in ("total revenues", "total revenue", "total net sales", "revenues", "net sales"):
                    total_rev_row = cells[0]
                if set(re.findall(r"[\d,]+(?:\.\d+)?", " ".join(cells[1:]))) & rev_variants:
                    rev_rows.append(cells[0])
            if (
                total_rev_row
                and rev_rows
                and not any(
                    lbl.lower() in ("total revenues", "total revenue", "total net sales", "revenues", "net sales")
                    for lbl in rev_rows
                )
            ):
                latest_col, yoy_col, _ = infer_column_pair(page.text_content)
                target_col = latest_col or 1
                pair_rows = _format_pair_column_rows(
                    page.text_content, page.page_number, target_col, yoy_col
                )
                return (
                    f"revenue={float(revenue):g} belongs to sub-line '{rev_rows[0]}', NOT '{total_rev_row}'. "
                    f"Use '{total_rev_row}' and matching totals. {pair_rows}"
                )

    # Reject hallucinated gross_profit if Cost of revenue was omitted and gross_profit isn't in the report.
    gross_profit = arguments.get("gross_profit")
    cost_of_rev = arguments.get("cost_of_revenue")
    if (
        isinstance(gross_profit, (int, float))
        and cost_of_rev is None
        and not _number_exists_in_document(document_id, float(gross_profit))
    ):
        return (
            f"gross_profit {float(gross_profit):g} was not found in the report. "
            "Omit gross_profit and pass cost_of_revenue from the Income Statement instead."
        )

    current_keys = (
        "revenue",
        "gross_profit",
        "cost_of_revenue",
        "operating_income",
        "net_income",
    )
    current_vals = [
        (k, float(arguments[k]))
        for k in current_keys
        if isinstance(arguments.get(k), (int, float))
    ]
    col_err = _check_same_column(document_id, current_vals)
    if col_err:
        return col_err

    prev_keys = (
        "previous_revenue",
        "previous_gross_profit",
        "previous_cost_of_revenue",
        "previous_operating_income",
        "previous_net_income",
    )
    prev_vals = [
        (k, float(arguments[k]))
        for k in prev_keys
        if isinstance(arguments.get(k), (int, float))
    ]
    prev_col_err = _check_same_column(document_id, prev_vals)
    if prev_col_err:
        return prev_col_err

    # Verify previous_revenue comes from the YoY prior-year column (not sequential quarter or same column).
    prev_rev = arguments.get("previous_revenue")
    if isinstance(revenue, (int, float)) and isinstance(prev_rev, (int, float)):
        for page in get_document_pages(document_id):
            latest_col, yoy_col, _ = infer_column_pair(page.text_content)
            if latest_col is None or yoy_col is None or yoy_col == latest_col:
                continue
            rev_cols = _find_column_indices_on_page(page.text_content, float(revenue))
            prev_cols = _find_column_indices_on_page(page.text_content, float(prev_rev))
            if latest_col in rev_cols and prev_cols and yoy_col not in prev_cols:
                pair_rows = _format_pair_column_rows(
                    page.text_content, page.page_number, latest_col, yoy_col
                )
                return (
                    f"previous_revenue={float(prev_rev):g} is from column {sorted(prev_cols)}, "
                    f"NOT YoY prior-year Column {yoy_col} on Page {page.page_number}. {pair_rows}"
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

    # Find which Balance Sheet column `total_equity` belongs to, preferring latest period.
    anchor_col: int | None = None
    total_equity = arguments.get("total_equity")
    if isinstance(total_equity, (int, float)):
        for page in get_document_pages(document_id):
            cols = _find_column_indices_on_page(page.text_content, float(total_equity))
            if cols:
                latest_col, _ = infer_latest_column_info(page.text_content)
                anchor_col = latest_col if latest_col is not None else sorted(cols)[-1]
                break

    candidate_rows = _find_candidate_debt_rows(document_id, target_col=anchor_col)
    hint_suffix = (
        f" Debt rows in the same Balance Sheet column: {'; '.join(candidate_rows)}. Pass 0 for any debt row not listed."
        if candidate_rows
        else ""
    )

    errors: list[str] = []

    # Check that equity and individually passed debt figures actually appear in the PDF.
    exist_checks: list[tuple[str, float]] = []
    if isinstance(total_equity, (int, float)) and float(total_equity) != 0:
        exist_checks.append(("total_equity", float(total_equity)))
    for key in ("commercial_paper", "short_term_debt", "long_term_debt", "other_debt"):
        v = arguments.get(key)
        if isinstance(v, (int, float)) and float(v) != 0:
            exist_checks.append((key, float(v)))
    missing_err = _verify_numbers_exist(
        document_id,
        exist_checks,
        "Read exact equity and debt figures from the Balance Sheet page.",
    )
    if missing_err:
        errors.append(missing_err)

    short_debt = arguments.get("short_term_debt")
    if isinstance(short_debt, (int, float)) and float(short_debt) > 0:
        short_labels = _extract_row_labels_for_number(document_id, float(short_debt))
        if short_labels and not any(
            kw in lbl.lower()
            for lbl in short_labels
            for kw in ("short-term", "commercial paper", "current portion", "notes payable")
        ):
            errors.append(
                f"short_term_debt={float(short_debt):g} belongs to row '{short_labels[0]}', NOT short-term debt"
            )

    for val in debt_values:
        labels = _extract_row_labels_for_number(document_id, val)
        for label in labels:
            lower = label.lower()
            if any(bad in lower for bad in _NON_DEBT_LABELS):
                errors.append(f"{val:g} belongs to row '{label}', which is NOT debt")
                break

    ebitda = arguments.get("ebitda")
    if isinstance(ebitda, (int, float)) and float(ebitda) != 0:
        labels = _extract_row_labels_for_number(document_id, float(ebitda))
        if labels and not any("ebitda" in lbl.lower() for lbl in labels):
            errors.append(
                f"{ebitda:g} belongs to row '{labels[0]}', NOT EBITDA (omit ebitda)"
            )

    interest = arguments.get("interest_expense")
    if isinstance(interest, (int, float)) and float(interest) != 0:
        labels = _extract_row_labels_for_number(document_id, float(interest))
        if labels and not any("interest" in lbl.lower() for lbl in labels):
            errors.append(
                f"{interest:g} belongs to row '{labels[0]}', NOT interest expense (omit interest_expense)"
            )

    # Ensure Balance Sheet debt/equity/liabilities all come from the same period column.
    bs_vals: list[tuple[str, float]] = []
    for key in (
        "total_equity",
        "commercial_paper",
        "short_term_debt",
        "long_term_debt",
        "other_debt",
        "total_liabilities",
    ):
        v = arguments.get(key)
        if isinstance(v, (int, float)) and v != 0:
            bs_vals.append((key, float(v)))
    bs_col_err = _check_same_column(document_id, bs_vals)
    if bs_col_err:
        errors.append(bs_col_err)

    if errors:
        return "; ".join(errors) + hint_suffix

    return None


def _validate_liquidity_arguments(
    document_id: str, arguments: dict[str, Any]
) -> str | None:
    """Ensure liquidity inputs exist in the report and share a period column."""
    vals = [
        (key, float(arguments[key]))
        for key in ("current_assets", "current_liabilities", "inventory")
        if isinstance(arguments.get(key), (int, float)) and float(arguments[key]) != 0
    ]
    missing_err = _verify_numbers_exist(
        document_id,
        [(k, v) for k, v in vals if k in ("current_assets", "current_liabilities")],
        "Read exact current assets and current liabilities from the Balance Sheet page.",
    )
    if missing_err:
        return missing_err
    return _check_same_column(document_id, vals)


def _validate_return_arguments(
    document_id: str, arguments: dict[str, Any]
) -> str | None:
    """Ensure return inputs exist in the report and Balance Sheet items share a column."""
    all_items = [
        (key, float(arguments[key]))
        for key in ("net_income", "total_equity", "total_assets")
        if isinstance(arguments.get(key), (int, float)) and float(arguments[key]) != 0
    ]
    missing_err = _verify_numbers_exist(
        document_id,
        all_items,
        "Read exact net income, total equity, and total assets from the financial statements.",
    )
    if missing_err:
        return missing_err
    bs_vals = [(k, v) for k, v in all_items if k in ("total_equity", "total_assets")]
    return _check_same_column(document_id, bs_vals)


def _validate_cash_flow_arguments(
    document_id: str, arguments: dict[str, Any]
) -> str | None:
    """Verify cash-flow inputs exist in the report and catch detail sub-items."""
    checks = (
        ("operating_cash_flow", ("operating", "operations")),
        ("investing_cash_flow", ("investing",)),
        ("financing_cash_flow", ("financing",)),
    )
    cf_vals: list[tuple[str, float]] = []
    for key in (
        "operating_cash_flow",
        "investing_cash_flow",
        "financing_cash_flow",
        "capex",
    ):
        v = arguments.get(key)
        if isinstance(v, (int, float)) and v != 0:
            cf_vals.append((key, float(v)))

    prev_ocf = arguments.get("previous_operating_cash_flow")
    verify_list = list(cf_vals)
    if isinstance(prev_ocf, (int, float)) and float(prev_ocf) != 0:
        verify_list.append(("previous_operating_cash_flow", float(prev_ocf)))

    missing_err = _verify_numbers_exist(
        document_id,
        verify_list,
        "Use `read_pages` or check the Statement of Cash Flows page for the exact totals.",
    )
    if missing_err:
        return missing_err

    col_err = _check_same_column(document_id, cf_vals)
    if col_err:
        return col_err

    # Determine the best Cash Flow statement page (prefer full statement over summary tables).
    op_cf = arguments.get("operating_cash_flow")
    cf_page_text = ""
    cf_page_num = 0
    anchor_col: int | None = None
    cf_yoy_col: int | None = None
    best_cf_score = -1
    if isinstance(op_cf, (int, float)):
        for page in get_document_pages(document_id):
            lowered_page = page.text_content.lower()
            if "cash flow" in lowered_page or "operating activities" in lowered_page:
                cols = _find_column_indices_on_page(page.text_content, float(op_cf))
                if cols:
                    score = (
                        (2 if "statement of cash flows" in lowered_page or "statements of cash flows" in lowered_page else 0)
                        + (1 if "investing" in lowered_page else 0)
                        + (1 if "financing" in lowered_page else 0)
                    )
                    if score > best_cf_score:
                        best_cf_score = score
                        cf_page_text = page.text_content
                        cf_page_num = page.page_number
                        latest_col, yoy_col, _ = infer_column_pair(page.text_content)
                        anchor_col = latest_col if latest_col is not None else sorted(cols)[-1]
                        cf_yoy_col = yoy_col

    if not cf_page_text:
        return None

    # Enforce YoY prior-year column for previous_operating_cash_flow when a multi-period YoY column exists.
    if (
        isinstance(prev_ocf, (int, float))
        and cf_yoy_col is not None
        and cf_yoy_col != anchor_col
    ):
        prev_ocf_cols = _find_column_indices_on_page(cf_page_text, float(prev_ocf))
        if prev_ocf_cols and cf_yoy_col not in prev_ocf_cols:
            cf_tags = ("net cash", "cash provided", "cash used", "cash from", "capital expenditure", "property and equipment")
            cur_summary = [
                r for r in _extract_column_summary(cf_page_text, anchor_col or 1, max_items=60)
                if any(t in r.lower() for t in cf_tags)
            ]
            yoy_summary = [
                r for r in _extract_column_summary(cf_page_text, cf_yoy_col, max_items=60)
                if any(t in r.lower() for t in cf_tags)
            ]
            return (
                f"previous_operating_cash_flow={float(prev_ocf):g} is from column {sorted(prev_ocf_cols)}, "
                f"NOT YoY prior-year Column {cf_yoy_col} on Page {cf_page_num}. "
                f"Column {anchor_col} (current) Cash Flow rows: {' | '.join(cur_summary)}. "
                f"Column {cf_yoy_col} (YoY prior-year) Cash Flow rows: {' | '.join(yoy_summary)}."
            )

    for key, keywords in checks:
        val = arguments.get(key)
        if not isinstance(val, (int, float)) or val == 0:
            continue
        matched_rows: list[str] = []
        for line in cf_page_text.splitlines():
            if "|" not in line:
                continue
            cells = _split_md_row(line)
            if len(cells) < 2 or not cells[0]:
                continue
            row_tokens = set(re.findall(r"[\d,]+(?:\.\d+)?", " ".join(cells[1:])))
            if row_tokens & _number_variants(float(val)):
                matched_rows.append(cells[0])
        if matched_rows and not any(
            kw in row.lower() for row in matched_rows for kw in keywords
        ):
            summary_rows = [
                row
                for row in _extract_column_summary(cf_page_text, anchor_col or 1, max_items=60)
                if any(
                    tag in row.lower()
                    for tag in (
                        "net cash",
                        "cash provided",
                        "cash used",
                        "cash from",
                        "property and equipment",
                        "capital expenditure",
                    )
                )
            ]
            hint = f" Cash Flow summary rows: {' | '.join(summary_rows)}." if summary_rows else ""
            return (
                f"{key}={float(val):g} belongs to detail row '{matched_rows[0]}', NOT total {key}."
                f"{hint}"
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
                "Compute revenue YoY growth (%) and gross, operating, and net margins (%) for one consistent period. "
                "If Gross Profit is not explicitly listed, pass `cost_of_revenue` instead and Python computes Gross Profit."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "period_label": {"type": "string", "description": "Exact period heading from the table header."},
                    "revenue": {"type": "number"},
                    "gross_profit": {"type": "number"},
                    "cost_of_revenue": {"type": "number", "description": "Use if Gross Profit is not directly shown."},
                    "operating_income": {"type": "number", "description": "Always include to compute Operating Margin %."},
                    "net_income": {"type": "number", "description": "Always include to compute Net Margin %."},
                    "previous_revenue": {"type": "number"},
                    "previous_gross_profit": {"type": "number"},
                    "previous_cost_of_revenue": {"type": "number"},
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
            "description": (
                "Compute Operating Cash Flow YoY %, Free Cash Flow, and clear generated/used directions for investing and financing cash flows. "
                "Include operating_cash_flow, previous_operating_cash_flow, investing_cash_flow, financing_cash_flow, and capex."
            ),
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
            if tool_name == "calculate_liquidity_ratios":
                liq_error = _validate_liquidity_arguments(document_id, arguments)
                if liq_error:
                    return {"error": liq_error}
            if tool_name == "calculate_leverage_ratios":
                guard_error = _validate_leverage_arguments(document_id, arguments)
                if guard_error:
                    return {"error": guard_error}
            if tool_name == "calculate_return_ratios":
                ret_error = _validate_return_arguments(document_id, arguments)
                if ret_error:
                    return {"error": ret_error}
            if tool_name == "analyze_cash_flow":
                cf_error = _validate_cash_flow_arguments(document_id, arguments)
                if cf_error:
                    return {"error": cf_error}
            return _CALCULATION_HANDLERS[tool_name](**arguments)
        return {"error": f"Unknown tool: {tool_name}"}
    except (TypeError, ValueError) as exc:
        return {"error": str(exc)}
