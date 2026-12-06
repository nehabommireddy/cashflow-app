"""Build the two demo datasets for Larkfield Pay (all figures are synthetic).

    python3 data/demo/generate.py

Rewrites data/demo/normal/* and data/demo/danger/* from the constants below. Nothing here
uses the clock or unseeded randomness, so every run writes byte-identical files. After
changing a number, run data/demo/verify.py to confirm the demo story still holds.

Both datasets are the same company on the same day, in two situations:

    normal  cash in the bank, usage fees creeping up gently, payouts arriving as usual
    danger  less cash, a large payout held by the processor, usage fees climbing fast
"""
from __future__ import annotations

import calendar
import json
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent

AS_OF = date(2026, 12, 5)
HORIZON_MONTHS = 24            # the runway looks this far ahead, so payouts and fees are listed this far
COMPANY = "Larkfield Pay"
ACCOUNT_ID = "acct_operating"
PROCESSOR = "Northgate Payments"       # primary processor: weekly payouts, usually 3 to 5 days late
SECOND_SOURCE = "Quillon Bank Transfers"  # bank-transfer partner: biweekly payouts, on time

SUGGESTED_QUESTIONS = [
    "What if our processor pays 30 days late?",
    "What if payment volume drops 20%?",
    "What if we close a $400k bridge round on Feb 1?",
]

# ------------------------------------------------------------------ shared by both datasets

# Fixed costs: (id, name, amount, frequency, first due date after AS_OF)
FIXED_BILLS = [
    ("payroll", "Payroll", 64817.42, "biweekly", date(2026, 12, 11)),
    ("benefits", "Health benefits", 11264.80, "monthly", date(2026, 12, 28)),
    ("office-lease", "Office lease", 9450.00, "monthly", date(2027, 1, 1)),
    ("bank-program", "Sponsor bank program fee", 12500.00, "monthly", date(2026, 12, 8)),
    ("insurance", "Cyber and E&O insurance", 3186.50, "monthly", date(2026, 12, 15)),
    ("audit-2027", "Annual PCI and SOC 2 audit", 24750.00, "one_time", date(2027, 2, 10)),
    ("audit-2028", "Annual PCI and SOC 2 audit", 25500.00, "one_time", date(2028, 2, 10)),
]

# Usage-based vendors: (id prefix, bill name, day of month the bill lands)
USAGE_VENDORS = [
    ("kyc", "Idenza Verify identity checks", 10),
    ("cloud", "Cumulon Cloud hosting", 18),
    ("fraud", "Wardline fraud screening", 22),
]

# Primary processor: weekly, scheduled on Tuesdays.
PROCESSOR_LAST_PAID = date(2026, 12, 1)   # last weekly payout already in the bank
PROCESSOR_HISTORY_WEEKS = 52
PROCESSOR_LEVEL = 26480.00                # size of a weekly payout around AS_OF
PROCESSOR_PAST_GROWTH = 0.0115            # per week over the past year (volume roughly x1.8)
PROCESSOR_FUTURE_GROWTH = 0.0050          # per week going forward (modest)
PROCESSOR_DAYS_LATE = [4, 3, 5, 4, 4, 3, 5, 4, 2, 4, 5, 3, 4]  # repeating pattern, median 4

# Second source: biweekly, scheduled on Mondays, paid on the day (now and then a day after).
SECOND_LAST_PAID = date(2026, 11, 30)
SECOND_HISTORY_PAYOUTS = 26
SECOND_LEVEL = 9340.00
SECOND_PAST_GROWTH = 0.0180               # per payout (two weeks)
SECOND_FUTURE_GROWTH = 0.0090
SECOND_DAYS_LATE = [0, 0, 0, 1, 0, 0, 0, 0, 0, 1, 0]

# The processor's quarterly reserve release. Paid as usual in "normal"; held in "danger".
RESERVE_ID = "po-ng-reserve-2026q3"
RESERVE_SCHEDULED = date(2026, 11, 27)
RESERVE_AMOUNT = 87912.46
RESERVE_PAID_NORMAL = date(2026, 11, 30)
RESERVE_EXPECTED_DANGER = date(2027, 1, 15)   # set by hand: the date the processor gave

