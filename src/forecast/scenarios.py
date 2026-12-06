"""Apply one ScenarioChange to an account's data and re-run the forecast.

A ScenarioChange is a dict with a `type` plus the fields that type needs. Anything that
converts to a dict also works (a Pydantic model, a dataclass, a namedtuple), so this does
not depend on how the shared schema defines the class.

    {"type": "late_payout",    "source": "Payments processor", "days": 7}   # or "payout_id"; neither = all payouts
    {"type": "volume_change",  "factor": 0.8, "applies_to": "payouts"}       # all | payouts | invoices | retainers
    {"type": "delayed_raise",  "days": 90}                                   # or "raise_id"; neither = all raises

Also supported: delay_invoice, cancel_invoice, delay_client, lose_client, scale_income
(same as volume_change on everything), delay_bill, cancel_bill, add_expense, add_income.
"""
from __future__ import annotations

import copy
import dataclasses
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

from .engine import CENTS, DONE_STATUSES, _d, _money, expected_date, forecast

SCENARIO_TYPES = (
    "late_payout",     # {"type", "days", "payout_id"? | "source"?}  payouts arrive `days` later
    "volume_change",   # {"type", "factor", "applies_to"?}           expected income x factor
    "delayed_raise",   # {"type", "days", "raise_id"?}               a raise (funding) arrives `days` later
    "delay_invoice",   # {"type", "invoice_id", "days"}              client pays `days` later
    "cancel_invoice",  # {"type", "invoice_id"}                      invoice is never paid
    "delay_client",    # {"type", "client", "days"}                  a client's invoices and retainer arrive later
    "lose_client",     # {"type", "client"}                          a client's invoices and retainer disappear
    "scale_income",    # {"type", "factor"}                          same as volume_change on everything
    "delay_bill",      # {"type", "bill_id", "days"}                 bill (and its schedule) moves `days` later
    "cancel_bill",     # {"type", "bill_id"}                         bill goes away
    "add_expense",     # {"type", "amount", "date", "name"?}         one-time cost
    "add_income",      # {"type", "amount", "date", "name"?}         one-time money in
)

_VOLUME_TARGETS = {
    "all": ("invoices", "payouts", "recurring_income"),
    "invoices": ("invoices",),
    "payouts": ("payouts",),
    "retainers": ("recurring_income",),
}


def as_change(change) -> dict:
    """Turn a ScenarioChange (dict, Pydantic model, dataclass, namedtuple) into a plain dict."""
    if isinstance(change, dict):
        out = dict(change)
    elif dataclasses.is_dataclass(change) and not isinstance(change, type):
        out = dataclasses.asdict(change)
    else:
        for name in ("model_dump", "dict", "_asdict"):  # Pydantic v2, Pydantic v1, namedtuple
            method = getattr(change, name, None)
            if callable(method):
                out = dict(method())
                break
        else:
            raise TypeError(f"cannot read a scenario change from {type(change).__name__}")
    out["type"] = getattr(out.get("type"), "value", out.get("type"))  # allow an Enum
    return out


# ---------------------------------------------------------------- helpers

def _find(items: list[dict], item_id: str, label: str) -> dict:
    for item in items:
        if item["id"] == item_id:
            return item
    known = ", ".join(i["id"] for i in items)
    raise ValueError(f"no {label} with id '{item_id}' (known: {known})")


def _days(change: dict) -> int:
    try:
        return int(change["days"])
    except (KeyError, TypeError, ValueError):
        raise ValueError(f"scenario '{change.get('type')}' needs a whole number of days") from None


def _shift(item: dict, kind: str, days: int) -> None:
    """Move when we expect the money. Writes expected_date; the scheduled date stays visible."""
    item["expected_date"] = (expected_date(item, kind) + timedelta(days=days)).isoformat()


def _open(items: list[dict]) -> list[dict]:
    return [i for i in items if i.get("status") not in DONE_STATUSES]


def _client_items(out: dict, client: str):
    invoices = [i for i in out["invoices"] if i["client"] == client]
    retainers = [r for r in out.get("recurring_income", []) if r["client"] == client]
    if not invoices and not retainers:
        known = sorted({i["client"] for i in out["invoices"]}
                       | {r["client"] for r in out.get("recurring_income", [])})
        raise ValueError(f"no client named '{client}' (known: {', '.join(known)})")
    return invoices, retainers


# ---------------------------------------------------------------- one handler per type

def _late_payout(out: dict, c: dict) -> None:
    days, payouts = _days(c), out.get("payouts", [])
    if c.get("payout_id"):
        targets = [_find(payouts, c["payout_id"], "payout")]
    elif c.get("source"):
        targets = [p for p in payouts if p["source"] == c["source"]]
        if not targets:
            known = ", ".join(sorted({p["source"] for p in payouts})) or "none"
            raise ValueError(f"no payouts from '{c['source']}' (known sources: {known})")
    else:
        targets = payouts
        if not targets:
            raise ValueError("no payouts to delay")
    for payout in _open(targets):
        _shift(payout, "payout", days)


