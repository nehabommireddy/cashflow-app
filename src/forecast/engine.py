"""Day-by-day operating cash forecast.

Plain Python, no AI: the same input always gives the same numbers.
All money math uses Decimal (exact to the cent), never floats.

Money out : recurring_bills
Money in  : recurring_income (retainers), invoices, payouts (platform / processor
            payouts), and raises (one-time capital coming in, e.g. a funding round).
Raises are cash but not earnings, so they never count toward the tax set-aside.

Run from the project root:
    python -m forecast data/sample_operating.json
    python -m forecast data/sample_operating.json --runway
    python -m forecast data/sample_operating.json --scenario data/scenario_late_payout.json
    python -m forecast data/sample_batch.json            # a JSON list of accounts
"""
from __future__ import annotations

import argparse
import calendar
import json
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

HORIZON_DAYS = 30
CENTS = Decimal("0.01")
ZERO = Decimal("0")
_STEP_DAYS = {"weekly": 7, "biweekly": 14}
FREQUENCIES = {"one_time", "weekly", "biweekly", "monthly"}
INCOME_KINDS = ("invoice", "retainer", "payout")  # earnings: these feed the tax set-aside
DONE_STATUSES = ("paid", "received")

# One-time money items: the field that holds their scheduled date, and who they are from.
SCHEDULED_FIELD = {"invoice": "due_date", "payout": "scheduled_date", "raise": "expected_date"}
_COUNTERPARTY_FIELD = {"invoice": "client", "payout": "source", "raise": "name"}
_ONE_TIME_ITEMS = (  # (input key, kind, required fields)
    ("invoices", "invoice", ("id", "client", "amount", "due_date", "status")),
    ("payouts", "payout", ("id", "source", "amount", "scheduled_date", "status")),
    ("raises", "raise", ("id", "name", "amount", "expected_date")),
)


# ---------------------------------------------------------------- helpers

def _money(value) -> Decimal:
    return Decimal(str(value)).quantize(CENTS, ROUND_HALF_UP)


def _d(value: str) -> date:
    return date.fromisoformat(value)


def add_months(first: date, n: int) -> date:
    """first + n months, keeping the original day (clamped, e.g. Jan 31 -> Feb 28)."""
    index = first.month - 1 + n
    year, month = first.year + index // 12, index % 12 + 1
    return date(year, month, min(first.day, calendar.monthrange(year, month)[1]))


def load_input(path: str):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def counterparty(item: dict, kind: str) -> str:
    """Who an invoice / payout / raise is from."""
    return item[_COUNTERPARTY_FIELD[kind]]


def expected_date(item: dict, kind: str) -> date:
    """The day we expect the money: expected_date if given, otherwise the scheduled date."""
    return _d(item.get("expected_date") or item[SCHEDULED_FIELD[kind]])


def _tax_rate(data: dict) -> Decimal:
    rate = Decimal(str(data.get("tax_set_aside_rate", 0)))
    if not ZERO <= rate <= 1:
        raise ValueError("tax_set_aside_rate must be between 0 and 1 (for example 0.25)")
    return rate


def validate_input(data: dict) -> None:
    for key in ("as_of", "starting_balance", "recurring_bills", "invoices"):
        if key not in data:
            raise ValueError(f"input is missing '{key}'")
    _d(data["as_of"])
    _money(data["starting_balance"])
    _money(data.get("tax_reserve_balance", 0))
    _tax_rate(data)
    for bill in data["recurring_bills"]:
        for key in ("id", "name", "amount", "frequency", "next_due"):
            if key not in bill:
                raise ValueError(f"bill {bill.get('id', '?')} is missing '{key}'")
        if bill["frequency"] not in FREQUENCIES:
            raise ValueError(f"bill {bill['id']}: unknown frequency '{bill['frequency']}'")
        if _money(bill["amount"]) <= 0:
            raise ValueError(f"bill {bill['id']}: amount must be positive")
        _d(bill["next_due"])
    for inc in data.get("recurring_income", []):
        for key in ("id", "client", "amount", "frequency", "next_date"):
            if key not in inc:
                raise ValueError(f"recurring income {inc.get('id', '?')} is missing '{key}'")
        if inc["frequency"] not in FREQUENCIES:
            raise ValueError(f"recurring income {inc['id']}: unknown frequency '{inc['frequency']}'")
        if _money(inc["amount"]) <= 0:
            raise ValueError(f"recurring income {inc['id']}: amount must be positive")
        _d(inc["next_date"])
    for key, kind, required in _ONE_TIME_ITEMS:
        for item in data.get(key, []):
            for field in required:
                if field not in item:
                    raise ValueError(f"{kind} {item.get('id', '?')} is missing '{field}'")
            if _money(item["amount"]) <= 0:
                raise ValueError(f"{kind} {item['id']}: amount must be positive")
            _d(item[SCHEDULED_FIELD[kind]])
            if item.get("expected_date"):
                _d(item["expected_date"])


