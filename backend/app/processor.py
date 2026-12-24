from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable

from app.config import (
    MAX_TOOL_STEPS,
    OLLAMA_BASE_URL,
    OLLAMA_MODEL,
    OLLAMA_TIMEOUT_SECONDS,
)
from app.database import (
    PageRecord,
    get_document_pages,
    keyword_search_document_pages,
    search_document_pages,
    semantic_search_pages,
)
from app.embeddings import EmbeddingUnavailableError
from app.report_tools import TOOL_DEFINITIONS, execute_tool, infer_latest_column_info
from app.table_utils import project_clean_statement_text
SYSTEM_PROMPT = """You are a senior financial analyst.
Relevant pages from the uploaded PDF report are ALREADY provided in the user message (Markdown tables).

Rules:
1. Analyze the provided pages immediately. Only call `search_report` or `read_pages` if a needed figure is missing.
2. NEVER ask the user to choose sections or clarify what they want.
3. On your FIRST turn, call the Python calculation tools (`calculate_profit_margins` with `period_label`, `revenue`, `previous_revenue`, `cost_of_revenue` or `gross_profit`, `operating_income`, `net_income`; `calculate_liquidity_ratios`; `calculate_leverage_ratios`; `calculate_return_ratios`; `analyze_cash_flow` with `operating_cash_flow`, `previous_operating_cash_flow`, `investing_cash_flow`, `financing_cash_flow`, `capex`) BEFORE writing the final report. Pass plain numbers only in JSON arguments (never arithmetic expressions).
4. Read table column headers carefully (note whether the latest period is the LEFT column or the RIGHT column). Pass `revenue`, `previous_revenue`, `cost_of_revenue` (or `gross_profit`), `operating_income`, and `net_income` from consistent columns and state the exact header period in your output. If the table shows `Cost of revenues` / `Cost of sales` instead of `Gross profit`, pass `cost_of_revenue` and omit `gross_profit`.
5. Debt rule: pass `commercial_paper`, `short_term_debt`, and `long_term_debt` from the SAME latest Balance Sheet column. Pass `0` for any debt row not listed (NEVER pass another year's debt, Total Liabilities, or Other current liabilities as debt).
6. Cash flow rule: use the `"Net cash ... operating/investing/financing activities"` total lines (NOT individual sub-rows like stock repurchases or debt proceeds) and include `previous_operating_cash_flow` + `capex`.
7. If any tool returns an `error`, read the corrected column values in the hint and retry that tool cleanly. Never invent or manually guess a ratio whose tool call failed.
8. Only pass `ebitda` or `interest_expense` if explicitly labeled `"EBITDA"` or `"Interest expense"` in the report; otherwise omit them.
9. Cite ONLY the exact `[BEGIN PAGE X]` page number where each figure actually appears as `(Page X)` (do not confuse neighboring pages like Operations vs Balance Sheet vs Cash Flows, and ignore printed page footers).

10. If the Document Scope Note states a Balance Sheet or Statement of Cash Flows is absent from the filing, report only the metrics/ratios explicitly present and write `"Not reported in this filing"` for absent statements—NEVER invent figures.

Formatting rule:
- Output ONLY the clean structured report—never include meta-commentary about tool errors or retries.
- Copy Python's exact rounded numbers/percentages verbatim (never re-round `1.391` to `1.40` or `33.92%` to `34.0%`).
- Be concise and numbers-first: use short `###` headings and 1-line bullets with direct figures, percentages, and `(Page X)`.
- Cover: Revenue & Profitability, Balance Sheet/Liquidity/Leverage, Cash Flow, and Key Risks.
- Key Risks MUST describe concrete business, regulatory, competition, or supply-chain risks from the Risk Factors / Forward-Looking Statements pages (never repeat financial ratios as risks)."""

_BROAD_REPORT_KEYWORDS = (
    "complete",
    "full",
    "overall",
    "summary",
    "summarize",
    "analyse",
    "analyze",
    "report",
    "overview",
    "health",
    "everything",
)

