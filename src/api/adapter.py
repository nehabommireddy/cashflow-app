"""The one place that knows the forecast engine's input and output shapes.

- loads demo datasets (`data/demo/<id>/engine_input.json` + `company.json`)
- builds engine input from uploaded CSV rows (`build_engine_input`)
- shapes engine output into the API contract (Series, Runway, Status, ScenarioState,
  Summary)

Rule for everything shaped here: every dollar figure and date is copied from engine
output or from the loaded dataset. This module writes sentences, filters and sorts; it
does not add up, subtract or invent money or dates for display. The only arithmetic on
money is in `build_engine_input`, which prepares the engine's *input*.

If the engine's shapes change, this file is the only one that should need to change.
"""
from __future__ import annotations

import copy
import json
import os
import re
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from src.forecast.engine import add_months, forecast
from src.forecast.late_payouts import apply_predictions, predict_late
from src.forecast.runway import calculate_runway, scenario_runway
from src.forecast.scenarios import apply_scenario

REPO_ROOT = Path(__file__).resolve().parents[2]
OPERATING = "operating"
CUSTOMER_FUNDS = "customer_funds"
UPLOAD_ID = "upload"
UPLOAD_NAME = "Your upload"
UPCOMING_WINDOW_DAYS = 30
LOWEST_POINT_DAYS = 90
HAND_SET_NOTE = "Release date set by hand"
UPLOAD_QUESTIONS = [
    "What if our biggest customer pays 30 days late?",
    "What if income drops 20%?",
    "What if we add a $5,000 expense next month?",
]
# Engine errors that mean "this input or change does not work", not a bug in the API.
ENGINE_ERRORS = (ValueError, KeyError, TypeError, ArithmeticError, AttributeError)


class DatasetError(Exception):
    """A dataset could not be read or does not have the expected layout."""


# ---------------------------------------------------------------- formatting

def usd(amount: float) -> str:
    return f"-${abs(amount):,.2f}" if amount < 0 else f"${amount:,.2f}"


def nice_date(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d:%b} {d.day}, {d.year}"


# ---------------------------------------------------------------- datasets

def demo_dir() -> Path:
    """Folder holding the demo datasets. Env DEMO_DATA_DIR, default data/demo."""
    path = Path(os.environ.get("DEMO_DATA_DIR") or "data/demo")
    return path if path.is_absolute() else REPO_ROOT / path