def _volume_change(out: dict, c: dict) -> None:
    factor = Decimal(str(c["factor"]))
    if factor < 0:
        raise ValueError("volume_change factor cannot be negative")
    applies_to = c.get("applies_to", "all")
    if applies_to not in _VOLUME_TARGETS:
        raise ValueError(f"unknown applies_to '{applies_to}' (use one of: {', '.join(_VOLUME_TARGETS)})")
    for key in _VOLUME_TARGETS[applies_to]:
        for item in out.get(key, []):
            item["amount"] = float((_money(item["amount"]) * factor).quantize(CENTS, ROUND_HALF_UP))


def _delayed_raise(out: dict, c: dict) -> None:
    days, raises = _days(c), out.get("raises", [])
    if c.get("raise_id"):
        targets = [_find(raises, c["raise_id"], "raise")]
    else:
        targets = raises
        if not targets:
            raise ValueError("no raises to delay")
    for item in _open(targets):
        _shift(item, "raise", days)


def _delay_invoice(out: dict, c: dict) -> None:
    _shift(_find(out["invoices"], c["invoice_id"], "invoice"), "invoice", _days(c))


def _cancel_invoice(out: dict, c: dict) -> None:
    out["invoices"].remove(_find(out["invoices"], c["invoice_id"], "invoice"))


def _delay_client(out: dict, c: dict) -> None:
    invoices, retainers = _client_items(out, c["client"])
    days = _days(c)
    for inv in invoices:
        _shift(inv, "invoice", days)
    for ret in retainers:
        ret["next_date"] = (_d(ret["next_date"]) + timedelta(days=days)).isoformat()


def _lose_client(out: dict, c: dict) -> None:
    _client_items(out, c["client"])  # raises if unknown
    out["invoices"] = [i for i in out["invoices"] if i["client"] != c["client"]]
    out["recurring_income"] = [r for r in out.get("recurring_income", []) if r["client"] != c["client"]]


def _scale_income(out: dict, c: dict) -> None:
    _volume_change(out, {"factor": c["factor"], "applies_to": "all"})


def _delay_bill(out: dict, c: dict) -> None:
    bill = _find(out["recurring_bills"], c["bill_id"], "bill")
    bill["next_due"] = (_d(bill["next_due"]) + timedelta(days=_days(c))).isoformat()
    bill.pop("day_of_month", None)


def _cancel_bill(out: dict, c: dict) -> None:
    out["recurring_bills"].remove(_find(out["recurring_bills"], c["bill_id"], "bill"))


def _add_expense(out: dict, c: dict) -> None:
    out["recurring_bills"].append({
        "id": "scenario-expense", "name": c.get("name", "One-time expense"),
        "amount": c["amount"], "frequency": "one_time", "next_due": c["date"]})


def _add_income(out: dict, c: dict) -> None:
    out["invoices"].append({
        "id": "scenario-income", "client": c.get("name", "One-time income"),
        "amount": c["amount"], "due_date": c["date"], "status": "unpaid"})


_HANDLERS = {
    "late_payout": _late_payout, "volume_change": _volume_change, "delayed_raise": _delayed_raise,
    "delay_invoice": _delay_invoice, "cancel_invoice": _cancel_invoice,
    "delay_client": _delay_client, "lose_client": _lose_client, "scale_income": _scale_income,
    "delay_bill": _delay_bill, "cancel_bill": _cancel_bill,
    "add_expense": _add_expense, "add_income": _add_income,
}


# ---------------------------------------------------------------- public API

def apply_scenario(data: dict, change) -> dict:
    """Return a modified copy of `data` with one change applied. Original is untouched."""
    change = as_change(change)
    handler = _HANDLERS.get(change.get("type"))
    if handler is None:
        raise ValueError(f"unknown scenario type '{change.get('type')}' "
                         f"(use one of: {', '.join(SCENARIO_TYPES)})")
    out = copy.deepcopy(data)
    try:
        handler(out, change)
    except KeyError as missing:
        raise ValueError(f"scenario '{change['type']}' is missing {missing}") from None
    return out


def forecast_with_scenario(data: dict, change, horizon_days: int = 30) -> dict:
    """Re-run the forecast with one change and compare it with the baseline."""
    change = as_change(change)
    base = forecast(data, horizon_days)
    result = forecast(apply_scenario(data, change), horizon_days)
    result["scenario"] = change
    result["vs_baseline"] = {
        "lowest_balance_change": round(result["lowest_balance"] - base["lowest_balance"], 2),
        "ending_balance_change": round(result["ending_balance"] - base["ending_balance"], 2),
        "lowest_safe_to_spend_change": round(
            result["lowest_safe_to_spend"] - base["lowest_safe_to_spend"], 2),
        "goes_below_zero_before": base["goes_below_zero"],
        "goes_below_zero_after": result["goes_below_zero"],
    }
    return result