# High-level semantic concepts for broad "complete report" requests.
# Unlike exact keyword lists, `nomic-embed-text` matches these across any company/format.
_FULL_REPORT_INTENTS: tuple[tuple[str, bool], ...] = (
    (
        "Income statement: total net revenues or net sales, revenue from operations, cost of sales, gross margin, operating expenses, operating income or income from operations, profit before tax, net income, profit for the period",
        True,
    ),
    (
        "Balance sheet financial position: cash and cash equivalents, accounts receivable, total current assets, property and equipment, total assets, accounts payable, total current liabilities, long-term debt, total liabilities, retained earnings, net worth, debt equity ratio, stockholders equity",
        True,
    ),
    (
        "Statement of cash flows: net cash provided by or from operating activities, depreciation and amortization, additions to property and equipment, capital expenditures, investing activities, financing activities, cash dividends, share repurchases",
        True,
    ),
    (
        "Risk factors, supply chain constraints, competition, business environment, outlook, legal proceedings, and forward-looking business risks",
        False,
    ),
)

MAX_PRELOADED_PAGES = 4
MAX_CHARS_TABLE_PAGE = 3400
MAX_CHARS_PROSE_PAGE = 2200


@dataclass(frozen=True)
class AnalysisResult:
    """Final output returned by `process_report_and_prompt`."""

    output: str
    model: str
    tokens_used: int | None = None
    citations: list[dict[str, Any]] = field(default_factory=list)


class LlmServiceError(RuntimeError):
    """Raised when the local Ollama server cannot be reached or returns an error."""


class AnalysisCancelledError(RuntimeError):
    """Raised when the user cancels a running analysis job."""


def _is_broad_report_prompt(prompt: str) -> bool:
    """Return True if the user is asking for a full/general report analysis."""
    lowered = prompt.lower()
    return any(word in lowered for word in _BROAD_REPORT_KEYWORDS)


def _select_relevant_pages(document_id: str, prompt: str) -> list[PageRecord]:
    """Pick the most relevant PDF pages using semantic vector search (with keyword fallback)."""
    all_pages = [p for p in get_document_pages(document_id) if p.text_content.strip()]
    if not all_pages:
        return []

    if len(all_pages) <= MAX_PRELOADED_PAGES:
        return all_pages

    chosen_by_num: dict[int, PageRecord] = {}

    try:
        if _is_broad_report_prompt(prompt):
            _, has_cash_flow = _inspect_statement_availability(all_pages)
            for idx, (intent_query, prefers_table) in enumerate(_FULL_REPORT_INTENTS):
                if idx == 2 and not has_cash_flow:
                    continue
                ranked = semantic_search_pages(
                    document_id,
                    intent_query,
                    limit=len(all_pages),
                    prefers_table=prefers_table,
                )
                for candidate in ranked:
                    if candidate.page_number not in chosen_by_num:
                        chosen_by_num[candidate.page_number] = candidate
                        break
                if len(chosen_by_num) >= MAX_PRELOADED_PAGES:
                    break
            # If a filing has no Cash Flow Statement (e.g. SEBI quarterly results), grab a financial highlights page if room remains.
            if not has_cash_flow and len(chosen_by_num) < MAX_PRELOADED_PAGES:
                for candidate in semantic_search_pages(
                    document_id,
                    "Consolidated financial highlights summary EBITDA cash profit net profit",
                    limit=len(all_pages),
                    prefers_table=True,
                ):
                    if candidate.page_number not in chosen_by_num:
                        chosen_by_num[candidate.page_number] = candidate
                        break
        else:
            for match in semantic_search_pages(
                document_id, prompt, limit=MAX_PRELOADED_PAGES
            ):
                chosen_by_num[match.page_number] = match
    except EmbeddingUnavailableError:
        # Fall back cleanly to keyword search if Ollama embeddings are unavailable.
        if _is_broad_report_prompt(prompt):
            for intent_query, _ in _FULL_REPORT_INTENTS:
                for candidate in keyword_search_document_pages(
                    document_id, intent_query, limit=len(all_pages)
                ):
                    if candidate.page_number not in chosen_by_num:
                        chosen_by_num[candidate.page_number] = candidate
                        break
        else:
            for match in search_document_pages(
                document_id, prompt, limit=MAX_PRELOADED_PAGES
            ):
                chosen_by_num[match.page_number] = match

    for page in all_pages:
        if len(chosen_by_num) >= MAX_PRELOADED_PAGES:
            break
        chosen_by_num.setdefault(page.page_number, page)

    return [chosen_by_num[num] for num in sorted(chosen_by_num)]


