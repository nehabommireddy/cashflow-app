"""Predict which unpaid invoices and payouts will arrive late, and by how many days.

A simple, explainable rule, not a black box. For each unpaid invoice or payout:

1. Look at how late that same client (invoices) or source (payouts) has paid before.
2. If there are at least `min_history` past payments, use them (basis "counterparty").
   Otherwise fall back to everyone of the same kind (basis "kind_average"). With too little
   history overall, predict nothing (basis "none") and assume the scheduled date.
3. predicted_days_late = the upper median of past delays, floored at 0 (paying early never
   moves a date earlier). p_late = the share of past payments more than `grace_days` late.
4. An item that is already late is predicted only from history that was at least that late.
   If nothing in the history was that late, no date is predicted and a note says why.

History comes from `payment_history` entries ({"kind", "counterparty", "due_date",
"paid_date"}) plus any invoice or payout in the data that is paid and has a `paid_date`.

predict_late() only returns predictions. apply_predictions() writes them into
`expected_date` on a copy of the data, never overriding a date a person set by hand, so
the engine and scenarios can use them.
"""
from __future__ import annotations

import copy
from datetime import timedelta
from statistics import median_high

from .engine import DONE_STATUSES, SCHEDULED_FIELD, _d, _money, counterparty

DEFAULT_GRACE_DAYS = 3
DEFAULT_MIN_HISTORY = 3
RISK_THRESHOLD = 0.5
_KEYS = (("invoices", "invoice"), ("payouts", "payout"))


def history_records(data: dict) -> list[dict]:
    """Past payments as {"kind", "counterparty", "days_late"} (negative = paid early)."""
    records = []

    def add(kind, who, scheduled, paid, label):
        try:
            days = (_d(paid) - _d(scheduled)).days
        except ValueError as err:
            raise ValueError(f"payment history {label}: {err}") from None
        records.append({"kind": kind, "counterparty": who, "days_late": days})

    for i, h in enumerate(data.get("payment_history", [])):
        for field in ("counterparty", "due_date", "paid_date"):
            if field not in h:
                raise ValueError(f"payment_history[{i}] is missing '{field}'")
        kind = h.get("kind", "invoice")
        if kind not in ("invoice", "payout"):
            raise ValueError(f"payment_history[{i}]: kind must be 'invoice' or 'payout'")
        add(kind, h["counterparty"], h["due_date"], h["paid_date"], f"[{i}]")
    for key, kind in _KEYS:
        for item in data.get(key, []):
            if item.get("status") in DONE_STATUSES and item.get("paid_date"):
                add(kind, counterparty(item, kind), item[SCHEDULED_FIELD[kind]], item["paid_date"],
                    item["id"])
    return records


def predict_late(data: dict, grace_days: int = DEFAULT_GRACE_DAYS,
                 min_history: int = DEFAULT_MIN_HISTORY,
                 risk_threshold: float = RISK_THRESHOLD) -> list[dict]:
    """One prediction per unpaid invoice and payout."""
    as_of = _d(data["as_of"])
    records = history_records(data)
    predictions = []
    for key, kind in _KEYS:
        for item in data.get(key, []):
            if item.get("status") in DONE_STATUSES:
                continue
            who = counterparty(item, kind)
            own = [r["days_late"] for r in records if r["kind"] == kind and r["counterparty"] == who]
            same_kind = [r["days_late"] for r in records if r["kind"] == kind]
            if len(own) >= min_history:
                delays, basis = own, "counterparty"
            elif len(same_kind) >= min_history:
                delays, basis = same_kind, "kind_average"
            else:
                delays, basis = [], "none"
            predictions.append(_predict_one(item, kind, who, delays, basis, as_of,
                                            grace_days, risk_threshold))
    return predictions


def _predict_one(item, kind, who, delays, basis, as_of, grace_days, risk_threshold) -> dict:
    scheduled = _d(item[SCHEDULED_FIELD[kind]])
    overdue = scheduled <= as_of
    days_overdue = max(0, (as_of - scheduled).days)
    entry = {
        "id": item["id"], "kind": kind, "counterparty": who,
        "amount": float(_money(item["amount"])),
        "scheduled_date": scheduled.isoformat(), "days_overdue": days_overdue,
        "predicted_days_late": 0, "predicted_date": scheduled.isoformat(),
        "p_late": None, "likely_late": False,
        "basis": basis, "n_history": len(delays), "note": None,
    }
    if not delays:
        if overdue:
            entry.update(predicted_days_late=None, predicted_date=None,
                         note="overdue and no payment history; no date predicted")
        else:
            entry["note"] = "no payment history; assuming the scheduled date"
        return entry

    entry["p_late"] = round(sum(1 for d in delays if d > grace_days) / len(delays), 2)
    entry["likely_late"] = entry["p_late"] >= risk_threshold
    pool = [max(0, d) for d in delays]
    if overdue:  # only past payments that were at least this late
        pool = [d for d in pool if d > days_overdue]
    if pool:
        days = median_high(pool)
        entry["predicted_days_late"] = days
        entry["predicted_date"] = (scheduled + timedelta(days=days)).isoformat()
    else:
        entry.update(predicted_days_late=None, predicted_date=None,
                     note="later than anything in its payment history; no date predicted")
    return entry


def apply_predictions(data: dict, predictions: list[dict], min_days_late: int = 1) -> dict:
    """Copy of `data` with predicted dates written to expected_date.

    Skips items that already have an expected_date (someone set it), items with no
    predicted date, and items predicted fewer than `min_days_late` days late.
    """
    out = copy.deepcopy(data)
    by_item = {(p["kind"], p["id"]): p for p in predictions}
    for key, kind in _KEYS:
        for item in out.get(key, []):
            p = by_item.get((kind, item["id"]))
            if not p or p["predicted_date"] is None or item.get("expected_date"):
                continue
            if p["predicted_days_late"] is not None and p["predicted_days_late"] >= min_days_late:
                item["expected_date"] = p["predicted_date"]
    return out
