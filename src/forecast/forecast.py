"""Basic 30-day cash flow forecast.

Plain Python, no AI: the same input always gives the same numbers.
All money math uses Decimal (exact to the cent), never floats.

Run from the project root:
    python src/forecast.py data/sample_input.json
    python src/forecast.py data/sample_input.json --scenario data/scenario_delay_inv11.json
"""
from __future__ import annotations

import argparse
import calendar
import copy
import json
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

HORIZON_DAYS = 30
CENTS = Decimal("0.01")
_STEP_DAYS = {"weekly": 7, "biweekly": 14}
FREQUENCIES = {"one_time", "weekly", "biweekly", "monthly"}


# ---------------------------------------------------------------- helpers

def _money(value) -> Decimal:
    return Decimal(str(value)).quantize(CENTS, ROUND_HALF_UP)


def _d(value: str) -> date:
    return date.fromisoformat(value)


def _add_months(first: date, n: int) -> date:
    """first + n months, keeping the original day (clamped, e.g. Jan 31 -> Feb 28)."""
    index = first.month - 1 + n
    year, month = first.year + index // 12, index % 12 + 1
    return date(year, month, min(first.day, calendar.monthrange(year, month)[1]))


def load_input(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def validate_input(data: dict) -> None:
    for key in ("as_of", "starting_balance", "recurring_bills", "invoices"):
        if key not in data:
            raise ValueError(f"input is missing '{key}'")
    _d(data["as_of"])
    _money(data["starting_balance"])
    for bill in data["recurring_bills"]:
        for key in ("id", "name", "amount", "frequency", "next_due"):
            if key not in bill:
                raise ValueError(f"bill {bill.get('id', '?')} is missing '{key}'")
        if bill["frequency"] not in FREQUENCIES:
            raise ValueError(f"bill {bill['id']}: unknown frequency '{bill['frequency']}'")
        if _money(bill["amount"]) <= 0:
            raise ValueError(f"bill {bill['id']}: amount must be positive")
        _d(bill["next_due"])
    for inv in data["invoices"]:
        for key in ("id", "client", "amount", "due_date", "status"):
            if key not in inv:
                raise ValueError(f"invoice {inv.get('id', '?')} is missing '{key}'")
        if _money(inv["amount"]) <= 0:
            raise ValueError(f"invoice {inv['id']}: amount must be positive")
        _d(inv["due_date"])


# ---------------------------------------------------------------- forecast

def _bill_dates(bill: dict, after: date, through: date):
    """Due dates of one bill that fall in (after, through]."""
    first = _d(bill["next_due"])
    freq = bill["frequency"]
    if freq == "one_time":
        if after < first <= through:
            yield first
    elif freq in _STEP_DAYS:
        step, d = timedelta(days=_STEP_DAYS[freq]), first
        while d <= through:
            if d > after:
                yield d
            d += step
    elif freq == "monthly":
        n = 0
        while True:
            d = _add_months(first, n)
            if d > through:
                break
            if d > after:
                yield d
            n += 1
    else:
        raise ValueError(f"bill {bill['id']}: unknown frequency '{freq}'")


def _collect_events(data: dict, as_of: date, through: date):
    """Map each date to its money events (bills negative, invoices positive)."""
    events: dict[date, list[dict]] = {}
    warnings: list[str] = []
    for bill in data["recurring_bills"]:
        for d in _bill_dates(bill, as_of, through):
            events.setdefault(d, []).append(
                {"kind": "bill", "id": bill["id"], "name": bill["name"],
                 "amount": -_money(bill["amount"])})
    for inv in data["invoices"]:
        if inv["status"] == "paid":
            continue
        due = _d(inv["due_date"])
        if due <= as_of:
            warnings.append(
                f"invoice {inv['id']} ({inv['client']}) is overdue (due {inv['due_date']}); "
                "not counted in the forecast")
        elif due <= through:
            events.setdefault(due, []).append(
                {"kind": "invoice", "id": inv["id"], "name": inv["client"],
                 "amount": _money(inv["amount"])})
    return events, warnings


def forecast(data: dict, horizon_days: int = HORIZON_DAYS) -> dict:
    """Day-by-day balance for `horizon_days` days after `as_of`.

    starting_balance is the balance at the end of as_of (anything due that day is
    assumed to be already in it). Day 1 is as_of + 1 day.
    """
    validate_input(data)
    as_of = _d(data["as_of"])
    through = as_of + timedelta(days=horizon_days)
    events, warnings = _collect_events(data, as_of, through)

    start = _money(data["starting_balance"])
    balance = start
    daily = []
    lowest, lowest_date, first_negative = None, None, None
    for i in range(1, horizon_days + 1):
        day = as_of + timedelta(days=i)
        todays = events.get(day, [])
        change = sum((e["amount"] for e in todays), Decimal("0"))
        balance += change
        daily.append({
            "date": day.isoformat(),
            "balance": float(balance),
            "change": float(change),
            "events": [{**e, "amount": float(e["amount"])} for e in todays],
        })
        if lowest is None or balance < lowest:  # strict <, so ties keep the earliest date
            lowest, lowest_date = balance, day
        if balance < 0 and first_negative is None:
            first_negative = day

    return {
        "as_of": as_of.isoformat(),
        "horizon_days": horizon_days,
        "starting_balance": float(start),
        "daily": daily,
        "ending_balance": float(balance),
        "lowest_balance": float(lowest),
        "lowest_date": lowest_date.isoformat(),
        "goes_below_zero": lowest < 0,
        "first_negative_date": first_negative.isoformat() if first_negative else None,
        "warnings": warnings,
    }


# ---------------------------------------------------------------- scenarios

SCENARIO_TYPES = (
    "delay_invoice",   # {"type", "invoice_id", "days"}  client pays `days` later
    "cancel_invoice",  # {"type", "invoice_id"}          invoice is never paid
    "delay_bill",      # {"type", "bill_id", "days"}     bill (and its schedule) moves `days` later
    "cancel_bill",     # {"type", "bill_id"}             bill goes away
    "add_expense",     # {"type", "amount", "date", "name"?}  one-time cost
    "add_income",      # {"type", "amount", "date", "name"?}  one-time money in
)


def _find(items: list[dict], item_id: str, label: str) -> dict:
    for item in items:
        if item["id"] == item_id:
            return item
    known = ", ".join(i["id"] for i in items)
    raise ValueError(f"no {label} with id '{item_id}' (known: {known})")


def apply_scenario(data: dict, change: dict) -> dict:
    """Return a modified copy of `data` with one change applied. Original is untouched."""
    out = copy.deepcopy(data)
    kind = change.get("type")
    if kind == "delay_invoice":
        inv = _find(out["invoices"], change["invoice_id"], "invoice")
        inv["due_date"] = (_d(inv["due_date"]) + timedelta(days=int(change["days"]))).isoformat()
    elif kind == "cancel_invoice":
        inv = _find(out["invoices"], change["invoice_id"], "invoice")
        out["invoices"].remove(inv)
    elif kind == "delay_bill":
        bill = _find(out["recurring_bills"], change["bill_id"], "bill")
        bill["next_due"] = (_d(bill["next_due"]) + timedelta(days=int(change["days"]))).isoformat()
    elif kind == "cancel_bill":
        bill = _find(out["recurring_bills"], change["bill_id"], "bill")
        out["recurring_bills"].remove(bill)
    elif kind == "add_expense":
        out["recurring_bills"].append({
            "id": "scenario-expense", "name": change.get("name", "One-time expense"),
            "amount": change["amount"], "frequency": "one_time", "next_due": change["date"]})
    elif kind == "add_income":
        out["invoices"].append({
            "id": "scenario-income", "client": change.get("name", "One-time income"),
            "amount": change["amount"], "due_date": change["date"], "status": "unpaid"})
    else:
        raise ValueError(f"unknown scenario type '{kind}' (use one of: {', '.join(SCENARIO_TYPES)})")
    return out


def forecast_with_scenario(data: dict, change: dict, horizon_days: int = HORIZON_DAYS) -> dict:
    """Re-run the forecast with one change and compare it with the baseline."""
    base = forecast(data, horizon_days)
    result = forecast(apply_scenario(data, change), horizon_days)
    result["scenario"] = change
    result["vs_baseline"] = {
        "lowest_balance_change": round(result["lowest_balance"] - base["lowest_balance"], 2),
        "ending_balance_change": round(result["ending_balance"] - base["ending_balance"], 2),
        "goes_below_zero_before": base["goes_below_zero"],
        "goes_below_zero_after": result["goes_below_zero"],
    }
    return result


# ---------------------------------------------------------------- CLI

def _usd(x: float) -> str:
    return f"-${abs(x):,.2f}" if x < 0 else f"${x:,.2f}"


def format_summary(result: dict) -> str:
    lines = [f"Forecast: {result['horizon_days']} days after {result['as_of']}, "
             f"starting balance {_usd(result['starting_balance'])}"]
    if "scenario" in result:
        lines.append(f"Scenario: {json.dumps(result['scenario'])}")
    lines.append("")
    for day in result["daily"]:
        if day["events"]:
            what = "; ".join(f"{e['name']} {_usd(e['amount'])}" for e in day["events"])
            lines.append(f"  {day['date']}  {_usd(day['balance']):>11}   {what}")
    lines += ["",
              f"Ending balance:  {_usd(result['ending_balance'])}",
              f"Lowest balance:  {_usd(result['lowest_balance'])} on {result['lowest_date']}"]
    if result["goes_below_zero"]:
        lines.append(f"BELOW ZERO: first negative day is {result['first_negative_date']}")
    else:
        lines.append("Stays above zero for the whole period.")
    if "vs_baseline" in result:
        v = result["vs_baseline"]
        lines.append(f"Vs baseline: lowest balance {v['lowest_balance_change']:+,.2f}, "
                     f"ending balance {v['ending_balance_change']:+,.2f}")
    for w in result["warnings"]:
        lines.append(f"Warning: {w}")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="30-day cash flow forecast")
    parser.add_argument("input", help="path to input JSON (see data/sample_input.json)")
    parser.add_argument("--scenario", help="path to a JSON file holding one scenario change")
    parser.add_argument("--json", action="store_true", help="print the full result as JSON")
    args = parser.parse_args()

    data = load_input(args.input)
    if args.scenario:
        with open(args.scenario, encoding="utf-8") as f:
            result = forecast_with_scenario(data, json.load(f))
    else:
        result = forecast(data)
    print(json.dumps(result, indent=2) if args.json else format_summary(result))


if __name__ == "__main__":
    main()