def _compact_page_text(text: str) -> str:
    """Clean tables and project wide multi-period columns to `(Current | YoY Prior)` while trimming prose."""
    cleaned = project_clean_statement_text(text.strip())
    has_table = "|" in cleaned

    if not has_table:
        if len(cleaned) <= MAX_CHARS_PROSE_PAGE:
            return cleaned
        lowered = cleaned.lower()
        risk_idx = -1
        for marker in ("forward-looking statements", "risk factors"):
            pos = lowered.find(marker)
            if pos >= 700:
                risk_idx = pos
                break
        if risk_idx != -1:
            tail = cleaned[risk_idx : risk_idx + 1400]
            return cleaned[:700] + "\n...[truncated]...\n" + tail
        return cleaned[:800] + "\n...[truncated]...\n" + cleaned[-1300:]

    cleaned = "\n".join(
        re.sub(r"[ \t]{2,}", " ", line.strip()) if "|" in line else line
        for line in cleaned.splitlines()
    )

    if len(cleaned) <= MAX_CHARS_TABLE_PAGE:
        return cleaned

    # For pages mixing long prose + tables (e.g., legal disclaimers above an Income Statement),
    # keep headings + Markdown table lines + short opening prose so the table isn't cut off.
    kept_lines: list[str] = []
    prose_chars = 0
    prose_budget = 450
    for line in cleaned.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        is_table_or_heading = "|" in stripped or stripped.startswith("#")
        if is_table_or_heading:
            kept_lines.append(stripped)
        elif prose_chars < prose_budget:
            remaining = prose_budget - prose_chars
            snippet = stripped if len(stripped) <= remaining else stripped[:remaining].rstrip() + "..."
            kept_lines.append(snippet)
            prose_chars += len(snippet)

    compacted = "\n".join(kept_lines)
    if len(compacted) > MAX_CHARS_TABLE_PAGE:
        return compacted[:MAX_CHARS_TABLE_PAGE] + "\n...[truncated]..."
    return compacted


def _inspect_statement_availability(all_pages: list[PageRecord]) -> tuple[bool, bool]:
    """Return `(has_balance_sheet, has_cash_flow)` across the document's Markdown tables."""
    has_balance_sheet = False
    has_cash_flow = False
    for page in all_pages:
        txt = page.text_content.lower()
        if "|" not in txt:
            continue
        if (
            ("total assets" in txt or "total current assets" in txt)
            and ("total liabilities" in txt or "total current liabilities" in txt or "stockholders" in txt or "shareholders" in txt)
        ):
            has_balance_sheet = True
        if (
            "investing activities" in txt
            or "net cash from (used in) investing" in txt
            or "cash flows from investing" in txt
        ):
            has_cash_flow = True
    return has_balance_sheet, has_cash_flow


def _detect_report_scope_note(all_pages: list[PageRecord]) -> str:
    """Detect whether the filing omits a Balance Sheet or Statement of Cash Flows table."""
    has_balance_sheet, has_cash_flow = _inspect_statement_availability(all_pages)

    missing: list[str] = []
    if not has_balance_sheet:
        missing.append("Balance Sheet table")
    if not has_cash_flow:
        missing.append("Statement of Cash Flows table")
    if not missing:
        return ""
    return (
        f"[Document scope note: This filing does NOT contain a full {' or '.join(missing)}. "
        "Report only the figures/pre-computed ratios explicitly shown in the filing and state "
        "'Not reported in this filing' for absent statements—NEVER invent numbers.]\n\n"
    )


def _format_preloaded_pages(pages: list[PageRecord]) -> str:
    """Format selected PDF pages into compact readable text blocks for the model prompt."""
    sections: list[str] = []
    for page in pages:
        compacted = _compact_page_text(page.text_content)
        _, col_note = infer_latest_column_info(compacted)
        hint_line = f"[{col_note}]\n" if col_note else ""
        sections.append(
            f"[BEGIN PAGE {page.page_number} — cite as (Page {page.page_number})]\n"
            f"{hint_line}{compacted}\n"
            f"[END PAGE {page.page_number}]"
        )
    return "\n\n".join(sections)