# A few B2B invoices for integration work (same in both datasets).
INVOICES = [
    {"id": "inv-1041", "client": "Orrin & Vale Logistics", "amount": 7500.00,
     "due_date": "2026-09-30", "status": "paid", "paid_date": "2026-09-30"},
    {"id": "inv-1047", "client": "Pellham Dry Goods", "amount": 4850.00,
     "due_date": "2026-10-30", "status": "paid", "paid_date": "2026-11-02"},
    {"id": "inv-1052", "client": "Orrin & Vale Logistics", "amount": 6200.00,
     "due_date": "2026-11-20", "status": "paid", "paid_date": "2026-11-20"},
    {"id": "inv-1056", "client": "Pellham Dry Goods", "amount": 5400.00,
     "due_date": "2026-12-18", "status": "unpaid"},
    {"id": "inv-1058", "client": "Orrin & Vale Logistics", "amount": 8250.00,
     "due_date": "2027-01-15", "status": "unpaid"},
]

# ------------------------------------------------------------------ what differs

SITUATIONS = {
    "normal": {
        "description": "Steady growth, payouts on schedule.",
        "operating_balance": 1238614.93,
        "customer_funds_balance": 4186352.40,
        "reserve_held": False,
        # vendor id -> (first monthly bill, growth per month)
        "usage": {"kyc": (16240.35, 0.015), "cloud": (11862.19, 0.012), "fraud": (6418.77, 0.010)},
    },
    "danger": {
        "description": "A held payout and rising vendor fees.",
        "operating_balance": 349206.18,
        "customer_funds_balance": 4186352.40,
        "reserve_held": True,
        "usage": {"kyc": (23874.61, 0.075), "cloud": (14629.08, 0.045), "fraud": (8312.54, 0.055)},
    },
}


# ------------------------------------------------------------------ helpers

def add_months(first: date, n: int) -> date:
    index = first.month - 1 + n
    year, month = first.year + index // 12, index % 12 + 1
    return date(year, month, min(first.day, calendar.monthrange(year, month)[1]))


def wobble(key: int, spread: float) -> float:
    """A repeatable factor in [1 - spread, 1 + spread] so amounts are not a smooth curve."""
    x = (key * 2654435761) % 2**32
    x ^= x >> 15
    x = (x * 2246822519) % 2**32
    x ^= x >> 13
    return 1 + spread * (x / 2**32 * 2 - 1)


def cents(x: float) -> float:
    return round(x + 1e-9, 2)


# ------------------------------------------------------------------ builders

def build_bills(situation: dict) -> list[dict]:
    bills = [{"id": bill_id, "name": name, "amount": amount, "frequency": frequency,
              "next_due": first.isoformat(), "category": "fixed"}
             for bill_id, name, amount, frequency, first in FIXED_BILLS]
    for n in range(HORIZON_MONTHS):
        for vendor_number, (prefix, name, day) in enumerate(USAGE_VENDORS):
            first_amount, growth = situation["usage"][prefix]
            due = add_months(date(2026, 12, day), n)
            amount = first_amount * (1 + growth) ** n * wobble(1000 * (vendor_number + 1) + n, 0.012)
            bills.append({"id": f"{prefix}-{due:%Y-%m}", "name": name, "amount": cents(amount),
                          "frequency": "one_time", "next_due": due.isoformat(), "category": "usage"})
    return bills