def _read_json(path: Path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as err:
        raise DatasetError(f"Could not read {path.name}: {err}") from None


def list_demo_datasets() -> list[dict]:
    """Every folder under the demo dir that has a readable company.json."""
    found = []
    root = demo_dir()
    if not root.is_dir():
        return found
    for company_path in sorted(root.glob("*/company.json")):
        if not (company_path.parent / "engine_input.json").is_file():
            continue
        try:
            company = _read_json(company_path)
        except DatasetError:
            continue
        if not isinstance(company, dict):
            continue
        dataset_id = company_path.parent.name
        found.append({"id": dataset_id, "name": str(company.get("name") or dataset_id),
                      "description": str(company.get("description") or ""), "kind": "demo"})
    found.sort(key=lambda d: (d["id"] != "normal", d["id"]))  # the steady case first
    return found


def make_dataset(*, dataset_id: str, name: str, description: str, kind: str, accounts: list[dict],
                 engine_input: dict, primary_processor: str | None,
                 suggested_questions: list[str]) -> dict:
    """Bundle a dataset for the session and run the baseline pipeline once.

    baseline = apply_predictions(engine_input, predict_late(engine_input)): expected late
    arrivals are written into the data before any forecast runs. Raises the engine's
    ValueError if the input is not usable.
    """
    predictions = predict_late(engine_input)
    baseline = apply_predictions(engine_input, predictions)
    forecast(baseline, UPCOMING_WINDOW_DAYS)  # fail now, not on the first request
    return {
        "id": dataset_id, "name": name, "description": description, "kind": kind,
        "accounts": accounts, "raw": engine_input, "predictions": predictions,
        "baseline": baseline, "primary_processor": primary_processor,
        "suggested_questions": list(suggested_questions),
    }


def load_demo_dataset(dataset_id: str) -> dict:
    """Read one demo dataset from disk. Only the engine_input.json (the operating
    account) reaches the engine; customer-funds accounts are only listed."""
    if dataset_id not in {d["id"] for d in list_demo_datasets()}:
        raise KeyError(dataset_id)
    folder = demo_dir() / dataset_id
    company = _read_json(folder / "company.json")
    engine_input = _read_json(folder / "engine_input.json")
    if not isinstance(engine_input, dict):
        raise DatasetError("engine_input.json must hold one account object")
    accounts = []
    for a in company.get("accounts") or []:
        try:
            accounts.append({
                "account_id": a["account_id"], "account_name": a.get("account_name") or a["account_id"],
                "type": OPERATING if a.get("type") == OPERATING else CUSTOMER_FUNDS,
                "balance": a["balance"], "currency": a.get("currency", "USD")})
        except (KeyError, TypeError):
            raise DatasetError("company.json: each account needs account_id and balance") from None
    questions = [q for q in (company.get("suggested_questions") or []) if isinstance(q, str)]
    return make_dataset(
        dataset_id=dataset_id, name=str(company.get("name") or dataset_id),
        description=str(company.get("description") or ""), kind="demo", accounts=accounts,
        engine_input=engine_input, primary_processor=company.get("primary_processor"),
        suggested_questions=questions or UPLOAD_QUESTIONS)


# ---------------------------------------------------------------- CSV rows -> engine input

def _mentions(description: str, identifier: str) -> bool:
    """True when `identifier` appears in `description` as a whole token."""
    if not identifier:
        return False
    pattern = r"(?<![A-Za-z0-9])" + re.escape(identifier) + r"(?![A-Za-z0-9])"
    return re.search(pattern, description or "", re.I) is not None


def _month_index(d: date) -> int:
    return d.year * 12 + d.month


def build_engine_input(rows: dict, tags: dict[str, str]) -> dict:
    """Build the engine's input from validated CSV rows (see csv_upload.parse_upload).

    `tags` maps every account_id to "operating" or "customer_funds". Only operating
    accounts feed the result; customer-funds balances and movements are never read.

    The mapping, in order:

    1. as_of = the date of the latest balance_datetime among operating accounts.
       starting_balance = the sum of operating balances. currency = the first operating
       account's currency (mixed currencies are not converted).
    2. Settling invoices. A completed transaction settles the invoices whose invoice_id
       appears in its description (receipts settle receivables, payments settle
       payables), in file order, each up to its remaining amount, so one payment can
       cover two invoices and one invoice can take two payments. An invoice no
       description mentions is settled by a completed transaction with the same
       counterparty_id and the same amount, dated on or after the issue date. Scheduled
       transactions never settle anything.
    3. Open receivables (remaining amount above zero) become engine `invoices` with
       id, client = counterparty_name, amount = the remaining amount, due_date and
       status "unpaid". Open payables become one_time bills due on their due_date.
       An invoice whose account_id is a non-operating account is skipped; a blank
       account is included.
    4. Scheduled transactions on operating accounts become a one_time bill (money out)
       or an unpaid invoice (money in) on the scheduled date, unless they describe an
       open invoice already counted in step 3 (the description mentions its id, or the
       counterparty and remaining amount are the same). Each obligation counts once.
    5. Recurring costs. A counterparty with completed payments out of an operating
       account in three or more calendar months, the latest three of them consecutive
       and the latest no older than the month before as_of, becomes a `monthly` bill at
       the latest amount, on the latest payment's day of the month. Its first due date
       is the first monthly date after as_of and after any open bill or scheduled
       payment already counted for that counterparty. category is "fixed" when the last
       three amounts are identical, otherwise "usage". Internal transfers are skipped:
       descriptions containing INTERNAL TRANSFER, or a counterparty that shows up with
       equal and opposite amounts on two accounts on the same day.
    6. Fully paid receivables become `payment_history` entries (due date and the date of
       the payment that finished them) so late-payment prediction has history.

    Not handled: recurring income (only issued invoices and scheduled receipts count as
    money in), weekly or irregular recurring costs, currency conversion, and open bills
    that are already past due (the engine ignores a one-time bill dated on or before
    as_of).
    """
    operating = {a for a, tag in tags.items() if tag == OPERATING}
    op_accounts = [a for a in rows["accounts"] if a["account_id"] in operating]
    if not op_accounts:
        raise ValueError("At least one account must be tagged operating.")
    as_of = max(a["balance_at"] for a in op_accounts).date()
    starting_balance = sum((a["balance"] for a in op_accounts), Decimal("0"))

    completed = sorted((t for t in rows["transactions"] if t["status"] == "completed"),
                       key=lambda t: t["posted_at"])
    scheduled = [t for t in rows["transactions"] if t["status"] == "scheduled"]
    invoices = rows["invoices"]

    # 2. settle invoices from completed transactions
    remaining = {id(inv): inv["amount"] for inv in invoices}
    paid_on: dict[int, date] = {}
    used: set[int] = set()

    def fits(inv: dict, txn: dict) -> bool:
        return txn["amount"] > 0 if inv["direction"] == "receivable" else txn["amount"] < 0

    for txn in completed:
        left = abs(txn["amount"])
        for inv in invoices:
            if left <= 0:
                break
            if remaining[id(inv)] <= 0 or not fits(inv, txn):
                continue
            if not _mentions(txn["description"], inv["invoice_id"]):
                continue
            take = min(left, remaining[id(inv)])
            remaining[id(inv)] -= take
            left -= take
            used.add(id(txn))
            if remaining[id(inv)] <= 0:
                paid_on[id(inv)] = txn["posted_at"].date()
    for inv in invoices:
        if remaining[id(inv)] != inv["amount"]:
            continue
        for txn in completed:
            if (id(txn) not in used and fits(inv, txn) and abs(txn["amount"]) == inv["amount"]
                    and txn["counterparty_id"] == inv["counterparty_id"]
                    and txn["posted_at"].date() >= inv["issue_date"]):
                remaining[id(inv)] = Decimal("0")
                paid_on[id(inv)] = txn["posted_at"].date()
                used.add(id(txn))
                break

    # 3. open invoices
    engine_invoices, bills = [], []
    open_invoices = []
    held_until: dict[str, date] = {}  # counterparty_id -> latest open cost already counted

    def note_cost(counterparty_id: str, when: date) -> None:
        if counterparty_id not in held_until or when > held_until[counterparty_id]:
            held_until[counterparty_id] = when

    for inv in invoices:
        left = remaining[id(inv)]
        if left <= 0 or (inv["account_id"] and inv["account_id"] not in operating):
            continue
        open_invoices.append(inv)
        if inv["direction"] == "receivable":
            engine_invoices.append({"id": inv["invoice_id"], "client": inv["counterparty_name"],
                                    "amount": float(left), "due_date": inv["due_date"].isoformat(),
                                    "status": "unpaid"})
        else:
            bills.append({"id": inv["invoice_id"], "name": inv["counterparty_name"],
                          "amount": float(left), "frequency": "one_time",
                          "next_due": inv["due_date"].isoformat(), "category": "fixed"})
            note_cost(inv["counterparty_id"], inv["due_date"])

    # 4. scheduled transactions
    def already_counted(txn: dict) -> bool:
        for inv in open_invoices:
            if not fits(inv, txn):
                continue
            if _mentions(txn["description"], inv["invoice_id"]):
                return True
            if (txn["counterparty_id"] == inv["counterparty_id"]
                    and abs(txn["amount"]) == remaining[id(inv)]):
                return True
        return False

    for txn in scheduled:
        if txn["account_id"] not in operating or txn["amount"] == 0:
            continue
        when = txn["scheduled_at"].date()
        if txn["amount"] < 0:
            note_cost(txn["counterparty_id"], when)
        if already_counted(txn):
            continue
        if txn["amount"] < 0:
            bills.append({"id": txn["transaction_id"], "name": txn["counterparty_name"],
                          "amount": float(-txn["amount"]), "frequency": "one_time",
                          "next_due": when.isoformat(), "category": "fixed"})
        else:
            engine_invoices.append({"id": txn["transaction_id"], "client": txn["counterparty_name"],
                                    "amount": float(txn["amount"]), "due_date": when.isoformat(),
                                    "status": "unpaid"})

    # 5. recurring monthly costs
    internal = set()
    seen_moves: dict[tuple, set[str]] = {}
    for txn in completed:
        key = (txn["counterparty_id"], txn["posted_at"].date(), abs(txn["amount"]))
        seen_moves.setdefault(key, set()).add((txn["account_id"], txn["amount"] > 0))
    for (counterparty_id, _, _), sides in seen_moves.items():
        if len({a for a, _ in sides}) > 1 and len({s for _, s in sides}) > 1:
            internal.add(counterparty_id)

    outflows: dict[str, list[dict]] = {}
    for txn in completed:
        if (txn["account_id"] in operating and txn["amount"] < 0
                and txn["counterparty_id"] not in internal
                and "INTERNAL TRANSFER" not in txn["description"].upper()):
            outflows.setdefault(txn["counterparty_id"], []).append(txn)
    for counterparty_id, txns in outflows.items():
        by_month: dict[int, dict] = {}
        for txn in txns:  # completed is date-sorted, so the last payment of each month wins
            by_month[_month_index(txn["posted_at"].date())] = txn
        months = sorted(by_month)
        if len(months) < 3:
            continue
        last_three = months[-3:]
        if last_three[2] - last_three[0] != 2 or last_three[2] < _month_index(as_of) - 1:
            continue
        latest = by_month[months[-1]]
        amounts = [by_month[m]["amount"] for m in last_three]
        last_paid = latest["posted_at"].date()
        after = max(as_of, held_until.get(counterparty_id, as_of))
        n = 1
        while add_months(last_paid, n) <= after:
            n += 1
        bills.append({"id": f"recurring-{counterparty_id}", "name": latest["counterparty_name"],
                      "amount": float(-latest["amount"]), "frequency": "monthly",
                      "next_due": add_months(last_paid, n).isoformat(),
                      "category": "fixed" if len(set(amounts)) == 1 else "usage"})

    # 6. payment history from paid receivables
    history = [{"kind": "invoice", "counterparty": inv["counterparty_name"],
                "due_date": inv["due_date"].isoformat(), "paid_date": paid_on[id(inv)].isoformat()}
               for inv in invoices if inv["direction"] == "receivable" and id(inv) in paid_on]

    return {
        "account_id": op_accounts[0]["account_id"] if len(op_accounts) == 1 else "operating",
        "currency": op_accounts[0]["currency"],
        "as_of": as_of.isoformat(),
        "starting_balance": float(starting_balance),
        "recurring_bills": bills,
        "invoices": engine_invoices,
        "payouts": [],
        "payment_history": history,
    }


def make_upload_dataset(parsed: dict, tags: dict[str, str]) -> dict:
    """Dataset for a valid, tagged upload. `parsed` is csv_upload.parse_upload() output."""
    accounts = [{"account_id": a["account_id"], "account_name": a["account_name"],
                 "type": tags[a["account_id"]], "balance": a["balance"], "currency": a["currency"]}
                for a in parsed["accounts"]]
    n_files, n_accounts = len(parsed["files"]), len(accounts)
    description = (f"{n_files} file{'' if n_files == 1 else 's'}, "
                   f"{n_accounts} account{'' if n_accounts == 1 else 's'}")
    return make_dataset(
        dataset_id=UPLOAD_ID, name=UPLOAD_NAME, description=description, kind="upload",
        accounts=accounts, engine_input=build_engine_input(parsed["rows"], tags),
        primary_processor=None, suggested_questions=UPLOAD_QUESTIONS)


# ---------------------------------------------------------------- engine output -> contract

def engine_change(change: dict) -> dict:
    """A stacked change without its display label, as the engine expects it."""
    return {k: v for k, v in change.items() if k != "label"}


def apply_changes(baseline: dict, changes: list[dict]) -> dict:
    """Baseline with every stacked change applied in order. Raises ValueError from the engine."""
    data = baseline
    for change in changes:
        data = apply_scenario(data, engine_change(change))
    return data


def shape_runway(r: dict) -> dict:
    return {"months": r["months_of_runway"], "cash_out_date": r["cash_out_date"],
            "beyond_horizon": r["runway_beyond_horizon"], "max_months": r["max_months"]}


def shape_status(r: dict) -> dict:
    """Safe: 12 months or more, or beyond the horizon. Watch: 6 up to 12. Urgent: under 6."""
    months = r["months_of_runway"]
    if r["runway_beyond_horizon"] or months >= 12:
        level = "safe"
    elif months >= 6:
        level = "watch"
    else:
        level = "urgent"
    return {"level": level, "label": level.capitalize()}


def shape_series(f: dict) -> dict:
    return {
        "starting_balance": f["starting_balance"], "ending_balance": f["ending_balance"],
        "lowest_balance": f["lowest_balance"], "lowest_date": f["lowest_date"],
        "goes_below_zero": f["goes_below_zero"], "first_negative_date": f["first_negative_date"],
        "daily": [{"date": d["date"], "balance": d["balance"], "change": d["change"],
                   "events": d["events"]} for d in f["daily"]],
        "warnings": f["warnings"],
    }


def scenario_state(baseline: dict, changes: list[dict]) -> dict | None:
    """ScenarioState for the stacked changes, or None when nothing is applied."""
    if not changes:
        return None
    if len(changes) == 1:
        report = scenario_runway(baseline, engine_change(changes[0]))
        before, after = report["baseline"], report["after"]
        months_change, engine_summary = report["months_change"], report["summary"]
    else:
        before = calculate_runway(baseline)
        after = calculate_runway(apply_changes(baseline, changes))
        months_change, engine_summary = None, None
    return {
        "changes": [dict(c) for c in changes],
        "runway_before": shape_runway(before), "runway_after": shape_runway(after),
        "status_before": shape_status(before), "status_after": shape_status(after),
        "months_change": months_change, "engine_summary": engine_summary,
    }


def forecast_payload(dataset: dict, changes: list[dict], days: int) -> dict:
    baseline = dataset["baseline"]
    base = forecast(baseline, days)
    scenario = shape_series(forecast(apply_changes(baseline, changes), days)) if changes else None
    return {"days": days, "as_of": base["as_of"], "currency": base["currency"],
            "baseline": shape_series(base), "scenario": scenario}


def _upcoming_payouts(dataset: dict) -> list[dict]:
    raw, as_of_iso = dataset["raw"], dataset["baseline"]["as_of"]
    window_end = (date.fromisoformat(as_of_iso) + timedelta(days=UPCOMING_WINDOW_DAYS)).isoformat()
    hand_set = {p["id"]: p["expected_date"] for p in raw.get("payouts", []) if p.get("expected_date")}
    rows = []
    for p in dataset["predictions"]:
        if p["kind"] != "payout":
            continue
        scheduled = p["scheduled_date"]
        if p["id"] in hand_set:
            expected = hand_set[p["id"]]
            # A count of days between two dataset dates, not a money figure.
            days_late = (date.fromisoformat(expected) - date.fromisoformat(scheduled)).days
            note = HAND_SET_NOTE
        else:
            expected, days_late, note = p["predicted_date"], p["predicted_days_late"], p["note"]
        overdue = scheduled <= as_of_iso
        in_window = any(d is not None and as_of_iso < d <= window_end for d in (scheduled, expected))
        if not (overdue or in_window):
            continue
        rows.append({"id": p["id"], "source": p["counterparty"], "amount": p["amount"],
                     "scheduled_date": scheduled, "expected_date": expected, "days_late": days_late,
                     "likely_late": p["likely_late"], "p_late": p["p_late"], "overdue": overdue,
                     "note": note})
    rows.sort(key=lambda r: (not r["overdue"], r["expected_date"] or r["scheduled_date"]))
    return rows


def _summary_sentences(runway: dict, lowest: dict, accounts: list[dict]) -> tuple[str, list[str]]:
    months, cash_out = runway["months_of_runway"], runway["cash_out_date"]
    lines = []
    if runway["runway_beyond_horizon"]:
        headline = f"More than {runway['max_months']} months of operating cash."
        lines.append(f"At the current pace, operating cash lasts beyond the next {runway['max_months']} months.")
    elif cash_out == runway["as_of"]:
        headline = "Operating cash has already run out."
        lines.append(f"Operating cash was at or below zero on {nice_date(cash_out)}.")
    else:
        headline = f"About {months} months of operating cash left."
        lines.append(f"At the current pace, operating cash runs out on {nice_date(cash_out)}.")
    lines.append(f"The lowest point in the next {lowest['horizon_days']} days is "
                 f"{usd(lowest['lowest_balance'])} on {nice_date(lowest['lowest_date'])}.")
    for account in accounts:
        if account["type"] != OPERATING:
            lines.append(f"{account['account_name']} holds {usd(account['balance'])}, kept separately "
                         "and not counted as operating cash.")
    return headline, lines


def summary_payload(dataset: dict, changes: list[dict]) -> dict:
    baseline = dataset["baseline"]
    window = forecast(baseline, UPCOMING_WINDOW_DAYS)
    lowest = forecast(baseline, LOWEST_POINT_DAYS)
    runway = calculate_runway(baseline)
    headline, lines = _summary_sentences(runway, lowest, dataset["accounts"])
    costs = [{"id": e["id"], "name": e["name"], "amount": -e["amount"], "date": day["date"],
              "cost_type": "usage" if e.get("category") == "usage" else "fixed"}
             for day in window["daily"] for e in day["events"] if e["kind"] == "bill"]
    return {
        "dataset": {"id": dataset["id"], "name": dataset["name"], "kind": dataset["kind"]},
        "company": dataset["name"],
        "as_of": window["as_of"],
        "currency": window["currency"],
        "accounts": [{"account_id": a["account_id"], "account_name": a["account_name"],
                      "type": a["type"], "balance": a["balance"],
                      "counts_toward_runway": a["type"] == OPERATING} for a in dataset["accounts"]],
        "operating_cash": window["starting_balance"],
        "runway": shape_runway(runway),
        "status": shape_status(runway),
        "headline": headline,
        "summary": lines,
        "warnings": window["warnings"],
        "upcoming_window_days": UPCOMING_WINDOW_DAYS,
        "upcoming_payouts": _upcoming_payouts(dataset),
        "upcoming_costs": costs,
        "suggested_questions": list(dataset["suggested_questions"]),
        "scenario": scenario_state(baseline, changes),
    }


def baseline_copy(dataset: dict) -> dict:
    """A private copy of the baseline engine input, safe to hand to other code."""
    return copy.deepcopy(dataset["baseline"])
