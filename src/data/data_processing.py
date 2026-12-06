"""Convert a single business's CSV snapshot into forecast engine input."""

import argparse
import csv
import json
import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from .recurring import infer_monthly_bills


def _read(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        rows = []
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f"{path}:{reader.line_num}: malformed row")
            row = {key: value.strip() for key, value in row.items()}
            rows.append(row)
        return rows


def _money(value):
    if not re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]{1,2})?", value):
        raise ValueError(f"Invalid USD amount: {value!r}")
    return Decimal(value)


def _datetime(value):
    parsed = datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
    if parsed.strftime("%Y-%m-%d %H:%M:%S") != value:
        raise ValueError(f"Invalid snapshot timestamp: {value!r}")
    return parsed


def _bill(identifier, name, amount, due):
    return dict(id=identifier, name=name, amount=amount, frequency="one_time",
                next_due=due.isoformat())


def _match(transaction, invoices, remaining):
    """Prefer memo references, then a unique exact outstanding amount."""
    amount = abs(transaction["amount"])
    candidates = [
        inv for inv in invoices
        if inv["counterparty_id"] == transaction["counterparty_id"]
        and inv["direction"] == ("receivable" if transaction["amount"] > 0 else "payable")
        and inv["issue_date"] <= transaction["day"]
    ]
    referenced = [
        inv for inv in candidates
        if re.search(r"(?<![\w-])" + re.escape(inv["invoice_id"]) + r"(?![\w-])",
                     transaction["description"], re.IGNORECASE)
    ]
    if len(referenced) == 1:
        identifier = referenced[0]["invoice_id"]
        if amount <= remaining[identifier]:
            return [(identifier, amount)], False
    elif referenced:
        allocations = [(inv["invoice_id"], remaining[inv["invoice_id"]]) for inv in referenced]
        if all(value > 0 for _, value in allocations) and sum(value for _, value in allocations) == amount:
            return allocations, False
    else:
        exact = [inv["invoice_id"] for inv in candidates if remaining[inv["invoice_id"]] == amount]
        if len(exact) == 1:
            return [(exact[0], amount)], False
        return [], bool(exact or any(remaining[inv["invoice_id"]] > 0 for inv in candidates))
    return [], True


