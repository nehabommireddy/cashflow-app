"""Write the danger dataset as three CSV files for the upload flow.

    python data/demo/make_csv.py

Reads data/demo/danger/ and writes accounts.csv, transactions.csv and invoices.csv to
data/demo/csv/ (to pick in a file dialog) and web/public/sample-files/ (for the "Use
sample files" button). Every amount and date is copied from the dataset; nothing is
recomputed. Upcoming payouts and dated bills become scheduled transactions, because the
upload path only counts money in that is already scheduled or invoiced.
"""
from __future__ import annotations

import csv
import json
import re
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "danger"
TARGETS = [HERE / "csv", HERE.parents[1] / "web" / "public" / "sample-files"]
HISTORY_MONTHS = 6          # completed monthly bills written before as_of
PAYOUT_HISTORY_DAYS = 92    # received payouts written before as_of
HORIZON_DAYS = 750          # scheduled rows written after as_of

ACCOUNT_COLUMNS = ["account_id", "account_name", "balance", "currency", "balance_datetime"]
TXN_COLUMNS = ["transaction_id", "account_id", "counterparty_id", "counterparty_name", "status",
               "transaction_datetime", "scheduled_datetime", "amount", "currency", "description"]
INVOICE_COLUMNS = ["invoice_id", "account_id", "counterparty_id", "counterparty_name", "direction",
                   "issue_date", "due_date", "amount", "currency", "description"]

# Movements on the customer funds account. The forecast never reads them.
FBO_MOVES = [
    ("2026-11-30", 212480.15, "Customer deposits, daily settlement"),
    ("2026-12-01", -198304.77, "Customer withdrawals, daily settlement"),
    ("2026-12-02", 187119.02, "Customer deposits, daily settlement"),
    ("2026-12-03", -176542.61, "Customer withdrawals, daily settlement"),
    ("2026-12-04", 203871.94, "Customer deposits, daily settlement"),
]


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def money(amount: float) -> str:
    return f"{amount:.2f}"


def months_back(d: date, n: int) -> date:
    index = d.year * 12 + d.month - 1 - n
    return date(index // 12, index % 12 + 1, d.day)


def build() -> dict[str, tuple[list[str], list[dict]]]:
    data = json.loads((SOURCE / "engine_input.json").read_text(encoding="utf-8"))
    company = json.loads((SOURCE / "company.json").read_text(encoding="utf-8"))
    as_of = date.fromisoformat(data["as_of"])
    end = as_of + timedelta(days=HORIZON_DAYS)
    operating = data["account_id"]
    currency = data["currency"]

    accounts = [{"account_id": a["account_id"], "account_name": a["account_name"],
                 "balance": money(a["balance"]), "currency": a["currency"],
                 "balance_datetime": f"{as_of} 23:59:59"} for a in company["accounts"]]
    fbo = next(a["account_id"] for a in company["accounts"] if a["type"] != "operating")

    rows: list[tuple[str, dict]] = []  # (sort date, row without id)

    def add(when: str, status: str, account: str, name: str, amount: float, description: str) -> None:
        done = status == "completed"
        rows.append((when, {
            "account_id": account, "counterparty_id": slug(name), "counterparty_name": name,
            "status": status,
            "transaction_datetime": f"{when} 09:00:00" if done else "",
            "scheduled_datetime": "" if done else f"{when} 09:00:00",
            "amount": money(amount), "currency": currency, "description": description}))

    for bill in data["recurring_bills"]:
        due = date.fromisoformat(bill["next_due"])
        name = bill["name"]
        if bill["frequency"] == "monthly":
            # History only: the upload path reads a monthly cost from three or more months.
            for n in range(HISTORY_MONTHS, 0, -1):
                paid = months_back(due, n)
                add(paid.isoformat(), "completed", operating, name, -bill["amount"],
                    f"ACH DEBIT {name.upper()}")
        elif bill["frequency"] == "biweekly":
            for n in (2, 1):
                add((due - timedelta(days=14 * n)).isoformat(), "completed", operating, name,
                    -bill["amount"], f"ACH DEBIT {name.upper()}")
            while due <= end:
                add(due.isoformat(), "scheduled", operating, name, -bill["amount"],
                    f"Scheduled {name.lower()} run")
                due += timedelta(days=14)
        elif bill["frequency"] == "one_time":
            if as_of < due <= end:
                add(due.isoformat(), "scheduled", operating, name, -bill["amount"], f"{name} ({bill['id']})")
        else:
            raise SystemExit(f"Unhandled bill frequency: {bill['frequency']}")

    for payout in data["payouts"]:
        source = payout["source"]
        if payout["status"] == "received":
            paid = date.fromisoformat(payout["paid_date"])
            if (as_of - paid).days <= PAYOUT_HISTORY_DAYS:
                add(paid.isoformat(), "completed", operating, source, payout["amount"],
                    f"ACH CREDIT {source.upper()} PAYOUT {payout['id']}")
            continue
        when = payout.get("expected_date") or payout["scheduled_date"]
        if as_of < date.fromisoformat(when) <= end:
            held = " (held, expected date)" if payout["status"] == "pending" else ""
            add(when, "scheduled", operating, source, payout["amount"], f"Payout {payout['id']}{held}")

    invoices = []
    for inv in data["invoices"]:
        due = date.fromisoformat(inv["due_date"])
        invoices.append({
            "invoice_id": inv["id"], "account_id": operating, "counterparty_id": slug(inv["client"]),
            "counterparty_name": inv["client"], "direction": "receivable",
            "issue_date": min(due - timedelta(days=30), as_of - timedelta(days=4)).isoformat(),
            "due_date": due.isoformat(),
            "amount": money(inv["amount"]), "currency": currency, "description": "Integration work"})
        if inv["status"] == "paid":
            add(inv["paid_date"], "completed", operating, inv["client"], inv["amount"],
                f"ACH CREDIT {inv['client'].upper()} / {inv['id']}")

    for when, amount, description in FBO_MOVES:
        add(when, "completed", fbo, "Customer settlement", amount, description)

    rows.sort(key=lambda r: r[0])
    transactions = [{"transaction_id": f"txn_{i:04d}", **row} for i, (_, row) in enumerate(rows, 1)]
    return {"accounts.csv": (ACCOUNT_COLUMNS, accounts),
            "transactions.csv": (TXN_COLUMNS, transactions),
            "invoices.csv": (INVOICE_COLUMNS, invoices)}


def main() -> None:
    files = build()
    for target in TARGETS:
        target.mkdir(parents=True, exist_ok=True)
        for name, (columns, rows) in files.items():
            with open(target / name, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=columns)
                writer.writeheader()
                writer.writerows(rows)
    for name, (_, rows) in files.items():
        print(f"{name}: {len(rows)} rows")


if __name__ == "__main__":
    main()