# ---------------------------------------------------------------- forecast

def _schedule(first: date, freq: str, after: date, through: date, label: str, day_of_month=None):
    """Dates of one repeating item that fall in (after, through]."""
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
            d = add_months(first, n)
            if day_of_month is not None:
                d = d.replace(day=min(day_of_month, calendar.monthrange(d.year, d.month)[1]))
            if d > through:
                break
            if d > after:
                yield d
            n += 1
    else:
        raise ValueError(f"{label}: unknown frequency '{freq}'")


def _bill_dates(bill: dict, after: date, through: date):
    skip_months = {value[:7] for value in bill.get("skip_dates", ())}
    for day in _schedule(_d(bill["next_due"]), bill["frequency"], after, through,
                         f"bill {bill['id']}", bill.get("day_of_month")):
        if day.isoformat()[:7] not in skip_months:
            yield day


def _collect_events(data: dict, as_of: date, through: date):
    """Map each date to its money events (bills negative, money in positive)."""
    events: dict[date, list[dict]] = {}
    warnings: list[str] = []
    for bill in data["recurring_bills"]:
        for d in _bill_dates(bill, as_of, through):
            event = {"kind": "bill", "id": bill["id"], "name": bill["name"],
                     "amount": -_money(bill["amount"])}
            if bill.get("category"):
                event["category"] = bill["category"]
            events.setdefault(d, []).append(event)
    for inc in data.get("recurring_income", []):
        for d in _schedule(_d(inc["next_date"]), inc["frequency"], as_of, through,
                           f"recurring income {inc['id']}"):
            events.setdefault(d, []).append(
                {"kind": "retainer", "id": inc["id"], "name": inc["client"],
                 "amount": _money(inc["amount"])})
    for key, kind, _ in _ONE_TIME_ITEMS:
        for item in data.get(key, []):
            if item.get("status") in DONE_STATUSES:
                continue
            when, who = expected_date(item, kind), counterparty(item, kind)
            if when <= as_of:
                warnings.append(f"{kind} {item['id']} ({who}) is overdue (expected {when.isoformat()}); "
                                "not counted in the forecast")
            elif when <= through:
                events.setdefault(when, []).append(
                    {"kind": kind, "id": item["id"], "name": who, "amount": _money(item["amount"])})
    return events, warnings


def forecast(data: dict, horizon_days: int = HORIZON_DAYS) -> dict:
    """Day-by-day balance for `horizon_days` days after `as_of`.

    starting_balance is the balance at the end of as_of (anything due that day is
    assumed to be already in it). Day 1 is as_of + 1 day.

    Tax set-aside (optional): each day, `tax_set_aside_rate` of earnings (invoices,
    retainers, payouts) is added to a tax reserve; paying a bill with category "tax"
    draws the reserve down (never below 0). `safe_to_spend` = balance - tax reserve.
    The reserve is already part of the balance: it is a label on money, not extra money.
    """
    validate_input(data)
    as_of = _d(data["as_of"])
    through = as_of + timedelta(days=horizon_days)
    events, warnings = _collect_events(data, as_of, through)

    rate = _tax_rate(data)
    start = _money(data["starting_balance"])
    balance = start
    reserve = _money(data.get("tax_reserve_balance", 0))
    daily = []
    lowest, lowest_date, first_negative = None, None, None
    lowest_safe, lowest_safe_date = None, None
    for i in range(1, horizon_days + 1):
        day = as_of + timedelta(days=i)
        todays = events.get(day, [])
        change = sum((e["amount"] for e in todays), ZERO)
        balance += change

        earned = sum((e["amount"] for e in todays if e["kind"] in INCOME_KINDS), ZERO)
        tax_paid = sum((-e["amount"] for e in todays if e.get("category") == "tax"), ZERO)
        reserve = max(ZERO, reserve + (earned * rate).quantize(CENTS, ROUND_HALF_UP) - tax_paid)
        safe = balance - reserve

        daily.append({
            "date": day.isoformat(),
            "balance": float(balance),
            "change": float(change),
            "tax_reserve": float(reserve),
            "safe_to_spend": float(safe),
            "events": [{**e, "amount": float(e["amount"])} for e in todays],
        })
        if lowest is None or balance < lowest:  # strict <, so ties keep the earliest date
            lowest, lowest_date = balance, day
        if lowest_safe is None or safe < lowest_safe:
            lowest_safe, lowest_safe_date = safe, day
        if balance < 0 and first_negative is None:
            first_negative = day

    return {
        "account_id": data.get("account_id"),
        "currency": data.get("currency", "USD"),
        "as_of": as_of.isoformat(),
        "horizon_days": horizon_days,
        "starting_balance": float(start),
        "tax_set_aside_rate": float(rate),
        "daily": daily,
        "ending_balance": float(balance),
        "ending_tax_reserve": float(reserve),
        "ending_safe_to_spend": float(balance - reserve),
        "lowest_balance": float(lowest),
        "lowest_date": lowest_date.isoformat(),
        "goes_below_zero": lowest < 0,
        "first_negative_date": first_negative.isoformat() if first_negative else None,
        "lowest_safe_to_spend": float(lowest_safe),
        "lowest_safe_to_spend_date": lowest_safe_date.isoformat(),
        "warnings": warnings,
    }


