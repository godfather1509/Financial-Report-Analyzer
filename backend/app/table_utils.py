from __future__ import annotations

import re

# Shared helpers to clean and normalize Markdown tables extracted from PDFs.
# Putting table cleanup in one place prevents US, European, and Indian report layouts
# from confusing small local LLMs with split headers, `<br>` tags, or 5+ period columns.

_MONTH_NUMS: dict[str, int] = {
    "january": 1, "jan": 1,
    "february": 2, "feb": 2,
    "march": 3, "mar": 3,
    "april": 4, "apr": 4,
    "may": 5,
    "june": 6, "jun": 6,
    "july": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10,
    "november": 11, "nov": 11,
    "december": 12, "dec": 12,
}


def clean_cell(cell: str) -> str:
    """Strip HTML tags (`<br>`, `<sup>`, `<u>`, `<mark>`) and extra whitespace from a cell."""
    no_br = re.sub(r"<br\s*/?>", " ", cell)
    no_sup = re.sub(r"</?(?:sup|sub|u|mark|b|i|em|strong)[^>]*>", "", no_br, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", no_sup).strip()


def split_md_row(line: str) -> list[str]:
    """Split a Markdown table row while preserving empty leading/trailing cells."""
    stripped = line.strip()
    parts = stripped.split("|")
    if stripped.startswith("|") and parts:
        parts = parts[1:]
    if stripped.endswith("|") and parts:
        parts = parts[:-1]
    return [clean_cell(c) for c in parts]


def _is_separator_row(cells: list[str]) -> bool:
    return bool(cells) and all(set(c) <= {"-", ":"} for c in cells if c)


def parse_header_date_score(text: str) -> tuple[int, int, int] | None:
    """Parse `(year, month, day)` from quarterly, FY, or date table column headers."""
    # Pattern 1: '1Q FY23', '4Q FY22', '1Q 2023' (prefix quarter style used in Indian filings)
    pre_q = re.findall(
        r"\b([1-4])\s*Q\s*(?:FY\s*)?(20\d{2}|\d{2})\b", text, flags=re.IGNORECASE
    )
    if pre_q:
        scores = []
        for q_str, y_str in pre_q:
            year = int(y_str) if len(y_str) == 4 else 2000 + int(y_str)
            scores.append((year, int(q_str) * 3, 0))
        return max(scores)

    # Pattern 2: 'Q3-2026', 'Q1 2025', 'Q3-26', 'Q3 FY26'
    post_q = re.findall(
        r"\bQ([1-4])\s*[-/,\s]*(?:FY\s*)?(20\d{2}|\d{2})\b", text, flags=re.IGNORECASE
    )
    if post_q:
        scores = []
        for q_str, y_str in post_q:
            year = int(y_str) if len(y_str) == 4 else 2000 + int(y_str)
            scores.append((year, int(q_str) * 3, 0))
        return max(scores)

    # Pattern 3: Month + day/year, supporting apostrophe years like '30 Jun'22' or 'June 27, 2026'
    m_names = "|".join(_MONTH_NUMS)
    dmy = re.findall(
        rf"\b(?:(\d{{1,2}})[-/,\s]+)?({m_names})[a-z]*[-/,\s'’]+(?:(\d{{1,2}})[,\s]+)?(20\d{{2}}|\d{{2}})\b",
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

    # Pattern 4: Standalone Fiscal Year like 'FY22' or 'FY2025'
    fy = re.findall(r"\bFY\s*[-']?(20\d{2}|\d{2})\b", text, flags=re.IGNORECASE)
    if fy:
        years = [int(y) if len(y) == 4 else 2000 + int(y) for y in fy]
        return (max(years), 0, 0)

    # Pattern 5: Standalone 4-digit year like '2024', '2025'
    years = [int(y) for y in re.findall(r"\b(20\d{2})\b", text)]
    if not years:
        return None
    lowered_tokens = re.findall(r"[a-z]+", text.lower())
    month = max((_MONTH_NUMS.get(tok, 0) for tok in lowered_tokens), default=0)
    return (max(years), month, 0)


def _extract_table_header_info(
    page_text: str,
) -> tuple[dict[int, list[str]], dict[int, tuple[int, int, int]]]:
    """Collect header text and parsed date scores for the primary Markdown table on a page."""
    header_texts: dict[int, list[str]] = {}
    table_lines_seen = 0
    for line in page_text.splitlines():
        if "|" not in line:
            continue
        cells = split_md_row(line)
        if len(cells) < 3:
            continue
        if _is_separator_row(cells):
            table_lines_seen += 1
            continue
        has_money = any(
            re.search(r"[\$€£₹]|\d{1,3},\d{3}", c) for c in cells[1:]
        )
        if has_money or table_lines_seen >= 5:
            break
        for idx, cell in enumerate(cells[1:], start=1):
            if cell:
                header_texts.setdefault(idx, []).append(cell)
        table_lines_seen += 1

    col_scores: dict[int, tuple[int, int, int]] = {}
    for idx, parts in header_texts.items():
        # Skip percentage-change / YoY variance columns so they are never treated as periods.
        joined = " ".join(parts)
        if re.search(r"(?:%\s*chg|yoy|change)", joined, flags=re.IGNORECASE):
            continue
        score = parse_header_date_score(joined)
        if score is not None:
            col_scores[idx] = score
    return header_texts, col_scores


def infer_column_pair(page_text: str) -> tuple[int | None, int | None, str | None]:
    """Identify `(latest_col, yoy_prior_col, prompt_hint)` from a Markdown table header."""
    header_texts, col_scores = _extract_table_header_info(page_text)
    if len(header_texts) < 2 or len(col_scores) < 2 or len(set(col_scores.values())) <= 1:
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


def _find_label_column(cells: list[str]) -> str:
    """Pick the text description column (handles Indian tables with a `Sr. No.` col 0)."""
    if not cells:
        return ""
    if len(cells) >= 2 and cells[0] and re.fullmatch(r"[\d.a-z()]{1,6}", cells[0], flags=re.IGNORECASE):
        if cells[1] and not re.fullmatch(r"[\d,.\-()%$₹€£—]+", cells[1]):
            return f"{cells[0]} {cells[1]}".strip()
    return cells[0]


def project_clean_statement_text(page_text: str) -> str:
    """Clean `<br>`/`<sup>` tags and project wide tables to `(Current | YoY Prior)` when unambiguous.

    Keeping only the current and prior-year YoY columns cuts token usage in half on 5-column
    reports and stops small 7B models from grabbing sequential quarters or reversed columns.
    """
    # Strip HTML cell clutter across the whole page first.
    cleaned_lines: list[str] = []
    for raw_line in page_text.splitlines():
        if "|" in raw_line:
            cells = split_md_row(raw_line)
            if _is_separator_row(cells):
                cleaned_lines.append("|" + "|".join(["---"] * len(cells)) + "|")
            else:
                cleaned_lines.append("|" + "|".join(cells) + "|")
        else:
            cleaned_lines.append(clean_cell(raw_line))
    cleaned_text = "\n".join(cleaned_lines)

    latest_col, yoy_col, _ = infer_column_pair(cleaned_text)
    if latest_col is None:
        return cleaned_text

    # Only project when we have a clean single latest column (and optionally YoY column).
    projected: list[str] = []
    for line in cleaned_lines:
        if "|" not in line:
            projected.append(line)
            continue
        cells = split_md_row(line)
        if _is_separator_row(cells):
            sep = "|---|---|---|" if (yoy_col is not None and yoy_col != latest_col) else "|---|---|"
            projected.append(sep)
            continue
        if len(cells) <= latest_col:
            projected.append(line)
            continue

        label = _find_label_column(cells)
        cur_val = cells[latest_col] if latest_col < len(cells) else ""
        if yoy_col is not None and yoy_col != latest_col and yoy_col < len(cells):
            prev_val = cells[yoy_col]
            projected.append(f"| {label} | {cur_val} | {prev_val} |")
        else:
            projected.append(f"| {label} | {cur_val} |")

    return "\n".join(projected)
