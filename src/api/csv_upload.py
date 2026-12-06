"""Parse and validate uploaded CSV files against SCHEMA.md.

Nothing here touches the forecast engine. `parse_upload()` returns the per-file previews
and errors that POST /upload reports, plus typed rows that `adapter.build_engine_input()`
turns into engine input once the files are valid and the accounts are tagged.
"""
from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

OPERATING = "operating"
CUSTOMER_FUNDS = "customer_funds"
TAGS = (OPERATING, CUSTOMER_FUNDS)

COLUMNS = {
    "accounts": ["account_id", "account_name", "balance", "currency", "balance_datetime"],
    "transactions": ["transaction_id", "account_id", "counterparty_id", "counterparty_name",
                     "status", "transaction_datetime", "scheduled_datetime", "amount",
                     "currency", "description"],
    "invoices": ["invoice_id", "account_id", "counterparty_id", "counterparty_name",
                 "direction", "issue_date", "due_date", "amount", "currency", "description"],
}
FILE_ORDER = ("accounts", "transactions", "invoices")
STATUSES = ("completed", "scheduled")
DIRECTIONS = ("receivable", "payable")
PREVIEW_ROWS = 5
MAX_ERRORS = 100

_CUSTOMER_MONEY = re.compile(r"customer|fbo|client|safeguard|escrow|custod|held for", re.I)
_OPERATING = re.compile(r"operating|checking|main|current", re.I)
_DATETIME_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d")


def suggest_tag(account_name: str) -> str:
    """Suggested tag for an account, from its name. The user's own tags always win.

    Names that look like customer money -> customer_funds. Names that look like a
    day-to-day account (operating, checking, main, current) -> operating. Anything else
    (tax reserve, savings, unknown) -> customer_funds, meaning it is left out of the
    runway until the user says otherwise.
    """
    if _CUSTOMER_MONEY.search(account_name or ""):
        return CUSTOMER_FUNDS
    if _OPERATING.search(account_name or ""):
        return OPERATING
    return CUSTOMER_FUNDS


# ---------------------------------------------------------------- field parsers

def _number(text: str) -> Decimal:
    try:
        value = Decimal(text.strip())
    except (InvalidOperation, ValueError):
        raise ValueError(f'"{text}" is not a number') from None
    if not value.is_finite():
        raise ValueError(f'"{text}" is not a number')
    return value


def _datetime(text: str) -> datetime:
    for fmt in _DATETIME_FORMATS:
        try:
            return datetime.strptime(text.strip(), fmt)
        except ValueError:
            continue
    raise ValueError(f'"{text}" is not a date and time (use YYYY-MM-DD HH:MM:SS)')


def _date(text: str) -> date:
    try:
        return datetime.strptime(text.strip(), "%Y-%m-%d").date()
    except ValueError:
        raise ValueError(f'"{text}" is not a date (use YYYY-MM-DD)') from None


# ---------------------------------------------------------------- reading

def _read(kind: str, filename: str, content: bytes, errors: list[dict]) -> tuple[dict, list[dict]]:
    """Read one CSV. Returns (file summary for the response, raw rows as string dicts)."""
    info = {"file": kind, "filename": filename, "row_count": 0, "columns": [],
            "missing_columns": [], "preview": []}

    def problem(message: str, column: str | None = None) -> None:
        errors.append({"file": kind, "row": None, "column": column, "message": message})

    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        problem("Could not read this file as text. Save it as a UTF-8 CSV and try again.")
        return info, []
    try:
        table = [row for row in csv.reader(io.StringIO(text, newline=""))]
    except csv.Error:
        problem("Could not read this file as CSV.")
        return info, []
    table = [row for row in table if any(cell.strip() for cell in row)]
    if not table:
        problem("The file is empty.")
        info["missing_columns"] = list(COLUMNS[kind])
        return info, []

    header = [h.strip() for h in table[0]]
    info["columns"] = header
    info["missing_columns"] = [c for c in COLUMNS[kind] if c not in header]
    for column in info["missing_columns"]:
        problem(f"Missing column: {column}", column)

    rows = []
    for cells in table[1:]:
        cells = list(cells) + [""] * (len(header) - len(cells))
        rows.append({name: cells[i].strip() for i, name in enumerate(header) if name})
    info["row_count"] = len(rows)
    info["preview"] = rows[:PREVIEW_ROWS]
    return info, rows


class _RowChecker:
    """Collects row-level errors for one file; only checks columns that are present."""

    def __init__(self, kind: str, present: set[str], errors: list[dict]) -> None:
        self.kind, self.present, self.errors = kind, present, errors
        self.failed = False

    def start_row(self, number: int, raw: dict) -> None:
        self.row, self.raw, self.failed = number, raw, False

    def error(self, column: str, message: str) -> None:
        self.failed = True
        self.errors.append({"file": self.kind, "row": self.row, "column": column, "message": message})

    def text(self, column: str, required: bool = True) -> str:
        value = self.raw.get(column, "")
        if required and column in self.present and not value:
            self.error(column, f"{column} is blank")
        return value

    def parse(self, column: str, parser, required: bool = True):
        if column not in self.present:
            return None
        value = self.raw.get(column, "")
        if not value:
            if required:
                self.error(column, f"{column} is blank")
            return None
        try:
            return parser(value)
        except ValueError as err:
            self.error(column, str(err))
            return None

    def choice(self, column: str, allowed: tuple[str, ...]) -> str:
        value = self.raw.get(column, "")
        if column in self.present and value not in allowed:
            self.error(column, f'"{value}" is not one of: {", ".join(allowed)}')
        return value