def _call_ollama_chat(
    *,
    model: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None,
    temperature: float,
) -> dict[str, Any]:
    """Send one chat request to the local Ollama server and return the JSON response."""
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "stream": False,
        "keep_alive": "10m",
        "options": {
            "temperature": temperature,
            "num_ctx": 8192,
            "num_predict": 700,
        },
    }
    if tools is not None:
        payload["tools"] = tools

    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{OLLAMA_BASE_URL}/api/chat",
        data=body,
        method="POST",
        headers={"Content-Type": "application/json"},
    )

    try:
        with urllib.request.urlopen(req, timeout=OLLAMA_TIMEOUT_SECONDS) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        error_text = exc.read().decode("utf-8", errors="replace")
        raise LlmServiceError(
            f"Ollama returned HTTP {exc.code}: {error_text}"
        ) from exc
    except urllib.error.URLError as exc:
        raise LlmServiceError(
            f"Could not connect to Ollama at {OLLAMA_BASE_URL}. Make sure Ollama is running."
        ) from exc


def _parse_tool_arguments(raw_args: Any) -> dict[str, Any]:
    """Convert Ollama tool arguments to a Python dict (handles both dict and JSON string)."""
    if isinstance(raw_args, dict):
        return raw_args
    if isinstance(raw_args, str):
        try:
            parsed = json.loads(raw_args)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def _record_citations(
    citations_by_page: dict[int, str],
    tool_name: str,
    tool_result: dict[str, Any],
) -> None:
    """Save page numbers and short excerpts whenever the model reads or searches pages."""
    if tool_name == "read_pages":
        for page in tool_result.get("pages", []):
            page_num = page.get("page")
            text = (page.get("text") or "").strip()
            if isinstance(page_num, int) and text:
                excerpt = text[:240] + ("..." if len(text) > 240 else "")
                citations_by_page.setdefault(page_num, excerpt)
    elif tool_name == "search_report":
        for match in tool_result.get("matches", []):
            page_num = match.get("page")
            excerpt = (match.get("excerpt") or "").strip()
            if isinstance(page_num, int) and excerpt:
                citations_by_page.setdefault(page_num, excerpt[:240])


