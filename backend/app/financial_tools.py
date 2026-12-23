from __future__ import annotations

# Deterministic financial calculation functions.
# Keeping math in Python ensures exact numbers instead of letting an AI model guess.


def _safe_divide(numerator: float, denominator: float, label: str) -> float:
    """Divide two numbers safely and raise a clear error if dividing by zero."""
    if denominator == 0:
        raise ValueError(f"Cannot compute {label}: denominator cannot be zero.")
    return numerator / denominator


def calculate_yoy_growth(current_value: float, previous_value: float) -> dict:
    """Calculate absolute change and percentage growth between two periods.

    If `previous_value` is 0, percentage growth is undefined (except 0 -> 0), so
    we still return `absolute_change` instead of failing.
    """
    raw_change = current_value - previous_value

    if previous_value == 0:
        if current_value == 0:
            return {
                "current_value": current_value,
                "previous_value": previous_value,
                "absolute_change": 0.0,
                "growth_percent": 0.0,
                "note": "Both periods are 0, so growth is 0.0%.",
            }
        return {
            "current_value": current_value,
            "previous_value": previous_value,
            "absolute_change": round(raw_change, 4),
            "growth_percent": None,
            "note": "Percentage growth is undefined (N/A) because previous_value is 0; see absolute_change.",
        }

    growth_pct = (raw_change / abs(previous_value)) * 100
    return {
        "current_value": current_value,
        "previous_value": previous_value,
        "absolute_change": round(raw_change, 4),
        "growth_percent": round(growth_pct, 2),
    }


def _compute_single_period_margins(
    *,
    revenue: float,
    gross_profit: float | None,
    operating_income: float | None,
    net_income: float | None,
    prefix: str = "",
) -> dict[str, float]:
    """Compute margin percentages for one reporting period."""
    if revenue == 0:
        raise ValueError("Cannot compute margins: revenue cannot be zero.")

    out: dict[str, float] = {}
    if gross_profit is not None:
        out[f"{prefix}gross_margin_percent"] = round((gross_profit / revenue) * 100, 2)
    if operating_income is not None:
        out[f"{prefix}operating_margin_percent"] = round(
            (operating_income / revenue) * 100, 2
        )
    if net_income is not None:
        out[f"{prefix}net_margin_percent"] = round((net_income / revenue) * 100, 2)
    return out


def calculate_profit_margins(
    revenue: float,
    gross_profit: float | None = None,
    operating_income: float | None = None,
    net_income: float | None = None,
    previous_revenue: float | None = None,
    previous_gross_profit: float | None = None,
    previous_operating_income: float | None = None,
    previous_net_income: float | None = None,
    period_label: str | None = None,
) -> dict:
    """Calculate revenue YoY growth and Gross, Operating, and Net Profit Margins (%) for one consistent period."""
    result: dict[str, object] = {}
    if period_label:
        result["period_label"] = period_label

    result["revenue"] = revenue
    result.update(
        _compute_single_period_margins(
            revenue=revenue,
            gross_profit=gross_profit,
            operating_income=operating_income,
            net_income=net_income,
        )
    )

    if previous_revenue is not None:
        result["previous_revenue"] = previous_revenue
        yoy = calculate_yoy_growth(revenue, previous_revenue)
        result["revenue_yoy_change"] = yoy["absolute_change"]
        result["revenue_yoy_percent"] = yoy["growth_percent"]
        result.update(
            _compute_single_period_margins(
                revenue=previous_revenue,
                gross_profit=previous_gross_profit,
                operating_income=previous_operating_income,
                net_income=previous_net_income,
                prefix="previous_",
            )
        )
    return result


def calculate_liquidity_ratios(
    current_assets: float,
    current_liabilities: float,
    inventory: float = 0.0,
) -> dict:
    """Calculate Current Ratio and Quick Ratio to measure short-term financial health."""
    current_ratio = _safe_divide(
        current_assets, current_liabilities, "Current Ratio"
    )
    quick_ratio = _safe_divide(
        current_assets - inventory, current_liabilities, "Quick Ratio"
    )
    return {
        "current_ratio": round(current_ratio, 3),
        "quick_ratio": round(quick_ratio, 3),
    }