def build_forecast_input(folder):
    """Read a USD snapshot and return a dictionary accepted by forecast()."""
    folder = Path(folder)
    accounts = {row["account_id"]: row for row in _read(folder / "accounts.csv")}
    timestamps = {_datetime(row["balance_datetime"]) for row in accounts.values()}
    if len(timestamps) != 1:
        raise ValueError("Accounts must share a single balance timestamp")
    cutoff = timestamps.pop()
    as_of = cutoff.date()
    invoices = _read(folder / "invoices.csv")
    transactions = _read(folder / "transactions.csv")
    for row in [*accounts.values(), *invoices, *transactions]:
        if row["currency"] != "USD":
            raise ValueError("The forecast currently supports USD snapshots")
        if row["account_id"] and row["account_id"] not in accounts:
            raise ValueError(f"Unknown account ID: {row['account_id']}")

    remaining = {}
    for inv in invoices:
        inv["issue_date"] = date.fromisoformat(inv["issue_date"])
        inv["due_date"] = date.fromisoformat(inv["due_date"])
        inv["amount"] = _money(inv["amount"])
        if (inv["issue_date"] > min(as_of, inv["due_date"]) or inv["amount"] <= 0
                or inv["direction"] not in {"payable", "receivable"}):
            raise ValueError(f"Invalid invoice: {inv['invoice_id']}")
        remaining[inv["invoice_id"]] = inv["amount"]

    for row in transactions:
        actual, planned = row["transaction_datetime"], row["scheduled_datetime"]
        scheduled_at = _datetime(planned) if planned else None
        if row["status"] == "completed" and actual:
            when = _datetime(actual)
            if when > cutoff:
                raise ValueError(f"Transaction posted after snapshot: {row['transaction_id']}")
        elif row["status"] == "scheduled" and scheduled_at and not actual:
            when = scheduled_at
        else:
            raise ValueError(f"Invalid transaction status or timestamps: {row['transaction_id']}")
        row["when"], row["day"] = when, when.date()
        row["amount"] = _money(row["amount"])
        if not row["amount"]:
            raise ValueError(f"Zero transaction amount: {row['transaction_id']}")

    balances = {key: _money(row["balance"]) for key, row in accounts.items()}
    out = dict(as_of=as_of.isoformat(), starting_balance=sum(balances.values()),
               recurring_bills=[], invoices=[], payouts=[], processing_warnings=[])
    paid_dates = {}
    invoice_payments = set()
    known_outflows = set()
    completed_amounts = {key: Decimal(0) for key in remaining}
    for row in sorted(transactions, key=lambda item: (item["status"], item["when"])):
        allocations, ambiguous = _match(row, invoices, remaining)
        identifier = row["transaction_id"]
        if ambiguous:
            out["processing_warnings"].append(f"Could not confidently match {identifier} to an invoice.")
        if row["status"] == "completed":
            if allocations or ambiguous:
                invoice_payments.add(identifier)
            for invoice_id, amount in allocations:
                remaining[invoice_id] -= amount
                completed_amounts[invoice_id] += amount
                paid_dates[invoice_id] = row["day"].isoformat()
            continue

        when = row["day"]
        if when <= as_of:
            out["processing_warnings"].append(f"Check past or same-day scheduled transaction {identifier}.")
            continue
        for invoice_id, amount in allocations:
            remaining[invoice_id] -= amount
        if row["amount"] < 0:
            known_outflows.add((row["counterparty_id"], when))
            out["recurring_bills"].append(_bill(identifier, row["counterparty_name"], -row["amount"], when))
        else:
            # Keep a fully covered receivable addressable by its invoice ID for scenarios.
            if len(allocations) == 1:
                invoice_id, amount = allocations[0]
                inv = next(item for item in invoices if item["invoice_id"] == invoice_id)
                if not remaining[invoice_id] and amount == row["amount"]:
                    out["invoices"].append(dict(
                        id=invoice_id, client=inv["counterparty_name"], amount=amount,
                        due_date=inv["due_date"].isoformat(), expected_date=when.isoformat(),
                        status="unpaid"))
                    continue
            out["payouts"].append(dict(id=identifier, source=row["counterparty_name"],
                                       amount=row["amount"], scheduled_date=when.isoformat(),
                                       status="scheduled"))

    for inv in invoices:
        identifier, due = inv["invoice_id"], inv["due_date"]
        amount = remaining[identifier]
        if inv["direction"] == "receivable":
            if amount:
                out["invoices"].append(dict(id=identifier, client=inv["counterparty_name"],
                                            amount=amount, due_date=due.isoformat(), status="unpaid"))
            elif completed_amounts[identifier] == inv["amount"]:
                out["invoices"].append(dict(id=identifier, client=inv["counterparty_name"],
                                            amount=inv["amount"], due_date=due.isoformat(),
                                            status="paid", paid_date=paid_dates[identifier]))
        elif amount:
            if due <= as_of:
                out["processing_warnings"].append(
                    f"Bill {identifier} is due or overdue. Forecasting it on the next day.")
            payment_day = max(due, as_of + timedelta(days=1))
            known_outflows.add((inv["counterparty_id"], payment_day))
            out["recurring_bills"].append(_bill(identifier, inv["counterparty_name"], amount, payment_day))
    out["recurring_bills"].extend(infer_monthly_bills(
        transactions, as_of, invoice_payments=invoice_payments, known_outflows=known_outflows))
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path, help="forecast input JSON file")
    args = parser.parse_args()
    data = build_forecast_input(args.folder)
    with args.output.open("w", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2, default=str)
        stream.write("\n")


if __name__ == "__main__":
    main()
