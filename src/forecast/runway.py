"""Months of runway and the cash-out date.

Runs the day-by-day forecast over a long horizon (default 24 months) and finds the first
day the balance reaches zero or below. That date is the cash-out date; the months from
today to that date are the runway.

What the runway counts: bills and retainers repeat for the whole horizon, but invoices,
payouts and raises count only the ones listed in the input. New income that hasn't been
billed yet is NOT counted unless you pass assumed_monthly_income, so the default runway
is conservative.
"""
from __future__ import annotations

import copy
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from .engine import _d, _money, add_months, forecast, validate_input
from .scenarios import apply_scenario, as_change

DAYS_PER_MONTH = Decimal("30.4375")  # 365.25 / 12
_TENTH = Decimal("0.1")


def _months(days: int) -> float:
    return float((Decimal(days) / DAYS_PER_MONTH).quantize(_TENTH, ROUND_HALF_UP))


def calculate_runway(data: dict, max_months: int = 24, include_raises: bool = True,
                     assumed_monthly_income: float = 0) -> dict:
    """Runway for one account.

    include_raises         False = ignore listed raises (runway without the funding).
    assumed_monthly_income extra income per month (first one a month after as_of), for
                           income not yet invoiced. Default 0.
    """
    validate_input(data)
    if max_months < 1:
        raise ValueError("max_months must be at least 1")
    extra = _money(assumed_monthly_income)
    if extra < 0:
        raise ValueError("assumed_monthly_income cannot be negative")

    work = copy.deepcopy(data)
    as_of = _d(work["as_of"])
    if not include_raises:
        work["raises"] = []
    if extra > 0:
        work.setdefault("recurring_income", []).append({
            "id": "assumed-run-rate", "client": "Assumed run-rate income", "amount": float(extra),
            "frequency": "monthly", "next_date": add_months(as_of, 1).isoformat()})

    horizon_days = (add_months(as_of, max_months) - as_of).days
    result = forecast(work, horizon_days)
    daily = result["daily"]
    start = _money(data["starting_balance"])

    cash_out: date | None = as_of if start <= 0 else None
    if cash_out is None:
        for day in daily:
            if day["balance"] <= 0:
                cash_out = _d(day["date"])
                break

    monthly_balances = []
    for i in range(1, max_months + 1):
        day = add_months(as_of, i)
        monthly_balances.append({"month": i, "date": day.isoformat(),
                                 "balance": daily[(day - as_of).days - 1]["balance"]})

    return {
        "account_id": data.get("account_id"),
        "currency": data.get("currency", "USD"),
        "as_of": as_of.isoformat(),
        "max_months": max_months,
        "horizon_days": horizon_days,
        "starting_balance": float(start),
        "include_raises": include_raises,
        "assumed_monthly_income": float(extra),
        "cash_out_date": cash_out.isoformat() if cash_out else None,
        "months_of_runway": _months((cash_out - as_of).days) if cash_out else None,
        "runway_beyond_horizon": cash_out is None,
        "monthly_balances": monthly_balances,
        "warnings": result["warnings"],
    }


def scenario_runway(data: dict, change, **options) -> dict:
    """Runway before and after one ScenarioChange. `options` go to calculate_runway."""
    change = as_change(change)
    before = calculate_runway(data, **options)
    after = calculate_runway(apply_scenario(data, change), **options)
    b, a = before["cash_out_date"], after["cash_out_date"]
    as_of = _d(before["as_of"])

    months_change = None
    if b and a:
        months_change = float((Decimal((_d(a) - _d(b)).days) / DAYS_PER_MONTH).quantize(_TENTH, ROUND_HALF_UP))
        summary = (f"Runway changes from {before['months_of_runway']} to {after['months_of_runway']} "
                   f"months ({months_change:+.1f}); cash-out moves from {b} to {a}.")
    elif a:
        summary = (f"The scenario creates a cash-out on {a} ({after['months_of_runway']} months); "
                   f"the baseline lasts beyond {before['max_months']} months.")
    elif b:
        summary = (f"The scenario removes the cash-out on {b}; cash now lasts beyond "
                   f"{after['max_months']} months.")
    else:
        summary = f"Cash lasts beyond {before['max_months']} months with or without the change."
    return {"scenario": change, "baseline": before, "after": after, "months_change": months_change,
            "cash_out_before": b, "cash_out_after": a, "summary": summary}


# ---------------------------------------------------------------- text output

def _usd(x: float) -> str:
    return f"-${abs(x):,.2f}" if x < 0 else f"${x:,.2f}"


def format_runway(r: dict) -> str:
    who = f" for {r['account_id']}" if r.get("account_id") else ""
    lines = [f"Runway{who}: starting balance {_usd(r['starting_balance'])} on {r['as_of']} ({r['currency']})"]
    if r["cash_out_date"]:
        lines.append(f"Cash-out date:   {r['cash_out_date']}  ({r['months_of_runway']} months)")
    else:
        lines.append(f"Cash-out date:   none within {r['max_months']} months")
    lines.append(f"Raises included:{'yes' if r['include_raises'] else 'no'}"
                 + (f"; assumed extra income {_usd(r['assumed_monthly_income'])}/month"
                    if r["assumed_monthly_income"] else ""))
    for w in r["warnings"]:
        lines.append(f"Warning: {w}")
    return "\n".join(lines)


def format_scenario_runway(r: dict) -> str:
    return "\n".join([f"Scenario: {r['scenario']}", "", "Before:", format_runway(r["baseline"]),
                      "", "After:", format_runway(r["after"]), "", r["summary"]])