def _stream(source, prefix, last_paid, step_days, history_count, level, past_growth,
            future_growth, days_late, key_base):
    """Received payouts up to `last_paid`, then scheduled ones to the end of the horizon."""
    step = timedelta(days=step_days)
    payouts = []
    for back in range(history_count - 1, -1, -1):
        scheduled = last_paid - back * step
        amount = level / (1 + past_growth) ** back * wobble(key_base + back, 0.045)
        late = days_late[back % len(days_late)]
        payouts.append({"id": f"{prefix}-{scheduled:%Y%m%d}", "source": source, "amount": cents(amount),
                        "scheduled_date": scheduled.isoformat(), "status": "received",
                        "paid_date": (scheduled + timedelta(days=late)).isoformat()})
    end, n, scheduled = add_months(AS_OF, HORIZON_MONTHS), 1, last_paid + step
    while scheduled <= end:
        amount = level * (1 + future_growth) ** n * wobble(key_base + 500 + n, 0.03)
        payouts.append({"id": f"{prefix}-{scheduled:%Y%m%d}", "source": source, "amount": cents(amount),
                        "scheduled_date": scheduled.isoformat(), "status": "scheduled"})
        n, scheduled = n + 1, scheduled + step
    return payouts


def build_payouts(situation: dict) -> list[dict]:
    processor = _stream(PROCESSOR, "po-ng", PROCESSOR_LAST_PAID, 7, PROCESSOR_HISTORY_WEEKS,
                        PROCESSOR_LEVEL, PROCESSOR_PAST_GROWTH, PROCESSOR_FUTURE_GROWTH,
                        PROCESSOR_DAYS_LATE, 10000)
    second = _stream(SECOND_SOURCE, "po-qb", SECOND_LAST_PAID, 14, SECOND_HISTORY_PAYOUTS,
                     SECOND_LEVEL, SECOND_PAST_GROWTH, SECOND_FUTURE_GROWTH,
                     SECOND_DAYS_LATE, 20000)
    reserve = {"id": RESERVE_ID, "source": PROCESSOR, "amount": RESERVE_AMOUNT,
               "scheduled_date": RESERVE_SCHEDULED.isoformat()}
    if situation["reserve_held"]:
        reserve.update(status="pending", expected_date=RESERVE_EXPECTED_DANGER.isoformat(),
                       note="Quarterly reserve release, held by the processor for review. "
                            "Expected date set by hand.")
    else:
        reserve.update(status="received", paid_date=RESERVE_PAID_NORMAL.isoformat(),
                       note="Quarterly reserve release.")
    payouts = processor + second + [reserve]
    payouts.sort(key=lambda p: (p["scheduled_date"], p["id"]))
    return payouts


def build_engine_input(dataset_id: str) -> dict:
    situation = SITUATIONS[dataset_id]
    return {
        "account_id": ACCOUNT_ID,
        "currency": "USD",
        "as_of": AS_OF.isoformat(),
        "starting_balance": situation["operating_balance"],
        "recurring_bills": build_bills(situation),
        "invoices": [dict(invoice) for invoice in INVOICES],
        "payouts": build_payouts(situation),
    }


def build_company(dataset_id: str) -> dict:
    situation = SITUATIONS[dataset_id]
    return {
        "id": dataset_id,
        "name": COMPANY,
        "description": situation["description"],
        "as_of": AS_OF.isoformat(),
        "primary_processor": PROCESSOR,
        "suggested_questions": list(SUGGESTED_QUESTIONS),
        "accounts": [
            {"account_id": ACCOUNT_ID, "account_name": "Operating", "type": "operating",
             "balance": situation["operating_balance"], "currency": "USD"},
            {"account_id": "acct_fbo", "account_name": "Customer funds (FBO)", "type": "customer_funds",
             "balance": situation["customer_funds_balance"], "currency": "USD"},
        ],
    }


def render_all() -> dict[str, str]:
    """Every generated file as {path relative to data/demo: file text}."""
    files = {}
    for dataset_id in SITUATIONS:
        for name, content in (("engine_input.json", build_engine_input(dataset_id)),
                              ("company.json", build_company(dataset_id))):
            files[f"{dataset_id}/{name}"] = json.dumps(content, indent=2) + "\n"
    return files


def main() -> None:
    for relative, text in render_all().items():
        path = HERE / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        print(f"wrote data/demo/{relative}")


if __name__ == "__main__":
    main()