def forecast_batch(accounts: list, horizon_days: int = HORIZON_DAYS) -> list:
    """Forecast many accounts. One bad account never stops the others:
    it comes back as {"account_id", "index", "error"} in its place."""
    results = []
    for i, account in enumerate(accounts):
        try:
            results.append(forecast(account, horizon_days))
        except (ValueError, KeyError, TypeError, ArithmeticError, AttributeError) as err:
            acct_id = account.get("account_id") if isinstance(account, dict) else None
            results.append({"account_id": acct_id, "index": i, "error": str(err)})
    return results


# ---------------------------------------------------------------- CLI

def _usd(x: float) -> str:
    return f"-${abs(x):,.2f}" if x < 0 else f"${x:,.2f}"


def format_summary(result: dict) -> str:
    who = f" for {result['account_id']}" if result.get("account_id") else ""
    lines = [f"Forecast{who}: {result['horizon_days']} days after {result['as_of']}, "
             f"starting balance {_usd(result['starting_balance'])} ({result['currency']})"]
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
    if result["tax_set_aside_rate"] > 0 or result["ending_tax_reserve"] > 0:
        lines.append(f"Tax reserve:     {_usd(result['ending_tax_reserve'])} by the end "
                     f"(set aside {result['tax_set_aside_rate']:.0%} of earnings)")
        lines.append(f"Safe to spend:   lowest {_usd(result['lowest_safe_to_spend'])} on "
                     f"{result['lowest_safe_to_spend_date']}, ending {_usd(result['ending_safe_to_spend'])}")
    if "vs_baseline" in result:
        v = result["vs_baseline"]
        lines.append(f"Vs baseline: lowest balance {v['lowest_balance_change']:+,.2f}, "
                     f"ending balance {v['ending_balance_change']:+,.2f}")
    for w in result["warnings"]:
        lines.append(f"Warning: {w}")
    return "\n".join(lines)


def format_batch_summary(results: list) -> str:
    width = max([len("account")] + [len(str(r.get("account_id") or "#" + str(r.get("index"))))
                                      for r in results]) + 2
    lines = [f"{'account':<{width}}{'lowest':>12}  {'date':<11}{'below zero':<11}"]
    for r in results:
        if "error" in r:
            name = str(r["account_id"] or "#" + str(r["index"]))
            lines.append(f"{name:<{width}}ERROR: {r['error']}")
        else:
            lines.append(f"{str(r['account_id']):<{width}}{_usd(r['lowest_balance']):>12}  "
                         f"{r['lowest_date']:<11}{'YES' if r['goes_below_zero'] else 'no':<11}")
    return "\n".join(lines)


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(prog="python -m forecast", description="Operating cash forecast")
    parser.add_argument("input", help="input JSON: one account, or a list of accounts for a batch")
    parser.add_argument("--scenario", help="path to a JSON file holding one scenario change")
    parser.add_argument("--runway", action="store_true",
                        help="show months of runway and the cash-out date instead of the 30-day forecast")
    parser.add_argument("--json", action="store_true", help="print the full result as JSON")
    args = parser.parse_args(argv)

    data = load_input(args.input)
    if isinstance(data, list):
        results = forecast_batch(data)
        print(json.dumps(results, indent=2) if args.json else format_batch_summary(results))
        return
    change = None
    if args.scenario:
        with open(args.scenario, encoding="utf-8") as f:
            change = json.load(f)

    if args.runway:
        from .runway import (calculate_runway, format_runway, format_scenario_runway,
                             scenario_runway)
        if change:
            report = scenario_runway(data, change)
            print(json.dumps(report, indent=2) if args.json else format_scenario_runway(report))
        else:
            report = calculate_runway(data)
            print(json.dumps(report, indent=2) if args.json else format_runway(report))
        return

    if change:
        from .scenarios import forecast_with_scenario
        result = forecast_with_scenario(data, change)
    else:
        result = forecast(data)
    print(json.dumps(result, indent=2) if args.json else format_summary(result))