def calculate_leverage_ratios(
    total_equity: float,
    commercial_paper: float = 0.0,
    short_term_debt: float = 0.0,
    long_term_debt: float = 0.0,
    other_debt: float = 0.0,
    debt_items: list[float] | None = None,
    total_debt: float | None = None,
    total_liabilities: float | None = None,
    ebitda: float | None = None,
    interest_expense: float | None = None,
) -> dict:
    """Calculate Debt-to-Equity and optional Liabilities-to-Equity, Debt-to-EBITDA, and Interest Coverage.

    Pass debt rows as `commercial_paper`, `short_term_debt`, `long_term_debt`, and `other_debt`
    so Python sums them accurately instead of mixing debt with total liabilities.
    """
    if debt_items is not None and len(debt_items) > 0:
        resolved_debt = sum(debt_items)
    elif total_debt is not None:
        resolved_debt = total_debt
    else:
        resolved_debt = commercial_paper + short_term_debt + long_term_debt + other_debt
        if resolved_debt == 0 and all(
            v == 0 for v in (commercial_paper, short_term_debt, long_term_debt, other_debt)
        ):
            raise ValueError(
                "Provide debt values (`commercial_paper`, `short_term_debt`, `long_term_debt`, or `total_debt`)."
            )

    result: dict[str, float] = {
        "total_debt": round(resolved_debt, 4),
        "debt_to_equity": round(
            _safe_divide(resolved_debt, total_equity, "Debt-to-Equity"), 3
        ),
    }
    if total_liabilities is not None:
        result["liabilities_to_equity"] = round(
            _safe_divide(total_liabilities, total_equity, "Liabilities-to-Equity"), 3
        )
    if ebitda is not None:
        result["debt_to_ebitda"] = round(
            _safe_divide(resolved_debt, ebitda, "Debt-to-EBITDA"), 3
        )
    if ebitda is not None and interest_expense is not None:
        result["ebitda_interest_coverage"] = round(
            _safe_divide(ebitda, interest_expense, "Interest Coverage"), 3
        )
    return result


def calculate_return_ratios(
    net_income: float,
    total_equity: float | None = None,
    total_assets: float | None = None,
) -> dict:
    """Calculate Return on Equity (ROE %) and Return on Assets (ROA %)."""
    result: dict[str, float] = {}
    if total_equity is not None:
        result["roe_percent"] = round(
            _safe_divide(net_income, total_equity, "ROE") * 100, 2
        )
    if total_assets is not None:
        result["roa_percent"] = round(
            _safe_divide(net_income, total_assets, "ROA") * 100, 2
        )
    if not result:
        raise ValueError("Provide at least total_equity or total_assets.")
    return result


def _flow_direction(amount: float) -> str:
    return "generated" if amount >= 0 else "used"


def analyze_cash_flow(
    operating_cash_flow: float,
    previous_operating_cash_flow: float | None = None,
    investing_cash_flow: float | None = None,
    previous_investing_cash_flow: float | None = None,
    financing_cash_flow: float | None = None,
    previous_financing_cash_flow: float | None = None,
    capex: float | None = None,
) -> dict:
    """Analyze operating, investing, financing cash flows and Free Cash Flow."""
    result: dict[str, object] = {
        "operating_cash_flow": operating_cash_flow,
        "operating_flow_direction": _flow_direction(operating_cash_flow),
    }

    if previous_operating_cash_flow is not None:
        ocf_yoy = calculate_yoy_growth(
            operating_cash_flow, previous_operating_cash_flow
        )
        result["operating_cash_flow_change"] = ocf_yoy["absolute_change"]
        result["operating_cash_flow_yoy_percent"] = ocf_yoy["growth_percent"]

    if capex is not None:
        result["free_cash_flow"] = round(operating_cash_flow - abs(capex), 4)

    if investing_cash_flow is not None:
        result["investing_cash_flow"] = investing_cash_flow
        result["investing_flow_direction"] = _flow_direction(investing_cash_flow)
        if previous_investing_cash_flow is not None:
            result["previous_investing_cash_flow"] = previous_investing_cash_flow
            result["previous_investing_flow_direction"] = _flow_direction(
                previous_investing_cash_flow
            )

    if financing_cash_flow is not None:
        result["financing_cash_flow"] = financing_cash_flow
        result["financing_flow_direction"] = _flow_direction(financing_cash_flow)
        if previous_financing_cash_flow is not None:
            result["previous_financing_cash_flow"] = previous_financing_cash_flow
            result["previous_financing_flow_direction"] = _flow_direction(
                previous_financing_cash_flow
            )

    return result