def process_report_and_prompt(
    *,
    document_id: str,
    file_name: str,
    report_bytes: bytes,
    prompt: str,
    model: str | None = None,
    temperature: float | None = None,
    on_progress: Callable[[str], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> AnalysisResult:
    """Run the local AI model with preloaded financial pages and Python calculation tools."""
    def emit(msg: str) -> None:
        if on_progress:
            on_progress(msg)

    def check_cancelled() -> None:
        if should_cancel and should_cancel():
            raise AnalysisCancelledError("Analysis cancelled by user.")

    _ = len(report_bytes)
    all_pages = get_document_pages(document_id)
    chosen_model = (model or OLLAMA_MODEL).strip() or OLLAMA_MODEL
    chosen_temp = 0.1 if temperature is None else float(temperature)

    print(f"[Prompt Received] {prompt}", flush=True)
    print(
        f"[Analysis Start] file='{file_name}' total_pages={len(all_pages)} model='{chosen_model}'",
        flush=True,
    )

    if not all_pages or not any(p.text_content.strip() for p in all_pages):
        return AnalysisResult(
            output=(
                "No readable text could be extracted from this PDF. "
                "Please verify the file is not blank or corrupted."
            ),
            model=chosen_model,
            tokens_used=0,
            citations=[],
        )

    preloaded_pages = _select_relevant_pages(document_id, prompt)
    preloaded_nums = [p.page_number for p in preloaded_pages]
    print(f"[Preloaded Pages] {preloaded_nums}", flush=True)
    emit(f"Preloaded pages {preloaded_nums}. Running {chosen_model} (Step 1)...")

    citations_by_page: dict[int, str] = {}
    for page in preloaded_pages:
        text = page.text_content.strip()
        if text:
            citations_by_page[page.page_number] = (
                text[:240] + ("..." if len(text) > 240 else "")
            )

    scope_note = _detect_report_scope_note(all_pages)
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                f"Uploaded financial report: '{file_name}' ({len(all_pages)} total pages).\n"
                f"User request: {prompt}\n\n"
                f"{scope_note}"
                f"Preloaded relevant pages:\n\n{_format_preloaded_pages(preloaded_pages)}"
            ),
        },
    ]

    total_tokens = 0
    final_text = ""
    called_calc_tool = False
    failed_tools: dict[str, str] = {}
    failed_tool_retries = 0
    calc_tool_names = {
        "calculate_yoy_growth",
        "calculate_profit_margins",
        "calculate_liquidity_ratios",
        "calculate_leverage_ratios",
        "calculate_return_ratios",
        "analyze_cash_flow",
    }

    for step in range(1, MAX_TOOL_STEPS + 1):
        check_cancelled()
        response = _call_ollama_chat(
            model=chosen_model,
            messages=messages,
            tools=TOOL_DEFINITIONS,
            temperature=chosen_temp,
        )
        check_cancelled()

        total_tokens += int(response.get("prompt_eval_count") or 0)
        total_tokens += int(response.get("eval_count") or 0)

        assistant_msg = response.get("message") or {}
        messages.append(assistant_msg)

        tool_calls = assistant_msg.get("tool_calls") or []
        if not tool_calls:
            final_text = (assistant_msg.get("content") or "").strip()
            if step == 1 and not called_calc_tool:
                print("[Nudge] Step 1 returned no tool calls; requesting Python tool calls first.", flush=True)
                emit("Requesting Python calculation tools...")
                messages.pop()
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            "Before writing the report, call the Python calculation tools (`calculate_profit_margins`, "
                            "`calculate_liquidity_ratios`, `calculate_leverage_ratios`, `analyze_cash_flow`) "
                            "using plain JSON numbers only from the tables."
                        ),
                    }
                )
                continue
            if failed_tools and failed_tool_retries < 2 and step < MAX_TOOL_STEPS:
                failed_tool_retries += 1
                err_summary = "; ".join(
                    f"{name}: {err}" for name, err in failed_tools.items()
                )
                print(f"[Retry Failed Tools] {err_summary}", flush=True)
                emit(f"Retrying tool(s): {', '.join(failed_tools)}...")
                messages.pop()
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"Do not finish yet. Retry the failed tool(s) using the exact values from the error hint: {err_summary}"
                        ),
                    }
                )
                continue
            if final_text:
                break
            print("[Fallback] Empty tool/content response; retrying summary without tools.", flush=True)
            emit("Formatting final report...")
            fallback_response = _call_ollama_chat(
                model=chosen_model,
                messages=messages[:-1]
                + [
                    {
                        "role": "user",
                        "content": "Provide a concise, numbers-first financial report using short headings and 1-line bullets from the provided pages and tool results.",
                    }
                ],
                tools=None,
                temperature=chosen_temp,
            )
            total_tokens += int(fallback_response.get("prompt_eval_count") or 0)
            total_tokens += int(fallback_response.get("eval_count") or 0)
            final_text = (
                (fallback_response.get("message") or {}).get("content") or ""
            ).strip()
            break

        called_names: list[str] = []
        for call in tool_calls:
            func = call.get("function") or {}
            tool_name = str(func.get("name") or "")
            called_names.append(tool_name)
            if tool_name in calc_tool_names:
                called_calc_tool = True
            args = _parse_tool_arguments(func.get("arguments"))

            print(
                f"[Step {step} Tool Call] {tool_name}({json.dumps(args)})",
                flush=True,
            )
            result = execute_tool(tool_name, args, document_id=document_id)
            if "error" in result and tool_name in calc_tool_names:
                failed_tools[tool_name] = str(result["error"])
            else:
                failed_tools.pop(tool_name, None)
            _record_citations(citations_by_page, tool_name, result)

            messages.append(
                {
                    "role": "tool",
                    "content": json.dumps(result),
                }
            )
        emit(
            f"Step {step} ran {', '.join(called_names)}. Formatting report..."
        )
    else:
        check_cancelled()
        emit("Summarizing final report...")
        summary_response = _call_ollama_chat(
            model=chosen_model,
            messages=messages
            + [
                {
                    "role": "user",
                    "content": "Summarize your complete financial report clearly using the data and tool outputs already collected.",
                }
            ],
            tools=None,
            temperature=chosen_temp,
        )
        total_tokens += int(summary_response.get("prompt_eval_count") or 0)
        total_tokens += int(summary_response.get("eval_count") or 0)
        final_text = (
            (summary_response.get("message") or {}).get("content") or ""
        ).strip()

    if not final_text:
        final_text = "The model did not produce a text response."

    citations = [
        {"page": page_num, "excerpt": excerpt}
        for page_num, excerpt in sorted(citations_by_page.items())
    ]

    print(
        f"[Analysis Done] model='{chosen_model}' tokens={total_tokens} citations={len(citations)}",
        flush=True,
    )

    return AnalysisResult(
        output=final_text,
        model=chosen_model,
        tokens_used=total_tokens or None,
        citations=citations,
    )