# ---------------------------------------------------------------- per-file validation

def _check_accounts(raw_rows: list[dict], check: _RowChecker) -> list[dict]:
    out, seen = [], set()
    for n, raw in enumerate(raw_rows, start=1):
        check.start_row(n, raw)
        account_id = check.text("account_id")
        if account_id and account_id in seen:
            check.error("account_id", f'"{account_id}" appears more than once')
        seen.add(account_id)
        row = {
            "account_id": account_id,
            "account_name": check.text("account_name", required=False) or account_id,
            "balance": check.parse("balance", _number),
            "currency": check.text("currency", required=False) or "USD",
            "balance_at": check.parse("balance_datetime", _datetime),
        }
        if not check.failed:
            out.append(row)
    return out


def _check_account_ref(check: _RowChecker, known: set[str] | None, required: bool) -> str:
    account_id = check.text("account_id", required=required)
    if account_id and known is not None and account_id not in known:
        check.error("account_id", f'"{account_id}" is not in the accounts file')
    return account_id


def _check_transactions(raw_rows: list[dict], check: _RowChecker, known: set[str] | None) -> list[dict]:
    out = []
    for n, raw in enumerate(raw_rows, start=1):
        check.start_row(n, raw)
        status = check.choice("status", STATUSES)
        row = {
            "transaction_id": check.text("transaction_id"),
            "account_id": _check_account_ref(check, known, required=True),
            "counterparty_id": check.text("counterparty_id"),
            "counterparty_name": check.text("counterparty_name", required=False),
            "status": status,
            "posted_at": check.parse("transaction_datetime", _datetime, required=status == "completed"),
            "scheduled_at": check.parse("scheduled_datetime", _datetime, required=status == "scheduled"),
            "amount": check.parse("amount", _number),
            "currency": check.text("currency", required=False) or "USD",
            "description": check.text("description", required=False),
        }
        row["counterparty_name"] = row["counterparty_name"] or row["counterparty_id"]
        if not check.failed:
            out.append(row)
    return out


def _check_invoices(raw_rows: list[dict], check: _RowChecker, known: set[str] | None) -> list[dict]:
    out = []
    for n, raw in enumerate(raw_rows, start=1):
        check.start_row(n, raw)
        row = {
            "invoice_id": check.text("invoice_id"),
            "account_id": _check_account_ref(check, known, required=False),
            "counterparty_id": check.text("counterparty_id"),
            "counterparty_name": check.text("counterparty_name", required=False),
            "direction": check.choice("direction", DIRECTIONS),
            "issue_date": check.parse("issue_date", _date),
            "due_date": check.parse("due_date", _date),
            "amount": check.parse("amount", _number),
            "currency": check.text("currency", required=False) or "USD",
            "description": check.text("description", required=False),
        }
        row["counterparty_name"] = row["counterparty_name"] or row["counterparty_id"]
        if row["amount"] is not None and row["amount"] <= 0:
            check.error("amount", f'"{raw.get("amount", "")}" must be a positive number')
        if not check.failed:
            out.append(row)
    return out


# ---------------------------------------------------------------- public API

def parse_upload(files: dict[str, tuple[str, bytes]], tags: dict[str, str] | None = None) -> dict:
    """Validate the uploaded files.

    files: {"accounts": (filename, bytes), "transactions": (...), "invoices": (...)};
           invoices may be absent.
    tags:  optional {account_id: "operating" | "customer_funds"}; ids not listed keep
           their suggested tag.

    Returns {"files", "accounts", "errors", "rows"}: the first three are the response
    fields of POST /upload, `rows` holds the typed rows per file for the adapter.
    """
    errors: list[dict] = []
    infos, raw = [], {}
    for kind in FILE_ORDER:
        if kind in files:
            filename, content = files[kind]
            info, raw[kind] = _read(kind, filename, content, errors)
            infos.append(info)
    present = {info["file"]: set(info["columns"]) for info in infos}

    rows: dict[str, list[dict]] = {"accounts": [], "transactions": [], "invoices": []}
    rows["accounts"] = _check_accounts(raw["accounts"], _RowChecker("accounts", present["accounts"], errors))
    # Only check account references when the accounts file itself has usable ids.
    known = None
    if "account_id" in present["accounts"]:
        known = {r["account_id"] for r in raw["accounts"] if r.get("account_id")}
    rows["transactions"] = _check_transactions(
        raw["transactions"], _RowChecker("transactions", present["transactions"], errors), known)
    if "invoices" in raw:
        rows["invoices"] = _check_invoices(
            raw["invoices"], _RowChecker("invoices", present["invoices"], errors), known)

    if "account_id" in present["accounts"] and not raw["accounts"]:
        errors.append({"file": "accounts", "row": None, "column": None,
                       "message": "The accounts file has no rows."})

    accounts = []
    for row in rows["accounts"]:
        suggested = suggest_tag(row["account_name"])
        accounts.append({
            "account_id": row["account_id"], "account_name": row["account_name"],
            "balance": float(row["balance"]), "currency": row["currency"],
            "suggested_type": suggested,
            "type": (tags or {}).get(row["account_id"], suggested),
        })

    if len(errors) > MAX_ERRORS:
        extra = len(errors) - MAX_ERRORS
        errors = errors[:MAX_ERRORS] + [{"file": errors[MAX_ERRORS]["file"], "row": None, "column": None,
                                         "message": f"{extra} more problems not shown."}]
    return {"files": infos, "accounts": accounts, "errors": errors, "rows": rows}
