"""Infer monthly bills from repeated, fixed-amount expenses."""

import re
from collections import defaultdict
from statistics import median_low

from ..forecast.engine import add_months


def infer_monthly_bills(transactions, as_of, *, invoice_payments, known_outflows):
    """Return engine bill rules for recent series with three monthly payments.

    Known outflows are (counterparty ID, date) pairs. A known outflow for
    the same counterparty takes precedence for its calendar month.
    """
    groups = defaultdict(list)
    for row in transactions:
        memo = " ".join(row["description"].casefold().split())
        if (row["status"] != "completed" or row["amount"] >= 0
                or row["transaction_id"] in invoice_payments
                or re.search(r"\b(transfer|owner draw|tax payment)\b", memo)):
            continue
        key = (row["account_id"], row["counterparty_id"], memo, row["amount"])
        groups[key].append(row)

    bills = []
    for (_, party, memo, amount), rows in groups.items():
        recent = sorted(rows, key=lambda row: row["day"])[-3:]
        if len(recent) < 3:
            continue
        dates = [row["day"] for row in recent]
        months = [day.year * 12 + day.month for day in dates]
        days = [day.day for day in dates]
        if months != list(range(months[0], months[0] + 3)) or max(days) - min(days) > 3:
            continue
        if months[-1] < as_of.year * 12 + as_of.month - 1:
            continue

        # Use the observed median day, retaining the original anchor after February.
        anchor = next(day for day in dates if day.day == median_low(days))
        offset = as_of.year * 12 + as_of.month - (anchor.year * 12 + anchor.month)
        next_due = add_months(anchor, offset)
        if next_due <= as_of or (dates[-1].year, dates[-1].month) == (as_of.year, as_of.month):
            offset += 1
            next_due = add_months(anchor, offset)

        skip_dates = []
        for known_party, known_date in known_outflows:
            month_offset = known_date.year * 12 + known_date.month - (anchor.year * 12 + anchor.month)
            if known_party == party and month_offset >= offset:
                skip_dates.append(add_months(anchor, month_offset).isoformat())
        bills.append(dict(
            id=f"recurring-{recent[-1]['transaction_id']}",
            name=recent[-1]["counterparty_name"], amount=-amount,
            frequency="monthly", next_due=next_due.isoformat(),
            day_of_month=anchor.day, skip_dates=sorted(set(skip_dates)),
        ))
    return bills
