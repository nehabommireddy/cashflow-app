"""Turn a "what if" question into one engine scenario change and a plain-English answer.

    ask("What if our processor pays 30 days late?", data=engine_input, context={...})
    -> {"understood": True, "answer": "...", "source": "fallback", "change": {...}}

Three ways to read the question, best first:

1. The model reader (`src.api.llm_ask.read`), when ANTHROPIC_API_KEY is set. It sees a sheet
   describing the loaded data and the conversation, and can express every kind of change
   the engine supports. Each field it returns is validated against the dataset here.
2. The team's agent (`src.agent.translator.translate_question`), when the model reader is
   not available but the agent imports. Its `ScenarioChange` covers two kinds of change.
3. Built-in rules (regexes), used whenever the others are unavailable, slow, or wrong for
   the question. Deterministic: the same question always gives the same change.

Whichever way, the change is run through the real forecast (`apply_scenario`,
`calculate_runway`, `forecast`) and the answer is built from that output. With the model
reader, a short note from the model may follow the answer; it is kept only if every figure
in it appears in the forecast facts it was given (`llm_ask.figures_ok`).
`ask` never raises.
"""
from __future__ import annotations

import calendar
import os
import re
import threading
import time
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from src.forecast.engine import add_months, forecast
from src.forecast.runway import calculate_runway
from src.forecast.scenarios import apply_scenario

from . import llm_ask

DEFAULT_TIMEOUT_SECONDS = 8.0
TOTAL_BUDGET_SECONDS = 13.0  # reading the question plus the note; the note is dropped if it would run over
NOTE_TIMEOUT_SECONDS = 6.0
FORECAST_DAYS = 90
MODEL_KEY_VARS = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GOOGLE_API_KEY")

HELP = ("I can answer what-if questions about late payouts, a change in payment volume, new funding, "
        "a one-time cost, or cancelling or delaying a cost. "
        'Try something like "What if our processor pays 30 days late?"')

# Engine change types the team's ScenarioChange model can express. For anything else
# (volume, funding, cancelling a cost) the rules are used even when the agent is available,
# because the agent would have to force the question into the wrong type.
_AGENT_CAN_EXPRESS = ("late_payout", "delay_client", "delay_invoice", "add_expense")
_DELAY_TYPES = ("late_payout", "delay_client", "delay_invoice", "delay_bill", "delayed_raise")


# ---------------------------------------------------------------- the team's agent (optional)

_agent_cache: tuple | None = None
_agent_lock = threading.Lock()


def _has_model_key() -> bool:
    if os.environ.get("ASK_MODEL", "").strip().lower() in ("off", "0", "false", "rules"):
        return False  # switch for presenting on the rules alone, whatever keys are set
    return any(os.environ.get(name, "").strip() for name in MODEL_KEY_VARS)


def _model_explains() -> bool:
    """Whether the team's explain() writes the answer. Off by default: its text is not
    checked against the forecast, so the answer built from engine numbers is used unless
    ASK_MODEL_EXPLAIN is set."""
    return os.environ.get("ASK_MODEL_EXPLAIN", "").strip().lower() in ("1", "on", "true", "yes")


def _resolved(model_change, change: dict, label: str):
    """The model's change with the target the bridge actually resolved it to, so the
    explainer describes what was run (for example the processor's name, not "processor")."""
    update = {"description": label}
    target = change.get("source") or change.get("client")
    if target and hasattr(model_change, "client"):
        update["client"] = target
    try:
        return model_change.model_copy(update=update)
    except Exception:
        return model_change


# The dataset the current question is about, as rows the team's lookup tool can read.
_lookup_rows: list[dict] = []


def _set_lookup_rows(data: dict) -> None:
    """Rows for the translator's lookup_invoices tool, built from the loaded dataset.

    The tool reads the sample CSV and indexes a "client" column that file does not have,
    so it raises on every call. Here it is pointed at the loaded dataset instead: open
    invoices by client, and open payouts by source (so a processor can be looked up too).
    """
    rows = []
    for inv in data.get("invoices", []):
        if inv.get("status") not in ("paid", "received"):
            rows.append({"invoice_id": inv.get("id"), "client": str(inv.get("client", "")),
                         "amount": inv.get("amount"), "due_date": inv.get("due_date")})
    seen = set()
    for payout in data.get("payouts", []):
        source = str(payout.get("source", ""))
        if payout.get("status") in ("paid", "received") or source in seen:
            continue
        seen.add(source)  # one row per processor is enough to identify it
        rows.append({"invoice_id": None, "client": source, "amount": payout.get("amount"),
                     "due_date": payout.get("scheduled_date"), "kind": "payout source"})
    _lookup_rows[:] = rows


def _load_agent() -> tuple:
    """(translate_question, explain), each None when it cannot be used. Imported once.

    src.agent.translator builds its agent at import time, so the import itself fails
    without a key or the agent library. That is expected and handled here.
    """
    global _agent_cache
    if _agent_cache is None:
        with _agent_lock:
            if _agent_cache is None:
                translate = explain = None
                if _has_model_key():
                    try:
                        from src.agent import translator as team_translator
                        # lookup_invoices calls load_invoices() by name at call time, so
                        # swapping this attribute is enough; their file is not edited.
                        team_translator.load_invoices = lambda path=None: list(_lookup_rows)
                        translate = team_translator.translate_question
                    except (Exception, SystemExit):
                        translate = None
                    if translate is not None:
                        try:
                            from src.agent.explainer import explain
                        except (Exception, SystemExit):
                            explain = None
                _agent_cache = (translate, explain)
    return _agent_cache


def llm_available() -> bool:
    """True when a model can read questions: the model reader, or failing that the team's
    agent (a key is set and src.agent.translator imports cleanly). Never raises."""
    try:
        return llm_ask.available() or _load_agent()[0] is not None
    except BaseException:
        return False


def _timeout_seconds() -> float:
    try:
        value = float(os.environ.get("ASK_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS))
    except (TypeError, ValueError):
        return DEFAULT_TIMEOUT_SECONDS
    return value if value > 0 else DEFAULT_TIMEOUT_SECONDS


def _call_with_timeout(fn, *args, seconds: float | None = None, **kwargs):
    """(True, result) or (False, None) if fn raised or took too long. Runs in a daemon
    thread so a stuck call can neither block the answer nor keep the process alive."""
    box: dict = {}

    def run():
        try:
            box["value"] = fn(*args, **kwargs)
        except BaseException as err:  # includes SystemExit from a library
            box["error"] = err

    worker = threading.Thread(target=run, daemon=True, name="ask-agent-call")
    worker.start()
    worker.join(seconds if seconds is not None else _timeout_seconds())
    if worker.is_alive() or "value" not in box:
        return False, None
    return True, box["value"]


# ---------------------------------------------------------------- formatting

def _nice_date(value) -> str:
    d = value if isinstance(value, date) else date.fromisoformat(str(value))
    return f"{d:%b} {d.day}, {d.year}"


def _usd(value) -> str:
    amount = Decimal(str(value)).quantize(Decimal("0.01"), ROUND_HALF_UP)
    return f"-${abs(amount):,.2f}" if amount < 0 else f"${amount:,.2f}"


def _a_or_an(amount) -> str:
    """'an' before amounts read as eight..., eleven..., eighteen...; otherwise 'a'."""
    whole = str(int(abs(Decimal(str(amount)))))
    if whole.startswith("8") or (whole[:2] in ("11", "18") and len(whole) % 3 == 2):
        return "an"
    return "a"


def _days_text(days) -> str:
    return f"{days} day" if days == 1 else f"{days} days"


def _months_text(months) -> str:
    return f"{months:.1f}"


def _pct_text(factor) -> tuple[str, bool]:
    """('20', False) for factor 0.8 (down 20%); ('10', True) for 1.1 (up 10%)."""
    change = (Decimal(str(factor)) - 1) * 100
    text = format(abs(change).normalize(), "f")
    return text, change > 0


def _lower_first(text: str) -> str:
    if len(text) > 1 and text[0].isupper() and text[1].islower():
        return text[0].lower() + text[1:]
    return text


def _short_name(name) -> str | None:
    """A name short enough to drop into a sentence, or None for anything sentence-like."""
    if not isinstance(name, str):
        return None
    name = name.strip()
    if not name or len(name.split()) > 4 or re.search(r"[\d$?!.,;:]", name):
        return None
    if name.lower() in ("one-time expense", "one-time income"):
        return None
    return name


def _bill(data: dict, bill_id) -> dict | None:
    for bill in data.get("recurring_bills", []):
        if bill.get("id") == bill_id:
            return bill
    return None


def _in_series(data: dict, bill: dict | None) -> bool:
    """True for a dated one-time bill that is one of several with the same name."""
    if not bill or bill.get("frequency") != "one_time":
        return False
    same = [b for b in data.get("recurring_bills", [])
            if b.get("name") == bill.get("name") and b.get("frequency") == "one_time"]
    return len(same) > 1


def _label(change: dict, data: dict) -> str:
    kind = change.get("type")
    if kind == "late_payout":
        if change.get("source"):
            return f"{change['source']} pays {_days_text(change['days'])} late"
        return f"Payouts arrive {_days_text(change['days'])} late"
    if kind in ("volume_change", "scale_income"):
        pct, up = _pct_text(change["factor"])
        what = "Payout volume" if change.get("applies_to") == "payouts" else "Income"
        return f"{what} {'up' if up else 'down'} {pct}%"
    if kind in ("add_income", "add_expense"):
        fallback = "One-time income" if kind == "add_income" else "One-time expense"
        name = _short_name(change.get("name")) or fallback
        name = name[0].upper() + name[1:]
        return f"{name} of {_usd(change['amount'])} on {_nice_date(change['date'])}"
    if kind in ("cancel_bill", "delay_bill"):
        bill = _bill(data, change.get("bill_id"))
        name = bill["name"] if bill else str(change.get("bill_id"))
        if kind == "delay_bill":
            return f"{name} delayed {_days_text(change['days'])}"
        if _in_series(data, bill):
            return f"Cancel the {_nice_date(bill['next_due'])} {name} bill"
        return f"Cancel {name}"
    if kind == "delay_client":
        return f"{change['client']} pays {_days_text(change['days'])} late"
    if kind == "lose_client":
        return f"Lose {change['client']}"
    if kind == "delay_invoice":
        return f"Invoice {change['invoice_id']} paid {_days_text(change['days'])} late"
    if kind == "cancel_invoice":
        return f"Invoice {change['invoice_id']} is not paid"
    if kind == "delayed_raise":
        return f"Funding arrives {_days_text(change['days'])} late"
    return "Scenario change"


def _lead(change: dict, data: dict) -> str:
    """Opening clause of the answer: 'If Northgate Payments pays 30 days late'."""
    kind = change.get("type")
    if kind == "late_payout":
        if change.get("source"):
            return f"If {change['source']} pays {_days_text(change['days'])} late"
        return f"If payouts arrive {_days_text(change['days'])} late"
    if kind in ("volume_change", "scale_income"):
        pct, up = _pct_text(change["factor"])
        what = "payout volume" if change.get("applies_to") == "payouts" else "income"
        return f"If {what} {'grows' if up else 'drops'} {pct}%"
    if kind in ("add_income", "add_expense"):
        amount, when = _usd(change["amount"]), _nice_date(change["date"])
        name = _short_name(change.get("name"))
        if name:
            return f"With {_a_or_an(change['amount'])} {amount} {_lower_first(name)} on {when}"
        direction = "coming in" if kind == "add_income" else "going out"
        return f"With an extra {amount} {direction} on {when}"
    if kind in ("cancel_bill", "delay_bill"):
        bill = _bill(data, change.get("bill_id"))
        name = bill["name"] if bill else str(change.get("bill_id"))
        if kind == "delay_bill":
            return f"If {name} is paid {_days_text(change['days'])} later"
        if _in_series(data, bill):
            return f"If you skip the {_nice_date(bill['next_due'])} {name} bill"
        return f"If you cancel {name}"
    if kind == "delay_client":
        return f"If {change['client']} pays {_days_text(change['days'])} late"
    if kind == "lose_client":
        return f"If you lose {change['client']}"
    if kind == "delay_invoice":
        return f"If invoice {change['invoice_id']} is paid {_days_text(change['days'])} late"
    if kind == "cancel_invoice":
        return f"If invoice {change['invoice_id']} is never paid"
    if kind == "delayed_raise":
        return f"If the funding arrives {_days_text(change['days'])} late"
    return "With that change"


# ---------------------------------------------------------------- reading numbers and dates

_NUMBER_WORDS = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fourteen": 14,
    "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "forty-five": 45, "forty five": 45,
    "sixty": 60, "ninety": 90, "a couple of": 2, "a couple": 2, "couple of": 2,
}
_NUMBER_ALT = "|".join(sorted((re.escape(w) for w in _NUMBER_WORDS), key=len, reverse=True))
_UNIT_DAYS = {"day": 1, "week": 7, "wk": 7, "month": 30, "mo": 30, "quarter": 90, "year": 365, "yr": 365}
_DURATION_RE = re.compile(
    rf"(?<![\w$.])(\d+(?:\.\d+)?|{_NUMBER_ALT})\s*-?\s*(day|week|wk|month|mo|quarter|year|yr)s?\b", re.I)
_FORTNIGHT_RE = re.compile(r"\b(?:(a|one|two|three)\s+)?fortnights?\b", re.I)


def _number(text: str) -> Decimal:
    text = text.lower().strip()
    if text in _NUMBER_WORDS:
        return Decimal(_NUMBER_WORDS[text])
    return Decimal(text)


def _parse_days(text: str) -> int | None:
    """'30 days', 'two weeks', 'a month' (30), '30-day' -> whole days."""
    m = _DURATION_RE.search(text)
    if m:
        days = int((_number(m.group(1)) * _UNIT_DAYS[m.group(2).lower()]).to_integral_value(ROUND_HALF_UP))
        return days if days > 0 else None
    m = _FORTNIGHT_RE.search(text)
    if m:
        return 14 * int(_number(m.group(1) or "one"))
    return None


_PERCENT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|percent\b|pct\b|per\s+cent\b)", re.I)

_MULTIPLIERS = {"k": 3, "thousand": 3, "grand": 3, "m": 6, "mm": 6, "mn": 6, "million": 6,
                "b": 9, "bn": 9, "billion": 9}
_MONEY_RES = (
    re.compile(r"\$\s*(\d[\d,]*(?:\.\d+)?)\s*(k|mm|mn|m|bn|b|thousand|million|billion|grand)?\b", re.I),
    re.compile(r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)(?:(k|mm|mn|m|bn)|\s+(thousand|million|billion|grand))\b", re.I),
    re.compile(r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)()\s*(?:dollars|usd|bucks)\b", re.I),
)
_BARE_NUMBER_RE = re.compile(r"(?<![\w.,$-])(\d{1,3}(?:,\d{3})+|\d{4,})(?:\.\d+)?(?![\w%-])")
_DATE_DIGITS_RE = re.compile(r"\b\d{4}-\d{1,2}-\d{1,2}\b|\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b")


def _parse_money(text: str) -> float | None:
    """'$400k', '$1.5M', '$250,000', '400000', '50 thousand' -> dollars."""
    for pattern in _MONEY_RES:
        m = pattern.search(text)
        if m:
            suffix = next((g for g in m.groups()[1:] if g), "")
            return _to_amount(m.group(1), suffix)
    cleaned = _DATE_DIGITS_RE.sub(" ", text)
    for m in _BARE_NUMBER_RE.finditer(cleaned):
        raw = m.group(0)
        if "," not in raw and "." not in raw and 1900 <= int(raw) <= 2100:
            continue  # a year, not an amount
        return _to_amount(raw, "")
    return None


def _to_amount(digits: str, suffix: str) -> float | None:
    try:
        amount = Decimal(digits.replace(",", "").rstrip("."))
    except InvalidOperation:
        return None
    amount = (amount * Decimal(10) ** _MULTIPLIERS.get(suffix.lower(), 0)).quantize(Decimal("0.01"), ROUND_HALF_UP)
    return float(amount) if amount > 0 else None


_MONTHS = {"january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6, "july": 7,
           "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
           "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8, "sept": 9,
           "sep": 9, "oct": 10, "nov": 11, "dec": 12}
_MONTH_ALT = "(" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")\b\.?"
_ISO_RE = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
_MONTH_DAY_RE = re.compile(rf"\b{_MONTH_ALT}\s+(?:the\s+)?(\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s+(\d{{4}})\b)?", re.I)
_DAY_MONTH_RE = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTH_ALT}(?:,?\s+(\d{{4}})\b)?", re.I)
_SLASH_RE = re.compile(r"(?<![\w/])(\d{1,2})/(\d{1,2})(?:/(\d{2}|\d{4}))?(?![\w/])")
_MONTH_ONLY_RE = re.compile(
    rf"\b(?:(end of|late|mid|middle of|early|start of|beginning of)[\s-]+)?(?:the\s+)?{_MONTH_ALT}(?:,?\s+(\d{{4}})\b)?", re.I)
_MAY_LEAD_RE = re.compile(r"\b(?:in|by|during|until|before|after|for|of|this|next|early|late|mid|from|on)\s+(?:the\s+)?$", re.I)
_IN_DURATION_RE = re.compile(
    rf"\bin\s+(\d+|{_NUMBER_ALT})\s+(day|week|month)s?\b|\b(\d+|{_NUMBER_ALT})\s+(day|week|month)s?\s+from\s+(?:now|today)\b", re.I)


def _safe_date(year: int, month: int, day: int) -> date | None:
    if not 1 <= month <= 12 or day < 1:
        return None
    try:
        return date(year, month, min(day, calendar.monthrange(year, month)[1]))
    except (ValueError, OverflowError):
        return None


def _next_occurrence(month: int, day: int, as_of: date) -> date | None:
    """The next such month/day strictly after as_of."""
    for year in (as_of.year, as_of.year + 1):
        d = _safe_date(year, month, day)
        if d and d > as_of:
            return d
    return None


def _parse_date(text: str, as_of: date) -> date | None:
    """A date mentioned in the question. A month/day with no year means the next one after
    as_of. A date with an explicit year is returned as written, even if it is in the past."""
    m = _ISO_RE.search(text)
    if m:
        return _safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = _MONTH_DAY_RE.search(text)
    if m:
        month, day = _MONTHS[m.group(1).lower()], int(m.group(2))
        return _safe_date(int(m.group(3)), month, day) if m.group(3) else _next_occurrence(month, day, as_of)
    m = _DAY_MONTH_RE.search(text)
    if m:
        month, day = _MONTHS[m.group(2).lower()], int(m.group(1))
        return _safe_date(int(m.group(3)), month, day) if m.group(3) else _next_occurrence(month, day, as_of)
    m = _SLASH_RE.search(text)
    if m:
        month, day = int(m.group(1)), int(m.group(2))
        if m.group(3):
            year = int(m.group(3))
            return _safe_date(year + 2000 if year < 100 else year, month, day)
        return _next_occurrence(month, day, as_of)

    lower = text.lower()
    if re.search(r"\b(end of (the |this )?year|year[- ]end)\b", lower):
        return _next_occurrence(12, 31, as_of)
    if re.search(r"\bend of (the |this )?month\b", lower):
        return _next_occurrence(as_of.month, 31, as_of) if as_of.day < calendar.monthrange(as_of.year, as_of.month)[1] \
            else add_months(as_of.replace(day=1), 2) - timedelta(days=1)
    if re.search(r"\bnext month\b", lower):
        return add_months(as_of.replace(day=1), 1)
    if re.search(r"\bnext quarter\b", lower):
        return add_months(as_of.replace(day=1), 3 - (as_of.month - 1) % 3)
    if re.search(r"\bnext year\b", lower):
        return date(as_of.year + 1, 1, 1)
    if re.search(r"\bnext week\b", lower):
        return as_of + timedelta(days=7)
    m = _IN_DURATION_RE.search(text)
    if m:
        count = int(_number(m.group(1) or m.group(3)))
        unit = (m.group(2) or m.group(4)).lower()
        if count > 0:
            return add_months(as_of, count) if unit == "month" else as_of + timedelta(days=count * _UNIT_DAYS[unit])

    for m in _MONTH_ONLY_RE.finditer(text):
        qualifier, name, year = (m.group(1) or "").lower(), m.group(2).lower(), m.group(3)
        if name == "may" and not year and not qualifier and not _MAY_LEAD_RE.search(text[:m.start(2)]):
            continue  # "may" the verb
        month = _MONTHS[name]
        day = 31 if qualifier in ("end of", "late") else 15 if qualifier in ("mid", "middle of") else 1
        if year:
            return _safe_date(int(year), month, day)
        if month == as_of.month and not qualifier:
            return as_of + timedelta(days=1)  # "in December", asked during December
        return _next_occurrence(month, day, as_of)

    if re.search(r"\b(tomorrow|today|right now|immediately|this (week|month))\b", lower):
        return as_of + timedelta(days=1)
    return None


# ---------------------------------------------------------------- matching names in the data

_NAME_NOISE = {"payments", "payment", "card", "network", "inc", "llc", "ltd", "corp", "company",
               "group", "bank", "the", "and", "services", "service", "solutions", "systems"}
_BILL_NOISE = {"fee", "fees", "check", "checks", "program", "bill", "bills", "cost", "costs",
               "monthly", "service", "services", "payment", "payments", "subscription", "plan",
               "expense", "expenses", "charge", "charges", "the", "our", "and", "for", "one", "time"}


def _words(text: str) -> list[str]:
    """Lowercase words, with a plain trailing 's' removed so 'checks' matches 'check'."""
    return [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w
            for w in re.findall(r"[a-z0-9]+", text.lower())]


def _match_name(question: str, names: list[str]) -> str | None:
    """The name from `names` that the question mentions: the full name, or a distinctive
    word of it ('Northgate' for 'Northgate Payments') that no other name shares."""
    lower = question.lower()
    for name in sorted(names, key=len, reverse=True):
        if len(name) >= 2 and re.search(rf"(?<!\w){re.escape(name.lower())}(?!\w)", lower):
            return name
    asked = set(_words(question))
    hits = []
    for name in names:
        own = {w for w in _words(name) if len(w) >= 4 and w not in _NAME_NOISE}
        others = {w for other in names if other != name for w in _words(other)}
        if (own - others) & asked:
            hits.append(name)
    return hits[0] if len(hits) == 1 else None


def _loose_match(wanted: str, names: list[str]) -> str | None:
    """Case-insensitive, substring either way. Used for names coming back from the agent."""
    wanted = (wanted or "").strip().lower()
    if len(wanted) < 2:
        return None
    for name in names:
        if name.lower() == wanted:
            return name
    for name in names:
        if wanted in name.lower() or name.lower() in wanted:
            return name
    return None


def _sources(data: dict) -> list[str]:
    return sorted({p["source"] for p in data.get("payouts", []) if isinstance(p.get("source"), str)})


def _clients(data: dict) -> list[str]:
    return sorted({i["client"] for key in ("invoices", "recurring_income")
                   for i in data.get(key, []) if isinstance(i.get("client"), str)})


def _primary_source(data: dict, context: dict) -> str | None:
    """The primary processor, spelled as in the data; None (all payouts) if it is not there."""
    primary = context.get("primary_processor")
    if isinstance(primary, str):
        for source in _sources(data):
            if source.lower() == primary.strip().lower():
                return source
    return None


def _match_bill(question: str, data: dict, as_of: date) -> dict | None:
    """The bill the question clearly names, or None. Repeating bills win over dated ones;
    among dated bills with the same name, the next one due."""
    asked = set(_words(question))
    best, best_key = None, None
    for bill in data.get("recurring_bills", []):
        try:
            due = date.fromisoformat(bill["next_due"])
            name, bill_id = str(bill["name"]), str(bill["id"])
        except (KeyError, TypeError, ValueError):
            continue
        one_time = bill.get("frequency") == "one_time"
        if one_time and due <= as_of:
            continue
        name_words = {w for w in _words(name) if len(w) >= 3 and w not in _BILL_NOISE}
        id_words = {w for w in _words(bill_id) if len(w) >= 3 and not w.isdigit() and w not in _BILL_NOISE}
        matched = name_words & asked
        score = len(matched) / len(name_words) if name_words else 0.0
        if id_words & asked:
            score = max(score, 1.0)
        if score < 0.5:
            continue
        key = (score, not one_time, -due.toordinal())
        if best_key is None or key > best_key:
            best, best_key = bill, key
    return best


# ---------------------------------------------------------------- built-in rules

_LATE_RE = re.compile(r"\b(late|later|delay\w*|behind|slow\w*|held|hold\w*|overdue|stall\w*|slip\w*|"
                      r"push\w*|postpon\w+|defer\w*)\b", re.I)
_PAYOUT_SUBJECT_RE = re.compile(r"\b(processors?|pay-?outs?|settlements?|deposits?|acquirers?|psp)\b", re.I)
_WEAK_PAYOUT_SUBJECT_RE = re.compile(r"\bpayments?\b", re.I)
_RAISE_SUBJECT_RE = re.compile(r"\b(raise|round|funding|fundraise|financing|investment|bridge|seed|series [a-e])\b", re.I)
_CANCEL_RE = re.compile(r"\b(cancel\w*|cut|cuts|cutting|drop|drops|dropping|dropped|paus\w+|stop\w*|remov\w+|"
                        r"eliminat\w+|get rid of|kill\w*|terminat\w+|skip\w*|ditch\w*|scrap\w*)\b", re.I)
_MOVE_RE = re.compile(r"\b(delay\w*|postpon\w+|push\w*|defer\w*|moved?|moves|moving|late|later)\b", re.I)
_LOSE_RE = re.compile(r"\b(lose|loses|losing|lost|churn\w*|leaves?|leaving|drop\w*|fire|cancel\w*|"
                      r"walks?|goes away|stops? paying)\b", re.I)
_DOWN_RE = re.compile(r"\b(drop\w*|fall\w*|fell|declin\w*|decreas\w*|down|dip\w*|shrink\w*|shrunk|lose|loses|"
                      r"lost|lower|less|reduc\w*|slump\w*|sink\w*|sank|slow\w*|cut|cuts|worse|tank\w*|"
                      r"plung\w*|halv\w*|half)\b", re.I)
_UP_RE = re.compile(r"\b(grow\w*|grew|rises?|risen|rising|rose|increas\w*|up|jump\w*|climb\w*|gain\w*|more|"
                    r"higher|improv\w*|boost\w*|surg\w*|doubl\w*|expand\w*)\b", re.I)
_VOLUME_SUBJECT_RE = re.compile(r"\b(volumes?|revenues?|income|sales|pay-?outs?|payments?|tpv|processing|"
                                r"transactions?|business|receipts|inflows?|top[- ]line|demand|bookings|"
                                r"customers|usage)\b", re.I)
_COST_SUBJECT_RE = re.compile(r"\b(costs?|expenses?|spend|spending|bills?|fees?|payroll|burn|salar\w+|rent|"
                              r"prices?|headcount|wages|opex|overheads?)\b", re.I)
_SAVING_RE = re.compile(r"\b(cut|cuts|cutting|sav\w+|reduc\w+|trim\w*|slash\w*|lower\w*)\b", re.I)
_SPEND_VERB_RE = re.compile(r"\b(spend\w*|spent|buy\w*|bought|purchas\w+|hir\w+|owe\w*|repay\w*|pay off|pay back|"
                            r"pay(?:s|ing)?(?!\s+us\b)|paid(?!\s+us\b))\b", re.I)
_INCOME_RE = re.compile(r"\b(rais\w+|bridge|round|funding|fundrais\w*|grants?|loans?|invest(?:ment|ments|or|ors)|"
                        r"financing|capital|seed|series [a-e]|receiv\w+|refund\w*|land\w*|win|wins|won|"
                        r"secur\w+|clos\w+|inject\w*|collect\w*|borrow\w*|credit line|line of credit|"
                        r"comes? in|coming in|bring in|pays us|paid us|deal|income|revenue)\b", re.I)
_COST_NOUN_RE = re.compile(r"\b(costs?|expens\w+|fees?|fine[ds]?|penalt\w+|charg\w+|bill(?:ed|s)?|audit\w*|tax\w*|"
                           r"lawsuit|settle\w*|invoice from)\b", re.I)
_GOT_RE = re.compile(r"\b(get|gets|got|getting)\b", re.I)
_REPEATING_RE = re.compile(r"\b(a|per|each|every)\s+(month|year|week|quarter)\b|\b(monthly|annually|yearly|weekly)\b|/\s*(mo|month|yr|year)\b", re.I)

_INCOME_NAMES = (
    (r"\bbridge loan\b", "Bridge loan"), (r"\bbridge\b", "Bridge round"), (r"\bseed\b", "Seed round"),
    (r"\bseries ([a-e])\b", "Series {0} round"), (r"\b(funding )?round\b", "Funding round"),
    (r"\bgrants?\b", "Grant"), (r"\b(credit line|line of credit)\b", "Credit line"),
    (r"\bloans?\b", "Loan"), (r"\binvestments?\b", "Investment"), (r"\brefunds?\b", "Refund"),
    (r"\b(rais\w+|funding|fundrais\w*|financing|capital)\b", "Raise"),
)
_NAME_END = r"(?=\s+(?:in|on|by|next|this|before|after|at|around|tomorrow|today|from|starting|for|of|worth|costing)\b|\s*[?.!,;]|\s*$)"
_NAME_BODY = r"(?P<n>[A-Za-z][A-Za-z&\- ]{1,40}?)"
_ARTICLE = r"(?:(?:an?|the|our|some|another|new)\s+)*"
_EXPENSE_NAME_RES = (
    re.compile(rf"\b(?:spend\w*|spent|pay\w*|paid)\b.*?\bon\s+{_ARTICLE}{_NAME_BODY}{_NAME_END}", re.I),
    re.compile(rf"\$\s*[\d,.]+\s*(?:k|mm|m|million|thousand)?\s+(?:for\s+|on\s+)?{_ARTICLE}{_NAME_BODY}{_NAME_END}", re.I),
    re.compile(rf"\bfor\s+{_ARTICLE}{_NAME_BODY}{_NAME_END}", re.I),
    re.compile(rf"\b(?:buy\w*|bought|purchas\w+)\s+{_ARTICLE}{_NAME_BODY}{_NAME_END}", re.I),
)
_HIRE_NAME_RE = re.compile(rf"\bhir\w+\s+{_ARTICLE}{_NAME_BODY}{_NAME_END}", re.I)
_NOT_A_NAME = {"expense", "expenses", "cost", "costs", "bill", "payment", "charge", "one-time expense",
               "it", "that", "this", "them", "us", "month", "year", "week", "extra", "more"}


def _income_name(text: str) -> str:
    for pattern, name in _INCOME_NAMES:
        m = re.search(pattern, text, re.I)
        if m:
            return name.format(*(g.upper() if g else "" for g in m.groups()))
    return "One-time income"


def _expense_name(text: str) -> str:
    m = _HIRE_NAME_RE.search(text)
    candidates = [m.group("n").strip() + " hire"] if m else []
    for pattern in _EXPENSE_NAME_RES:
        m = pattern.search(text)
        if m:
            candidates.append(m.group("n").strip())
    for name in candidates:
        first = name.split()[0].lower().rstrip(".")
        if name.lower() in _NOT_A_NAME or first in _MONTHS or first in ("next", "of", "a", "an", "the"):
            continue
        if _short_name(name):
            return name[0].upper() + name[1:]
    return "One-time expense"


def _direction(text: str, near: int) -> str | None:
    """'down' or 'up': whichever direction word sits closest to the percentage."""
    def distance(pattern):
        return min((abs(m.start() - near) for m in pattern.finditer(text)), default=None)
    down, up = distance(_DOWN_RE), distance(_UP_RE)
    if down is None and up is None:
        return None
    if up is None or (down is not None and down <= up):
        return "down"
    return "up"


def _volume(pct: Decimal, direction: str, data: dict) -> dict | None:
    if pct <= 0 or (direction == "down" and pct > 100):
        return None
    factor = 1 + pct / 100 if direction == "up" else 1 - pct / 100
    return {"type": "volume_change", "factor": float(factor),
            "applies_to": "payouts" if data.get("payouts") else "all"}


def _late_payout(days: int, source: str | None) -> dict:
    change = {"type": "late_payout", "days": days}
    if source:
        change["source"] = source
    return change


def _biggest_payer(data: dict) -> str | None:
    """The client owed the most across unpaid invoices; None when there are none."""
    owed: dict[str, float] = {}
    for invoice in data.get("invoices", []):
        if invoice.get("status") == "unpaid" and isinstance(invoice.get("client"), str):
            owed[invoice["client"]] = owed.get(invoice["client"], 0.0) + float(invoice.get("amount") or 0)
    return max(sorted(owed), key=owed.get) if owed else None


def _fit_data(change: dict, data: dict) -> dict:
    """A late-payout change on data that has no payouts (an upload lists expected money in
    as invoices) becomes the same delay for the named payer, or for the biggest one."""
    if change.get("type") != "late_payout" or data.get("payouts"):
        return change
    client = _loose_match(str(change.get("source") or ""), _clients(data)) or _biggest_payer(data)
    return {"type": "delay_client", "client": client, "days": change["days"]} if client else change


def _parse(question: str, data: dict, context: dict, as_of: date) -> dict | None:
    """One question, on its own, to a rule result:
    {"change": {...}, "explicit": bool, "notes": [...]}, {"error": "..."} or None.
    `explicit` is False when the question names no subject ("what about 60 days late?")."""
    days = _parse_days(question)
    late = bool(_LATE_RE.search(question))
    pct_match = _PERCENT_RE.search(question)
    money = _parse_money(question)
    source = _match_name(question, _sources(data))
    client = _match_name(question, _clients(data))

    def found(change, explicit=True, notes=()):
        return {"change": change, "explicit": explicit, "notes": list(notes)}

    # Payouts arriving late, with the processor or a payout source named.
    if late and days and (source or _PAYOUT_SUBJECT_RE.search(question)):
        return found(_late_payout(days, source or _primary_source(data, context)))

    # A named client pays late or goes away.
    if client:
        if late and days:
            return found({"type": "delay_client", "client": client, "days": days})
        if _LOSE_RE.search(question) and not pct_match and money is None:
            return found({"type": "lose_client", "client": client})

    # A funding round that slips.
    if late and days and money is None and _RAISE_SUBJECT_RE.search(question):
        return found({"type": "delayed_raise", "days": days})

    # A cost that moves or goes away.
    bill = _match_bill(question, data, as_of)
    if bill and days and not pct_match and money is None and (late or _MOVE_RE.search(question)):
        return found({"type": "delay_bill", "bill_id": bill["id"], "days": days})
    if _CANCEL_RE.search(question) and not pct_match and money is None:
        if bill:
            notes = []
            if _in_series(data, bill):
                notes.append(f"{bill['name']} is listed one bill at a time, so this removes only that one.")
            return found({"type": "cancel_bill", "bill_id": bill["id"]}, notes=notes)
        if not _VOLUME_SUBJECT_RE.search(question) and not days:
            names = list(dict.fromkeys(str(b.get("name")) for b in data.get("recurring_bills", []) if b.get("name")))
            known = f" Costs I can see: {', '.join(names[:6])}." if names else ""
            return {"error": "I couldn't find a cost with that name." + known}

    # Volume up or down by a percentage.
    if not _COST_SUBJECT_RE.search(question) and not bill:
        subject = bool(_VOLUME_SUBJECT_RE.search(question))
        if pct_match:
            direction = _direction(question, pct_match.start())
            if direction:
                change = _volume(Decimal(pct_match.group(1)), direction, data)
                if change:
                    return found(change, explicit=subject)
        elif subject and money is None:
            if re.search(r"\b(halv\w+|by half|in half|cut in half)\b", question, re.I):
                return found(_volume(Decimal(50), "down", data))
            if re.search(r"\bdoubl\w+\b", question, re.I):
                return found(_volume(Decimal(100), "up", data))

    # One-time money in or out.
    if money is not None and not pct_match:
        spending = bool(_SPEND_VERB_RE.search(question))
        if spending or not _INCOME_RE.search(question):
            if not (spending or _COST_NOUN_RE.search(question)):
                kind = "add_income" if _GOT_RE.search(question) and not _SAVING_RE.search(question) else None
            else:
                kind = "add_expense"
        else:
            kind = "add_income"
        if kind == "add_expense" and not spending and _SAVING_RE.search(question):
            kind = None  # "cut $20k of costs" is a saving, not a new cost
        if kind:
            when = _parse_date(question, as_of)
            if when is not None and when <= as_of:
                return {"error": f"{_nice_date(when)} has already passed in this forecast, which starts "
                                 f"after {_nice_date(as_of)}. Try a later date."}
            when = when or as_of + timedelta(days=1)
            name = _income_name(question) if kind == "add_income" else _expense_name(question)
            notes = []
            if _REPEATING_RE.search(question):
                notes.append(f"I can only add one-time amounts, so this counts {_usd(money)} once.")
            return found({"type": kind, "amount": money, "date": when.isoformat(), "name": name}, notes=notes)

    # "30 days late" with nothing named: assume payouts.
    if late and days:
        return found(_late_payout(days, _primary_source(data, context)),
                     explicit=bool(_WEAK_PAYOUT_SUBJECT_RE.search(question)))
    return None


def _follow_up(question: str, previous: dict, data: dict, as_of: date) -> dict | None:
    """'What about 60 days?' after a late-payout question: same change, new number."""
    kind = previous.get("type")
    change = {k: v for k, v in previous.items() if k != "label"}
    if kind in _DELAY_TYPES:
        days = _parse_days(question)
        if days:
            change["days"] = days
            return change
    elif kind in ("volume_change", "scale_income"):
        m = _PERCENT_RE.search(question)
        if m:
            try:
                was_up = Decimal(str(previous.get("factor"))) > 1
            except InvalidOperation:
                was_up = False
            direction = _direction(question, m.start()) or ("up" if was_up else "down")
            new = _volume(Decimal(m.group(1)), direction, data)
            if new:
                change["factor"] = new["factor"]
                return change
    elif kind in ("add_income", "add_expense"):
        money, when = _parse_money(question), _parse_date(question, as_of)
        if money is not None:
            change["amount"] = money
        if when is not None and when > as_of:
            change["date"] = when.isoformat()
        if money is not None or (when is not None and when > as_of):
            return change
    return None


def _previous_change(question: str, history, applied: list[dict], data: dict, context: dict, as_of: date) -> dict | None:
    """The change a follow-up leans on: the last one applied, else the last question asked."""
    if applied:
        return applied[-1]
    turns = [t.get("content") for t in history or []
             if isinstance(t, dict) and t.get("role") == "user" and isinstance(t.get("content"), str)]
    if turns and turns[-1].strip() == question.strip():
        turns.pop()  # the current question, if the caller already logged it
    for content in reversed(turns[-5:]):
        parsed = _parse(content, data, context, as_of)
        if parsed and parsed.get("change"):
            return parsed["change"]
    return None


def _rules(question: str, history, applied: list[dict], data: dict, context: dict, as_of: date) -> dict | None:
    parsed = _parse(question, data, context, as_of)
    if parsed and (parsed.get("error") or parsed.get("explicit")):
        return parsed
    previous = _previous_change(question, history, applied, data, context, as_of)
    if previous:
        change = _follow_up(question, previous, data, as_of)
        if change:
            return {"change": change, "explicit": True, "notes": [], "follow_up": True}
    return parsed


# ---------------------------------------------------------------- agent output -> engine change

def _from_agent(model_change, data: dict, context: dict, as_of: date) -> dict | None:
    """Map the team's ScenarioChange (late_payment / one_time_expense) to an engine change.
    None when it is missing the number it needs."""
    if isinstance(model_change, dict):
        raw = dict(model_change)
    else:
        dump = getattr(model_change, "model_dump", None) or getattr(model_change, "dict", None)
        if not callable(dump):
            return None
        raw = dict(dump())
    kind = getattr(raw.get("type"), "value", raw.get("type"))

    if kind == "late_payment":
        try:
            days = int(raw.get("days_late"))
        except (TypeError, ValueError):
            return None
        if days <= 0:
            return None
        invoice_id = str(raw.get("invoice_id") or "").strip().lower()
        for invoice in data.get("invoices", []):
            if invoice_id and str(invoice.get("id", "")).lower() == invoice_id:
                return {"type": "delay_invoice", "invoice_id": invoice["id"], "days": days}
        client = str(raw.get("client") or "")
        source = _loose_match(client, _sources(data))
        if source:
            return _late_payout(days, source)
        known_client = _loose_match(client, _clients(data))
        if known_client:
            return {"type": "delay_client", "client": known_client, "days": days}
        return _late_payout(days, _primary_source(data, context))

    if kind == "one_time_expense":
        try:
            amount = Decimal(str(raw.get("amount"))).quantize(Decimal("0.01"), ROUND_HALF_UP)
        except (InvalidOperation, TypeError, ValueError):
            return None
        if not amount.is_finite() or amount <= 0:
            return None
        when = raw.get("date")
        try:
            when = when if isinstance(when, date) else date.fromisoformat(str(when))
        except (TypeError, ValueError):
            when = None
        if when is None or when <= as_of:
            when = as_of + timedelta(days=1)  # the forecast only counts days after as_of
        name = " ".join(str(raw.get("description") or "").split())[:60] or "One-time expense"
        return {"type": "add_expense", "amount": float(amount), "date": when.isoformat(), "name": name}
    return None


# ---------------------------------------------------------------- the model reader

_FREQUENCY_TEXT = {"weekly": "weekly", "biweekly": "every two weeks", "monthly": "monthly",
                   "quarterly": "quarterly", "annual": "yearly", "yearly": "yearly"}


def _runway_text(report: dict) -> str:
    if report.get("cash_out_date"):
        return (f"{_months_text(report['months_of_runway'])} months; operating cash runs out on "
                f"{_nice_date(report['cash_out_date'])}")
    return f"operating cash lasts more than {report['max_months']} months"


def _open_items(items: list[dict]) -> list[dict]:
    return [i for i in items if i.get("status") not in ("paid", "received", "closed")]


def _sheet(data: dict, applied: list[dict], context: dict, as_of: date) -> str:
    """The loaded data as text for the model reader. Figures are written the way answers
    write them, so a reply that quotes one can be checked against this sheet."""
    lines = [f"As of: {_nice_date(as_of)} ({as_of.isoformat()}). The forecast covers the days after this date."]
    if context.get("company"):
        lines.append(f"Company: {context['company']}")
    lines.append(f"Operating cash: {_usd(data.get('starting_balance', 0))} (customer funds are held "
                 "separately and are never part of this)")
    try:
        lines.append(f"Runway with no changes: {_runway_text(calculate_runway(data))}")
    except Exception:
        pass

    primary = _primary_source(data, context)
    sources = []
    for name in _sources(data):
        upcoming = sorted(str(p.get("scheduled_date")) for p in _open_items(data.get("payouts", []))
                          if p.get("source") == name and p.get("scheduled_date"))
        tag = " (primary processor)" if name == primary else ""
        nxt = f", next scheduled {_nice_date(upcoming[0])}" if upcoming else ", none scheduled"
        sources.append(f'"{name}"{tag}{nxt}')
    lines.append("Payout sources: " + ("; ".join(sources) if sources else "none"))

    invoices = _open_items(data.get("invoices", []))
    if invoices:
        lines.append("Open invoices:")
        lines.extend(f'- id={i.get("id")} client "{i.get("client")}" {_usd(i.get("amount", 0))} '
                     f'due {_nice_date(i["due_date"])}' for i in invoices[:20] if i.get("due_date"))
    else:
        lines.append("Open invoices: none")
    retainers = data.get("recurring_income", [])
    if retainers:
        lines.append("Recurring income: " + "; ".join(
            f'"{r.get("client")}" {_usd(r.get("amount", 0))} {r.get("frequency", "")}'.strip() for r in retainers[:10]))

    lines.append("Costs:")
    series: dict[str, list[dict]] = {}
    for bill in data.get("recurring_bills", []):
        if bill.get("frequency") == "one_time" and _in_series(data, bill):
            series.setdefault(bill["name"], []).append(bill)
            continue
        how = _FREQUENCY_TEXT.get(bill.get("frequency"), "once")
        kind = f", {bill['category']}" if bill.get("category") else ""
        lines.append(f'- id={bill.get("id")} "{bill.get("name")}" {_usd(bill.get("amount", 0))} {how}{kind}, '
                     f'next due {_nice_date(bill["next_due"])}')
    for name, bills in series.items():
        ahead = sorted((b for b in bills if str(b.get("next_due")) > as_of.isoformat()), key=lambda b: b["next_due"])
        shown = "; ".join(f'id={b["id"]} {_usd(b["amount"])} due {_nice_date(b["next_due"])}' for b in ahead[:4])
        lines.append(f'- series "{name}", billed as a separate bill each time, amounts vary. Next: {shown}')

    raises = _open_items(data.get("raises", []))
    lines.append("Funding rounds in the data: " + ("; ".join(
        f'{r.get("name") or r.get("id")} {_usd(r.get("amount", 0))} expected '
        f'{_nice_date(r.get("expected_date") or r.get("date"))}' for r in raises
        if r.get("expected_date") or r.get("date")) or "none"))

    if applied:
        lines.append("Changes already applied to the forecast, oldest first:")
        for n, change in enumerate(applied, 1):
            fields = ", ".join(f"{k}={v}" for k, v in change.items())
            lines.append(f"{n}. {_label(change, data)} ({fields})")
        try:
            current = data
            for change in applied:
                current = apply_scenario(current, change)
            lines.append(f"Runway with those changes: {_runway_text(calculate_runway(current))}")
        except Exception:
            pass
    else:
        lines.append("Changes already applied to the forecast: none")
    return "\n".join(lines)


def _whole_days(value) -> int | None:
    try:
        days = int(value)
    except (TypeError, ValueError):
        return None
    return days if 0 < days <= 3650 else None


def _named(wanted, names: list[str]) -> str | None:
    """A dataset name the model's target refers to: exact (any case) first, then a loose match."""
    wanted = " ".join(str(wanted or "").split())
    if not wanted:
        return None
    for name in names:
        if name.lower() == wanted.lower():
            return name
    return _loose_match(wanted, names)


def _find_bill(target, data: dict, as_of: date) -> dict | None:
    """The bill the model pointed at: by id, else the next one due with that name."""
    target = " ".join(str(target or "").split())
    if not target:
        return None
    bills = data.get("recurring_bills", [])
    for bill in bills:
        if str(bill.get("id", "")).lower() == target.lower():
            return bill
    name = _named(target, list(dict.fromkeys(str(b.get("name")) for b in bills if b.get("name"))))
    if not name:
        return None
    same = sorted((b for b in bills if b.get("name") == name), key=lambda b: str(b.get("next_due")))
    ahead = [b for b in same if str(b.get("next_due")) > as_of.isoformat()]
    return (ahead or same)[0]


def _from_model(raw: dict, question: str, data: dict, context: dict, as_of: date) -> dict | None:
    """The model reader's fields as a rule-style result: {"change", "notes"} or {"error"}.
    None when a field the change needs is missing or not usable. Nothing is taken on trust:
    names and ids must exist in the dataset, and numbers must be in range."""
    kind = raw.get("type")
    days = _whole_days(raw.get("days"))
    notes: list[str] = []
    change: dict | None = None

    if kind == "late_payout":
        if not days:
            return None
        target = str(raw.get("target") or "").strip()
        if target.upper() == "ALL":
            change = _late_payout(days, None)
        else:
            change = _late_payout(days, _named(target, _sources(data)) or _primary_source(data, context))

    elif kind == "volume_change":
        try:
            pct = Decimal(str(raw.get("percent")))
        except (InvalidOperation, TypeError, ValueError):
            return None
        if not pct.is_finite() or pct == 0:
            return None
        change = _volume(abs(pct), "up" if pct > 0 else "down", data)

    elif kind == "delayed_raise":
        if not days:
            return None
        change = {"type": "delayed_raise", "days": days}

    elif kind in ("delay_client", "lose_client"):
        client = _named(raw.get("target"), _clients(data))
        if not client:
            # "Our biggest customer" on processor-style data usually means the processor.
            source = _named(raw.get("target"), _sources(data))
            if kind == "delay_client" and days and source:
                change = _late_payout(days, source)
            else:
                known = ", ".join(_clients(data)[:6])
                return {"error": "I couldn't find that client in this data."
                                 + (f" Clients I can see: {known}." if known else "")}
        elif kind == "delay_client":
            if not days:
                return None
            change = {"type": "delay_client", "client": client, "days": days}
        else:
            change = {"type": "lose_client", "client": client}

    elif kind in ("delay_invoice", "cancel_invoice"):
        wanted = str(raw.get("target") or "").strip().lower()
        invoice = next((i for i in _open_items(data.get("invoices", []))
                        if str(i.get("id", "")).lower() == wanted), None)
        if not invoice:
            return {"error": "I couldn't find an open invoice with that id in this data."}
        if kind == "delay_invoice":
            if not days:
                return None
            change = {"type": "delay_invoice", "invoice_id": invoice["id"], "days": days}
        else:
            change = {"type": "cancel_invoice", "invoice_id": invoice["id"]}

    elif kind in ("delay_bill", "cancel_bill"):
        bill = _find_bill(raw.get("target"), data, as_of)
        if not bill:
            names = list(dict.fromkeys(str(b.get("name")) for b in data.get("recurring_bills", []) if b.get("name")))
            return {"error": "I couldn't find a cost with that name."
                             + (f" Costs I can see: {', '.join(names[:6])}." if names else "")}
        if kind == "delay_bill":
            if not days:
                return None
            change = {"type": "delay_bill", "bill_id": bill["id"], "days": days}
        else:
            change = {"type": "cancel_bill", "bill_id": bill["id"]}
            if _in_series(data, bill):
                notes.append(f"{bill['name']} is listed one bill at a time, so this removes only that one.")

    elif kind in ("add_expense", "add_income"):
        try:
            amount = Decimal(str(raw.get("amount"))).quantize(Decimal("0.01"), ROUND_HALF_UP)
        except (InvalidOperation, TypeError, ValueError):
            return None
        if not amount.is_finite() or amount <= 0:
            return None
        when = None
        if raw.get("date"):
            try:
                when = date.fromisoformat(str(raw["date"]))
            except ValueError:
                when = None
        if when is not None and when <= as_of:
            return {"error": f"{_nice_date(when)} has already passed in this forecast, which starts "
                             f"after {_nice_date(as_of)}. Try a later date."}
        when = when or as_of + timedelta(days=1)
        fallback = "One-time income" if kind == "add_income" else "One-time expense"
        name = _short_name(" ".join(str(raw.get("name") or "").split())[:60]) or fallback
        change = {"type": kind, "amount": float(amount), "date": when.isoformat(), "name": name}

    if not change:
        return None
    left_out = llm_ask.tidy(str(raw.get("left_out") or "")).rstrip(".")
    if left_out and len(left_out) <= 120 and llm_ask.figures_ok(left_out, question):
        notes.append(f"Not included here: {left_out}.")
    return {"change": change, "notes": notes}


def _model_reply(raw: dict, question: str, sheet: str) -> str | None:
    """The model's own reply to a question that is not a scenario, if its figures all come
    from the sheet (or the question itself)."""
    reply = llm_ask.tidy(str(raw.get("reply") or ""))
    if not reply or len(reply) > 420 or not llm_ask.figures_ok(reply, sheet, question, HELP):
        return None
    return reply


def _flow(name, amount) -> str:
    """'Payroll $64,817.42 out': the engine's signed amount, shown with a direction word."""
    return f"{name} {_usd(abs(Decimal(str(amount))))} {'out' if amount < 0 else 'in'}"


def _day_events(run_forecast: dict, day) -> str:
    for point in run_forecast.get("daily", []):
        if point.get("date") == day:
            return "; ".join(_flow(e.get("name"), e.get("amount", 0)) for e in point.get("events", [])[:6])
    return ""


def _note_facts(change: dict, data: dict, run: dict, answer: str) -> str:
    """What the model may draw on for its note: engine output only, formatted as answers are."""
    after, before = run["forecast"], run["forecast_before"]
    days = after["horizon_days"]
    lines = [
        f"Change run: {_label(change, data)}",
        f"Headline the person has already read: {answer}",
        f"Runway with no changes at all: {_runway_text(run['baseline'])}",
        f"Runway with this change: {_runway_text(run['after'])}",
        f"Next {days} days with this change: lowest balance {_usd(after['lowest_balance'])} on "
        f"{_nice_date(after['lowest_date'])}; balance at the end {_usd(after['ending_balance'])}",
        f"Next {days} days before this change: lowest balance {_usd(before['lowest_balance'])} on "
        f"{_nice_date(before['lowest_date'])}; balance at the end {_usd(before['ending_balance'])}",
    ]
    if after.get("goes_below_zero") and after.get("first_negative_date"):
        first = after["first_negative_date"]
        lines.append(f"With this change the balance first goes below zero on {_nice_date(first)}")
        events = _day_events(after, first)
        if events:
            lines.append(f"Money moving on {_nice_date(first)}: {events}")
    else:
        lines.append(f"With this change the balance stays above zero for the next {days} days")
    events = _day_events(after, after["lowest_date"])
    if events and after["lowest_date"] != after.get("first_negative_date"):
        lines.append(f"Money moving on {_nice_date(after['lowest_date'])}: {events}")
    outflows = [(e.get("amount", 0), e.get("name"), p["date"]) for p in after.get("daily", [])
                for e in p.get("events", []) if e.get("amount", 0) < 0]
    outflows.sort(key=lambda item: item[0])
    seen, largest = set(), []
    for amount, name, day in outflows:
        if name not in seen:
            seen.add(name)
            largest.append(f"{_flow(name, amount)} on {_nice_date(day)}")
        if len(largest) == 5:
            break
    if largest:
        lines.append(f"Largest payments out in the next {days} days: " + "; ".join(largest))
    lines.append("Customer funds are held separately and are not part of any of these figures.")
    return "\n".join(lines)


def _note_on() -> bool:
    return os.environ.get("ASK_MODEL_NOTE", "").strip().lower() not in llm_ask.OFF_VALUES


# ---------------------------------------------------------------- running the forecast

def _friendly_engine_error(message: str) -> str:
    m = re.match(r"no payouts from '(.*)' \(known sources: (.*)\)", message)
    if m:
        known = "" if m.group(2) == "none" else f" Payout sources in this data: {m.group(2)}."
        return f"I couldn't find any payouts from {m.group(1)}.{known}"
    if message.startswith("no payouts to delay"):
        return "There are no payouts in this data to delay."
    if message.startswith("no raises to delay"):
        return "There is no funding round in this data to delay."
    m = re.match(r"no client named '(.*)' \(known: (.*)\)", message)
    if m:
        known = f" Clients in this data: {m.group(2)}." if m.group(2) else ""
        return f"I couldn't find a client called {m.group(1)}.{known}"
    if message.startswith("no bill with id"):
        return "I couldn't find that cost in this data."
    if message.startswith("no raise with id"):
        return "I couldn't find that funding round in this data."
    if message.startswith("no invoice with id"):
        return "I couldn't find that invoice in this data."
    text = message.strip().rstrip(".")
    return f"I couldn't apply that change: {text}." if text else "I couldn't apply that change."


_TARGET_KEYS = ("source", "payout_id", "raise_id", "invoice_id", "client", "bill_id", "applies_to", "name")


def replaced_index(applied: list[dict], change: dict) -> int | None:
    """Index of an earlier change that this one supersedes: same type aimed at the same thing.

    Asking "30 days late" and then "what about 60 days?" means 60 days, not 90, so the
    newer change takes the older one's place instead of stacking on it.
    """
    for i in range(len(applied) - 1, -1, -1):
        earlier = applied[i]
        if earlier.get("type") == change.get("type") and all(
                earlier.get(key) == change.get(key) for key in _TARGET_KEYS):
            return i
    return None


def _run(data: dict, applied: list[dict], change: dict) -> dict:
    """Engine output for the answer. Raises ValueError if the engine rejects the change."""
    current, counted = data, 0
    for earlier in applied:
        try:
            current = apply_scenario(current, earlier)
            counted += 1
        except (ValueError, TypeError, KeyError):
            continue  # an earlier change the engine no longer accepts is left out
    after = apply_scenario(current, change)
    return {
        "baseline": calculate_runway(data),
        "current": calculate_runway(current) if counted else None,
        "after": calculate_runway(after),
        "forecast": forecast(after, FORECAST_DAYS),
        "forecast_before": forecast(current, FORECAST_DAYS),
        "earlier": counted,
    }


def _template(change: dict, data: dict, run: dict, notes: list[str]) -> str:
    """The answer, built only from engine numbers."""
    base, after, f90, earlier = run["baseline"], run["after"], run["forecast"], run["earlier"]
    before = run["current"] or base
    a, b, c = base["cash_out_date"], after["cash_out_date"], before["cash_out_date"]
    limit = f"more than {after['max_months']} months"
    lead = _lead(change, data)
    tag = "the earlier changes" if earlier > 1 else "the earlier change"
    if earlier and lead.startswith("With "):
        opener = f"With {tag} still applied and {lead[5:]}"
    elif earlier:
        opener = f"With {tag} still applied, {_lower_first(lead)}"
    else:
        opener = lead

    sentences = []
    if b == c:  # this change did not move the date
        still = f"with {tag} still applied, " if earlier else ""
        if b:
            sentences.append(f"{lead}, that doesn't move the cash-out date: {still}operating cash "
                             f"still runs out on {_nice_date(b)}.")
        else:
            sentences.append(f"{lead}, that doesn't change the outlook: {still}operating cash still lasts {limit}.")
    elif b == a:  # only possible with earlier changes: back to where the baseline was
        outcome = f"runs out on {_nice_date(b)}" if b else f"lasts {limit}"
        sentences.append(f"{opener}, operating cash {outcome}, the same as with no changes at all.")
    elif a and b:
        verb = "lasts until" if b > a else "runs out on"
        sentences.append(f"{opener}, operating cash {verb} {_nice_date(b)} instead of {_nice_date(a)}.")
        sentences.append(f"Runway goes from {_months_text(base['months_of_runway'])} to "
                         f"{_months_text(after['months_of_runway'])} months.")
    elif b:
        sentences.append(f"{opener}, operating cash runs out on {_nice_date(b)} instead of lasting {limit}.")
        sentences.append(f"Runway goes from {limit} to {_months_text(after['months_of_runway'])} months.")
    else:
        sentences.append(f"{opener}, operating cash lasts {limit} instead of running out on {_nice_date(a)}.")
        sentences.append(f"Runway goes from {_months_text(base['months_of_runway'])} months to {limit}.")

    if f90.get("goes_below_zero") and f90.get("first_negative_date"):
        sentences.append(f"The balance first goes negative on {_nice_date(f90['first_negative_date'])}, and the "
                         f"lowest point in the next {f90['horizon_days']} days is {_usd(f90['lowest_balance'])} "
                         f"on {_nice_date(f90['lowest_date'])}.")
    sentences.extend(notes)
    return " ".join(sentences)


def _explainer_input(run: dict) -> dict:
    """Compact forecast dict for the team's explain(): the 90-day summary plus runway."""
    f90 = run["forecast"]
    out = {key: f90.get(key) for key in (
        "as_of", "currency", "horizon_days", "starting_balance", "ending_balance", "lowest_balance",
        "lowest_date", "goes_below_zero", "first_negative_date", "warnings")}
    for name, report in (("runway_before", run["baseline"]), ("runway_after", run["after"])):
        out[name] = {"months_of_runway": report["months_of_runway"], "cash_out_date": report["cash_out_date"],
                     "beyond_horizon": report["runway_beyond_horizon"], "max_months": report["max_months"]}
    return out


# ---------------------------------------------------------------- public API

def _not_understood(answer: str = HELP) -> dict:
    return {"understood": False, "answer": answer, "source": "fallback", "change": None}


def _ask(question, history, data, applied, context) -> dict:
    question = question.strip() if isinstance(question, str) else ""
    if not question or not isinstance(data, dict):
        return _not_understood()
    context = context if isinstance(context, dict) else {}
    applied = [{k: v for k, v in c.items() if k != "label"} for c in applied or [] if isinstance(c, dict)]
    history = history if isinstance(history, list) else []
    as_of = date.fromisoformat(str(data.get("as_of") or context.get("as_of")))
    deadline = time.monotonic() + TOTAL_BUDGET_SECONDS

    rule = _rules(question, history, applied, data, context, as_of)
    rule_change = rule.get("change") if rule else None

    # (change, source, notes, the team agent's own model or None), best candidate first.
    candidates = []
    explain = None
    model_error = model_reply = None
    reader = llm_ask.available()
    if reader:
        sheet = _sheet(data, applied, context, as_of)
        turns = [t for t in history if isinstance(t, dict)]
        if turns and turns[-1].get("role") == "user" and str(turns[-1].get("content", "")).strip() == question:
            turns = turns[:-1]  # the current question, if the caller already logged it
        seconds = _timeout_seconds()
        ok, raw = _call_with_timeout(llm_ask.read, question, sheet, turns, timeout=seconds, seconds=seconds + 0.5)
        if ok and isinstance(raw, dict):
            if raw.get("intent") == "scenario":
                try:
                    read = _from_model(raw, question, data, context, as_of)
                except Exception:
                    read = None
                if read and read.get("change"):
                    candidates.append((read["change"], "llm", read["notes"], None))
                elif read:
                    model_error = read.get("error")
            else:
                model_reply = _model_reply(raw, question, sheet)
    else:
        use_agent = (rule is None or (rule_change is not None and rule_change["type"] in _AGENT_CAN_EXPRESS
                                      and not rule.get("follow_up")))
        if use_agent and llm_available():
            translate, explain = _load_agent()
            _set_lookup_rows(data)
            ok, model_change = _call_with_timeout(translate, question)
            mapped = None
            if ok and model_change is not None:
                try:
                    mapped = _from_agent(model_change, data, context, as_of)
                except Exception:
                    mapped = None
            if mapped:
                candidates.append((mapped, "llm", [], model_change))
    if rule_change and not any(c[0] == rule_change for c in candidates):
        candidates.append((rule_change, "fallback", rule.get("notes", []), None))
    if not candidates:
        if model_reply:
            return {"understood": False, "answer": model_reply, "source": "llm", "change": None}
        return _not_understood(model_error or (rule["error"] if rule and rule.get("error") else HELP))

    problem = HELP
    for change, source, notes, model_change in candidates:
        try:
            change = _fit_data(change, data)
            replaces = replaced_index(applied, change)
            kept = [c for i, c in enumerate(applied) if i != replaces]
            run = _run(data, kept, change)
            answer = _template(change, data, run, notes)
            label = _label(change, data)
        except ValueError as err:
            problem = _friendly_engine_error(str(err))
            continue
        except Exception:
            problem = "I couldn't run that through the forecast. " + HELP
            continue
        if source == "llm" and reader and _note_on():
            # A short "why" from the model, after the answer and never instead of it. Kept
            # only if there is time left and every figure in it is one of the facts given.
            seconds = min(NOTE_TIMEOUT_SECONDS, deadline - time.monotonic())
            if seconds >= 2:
                try:
                    facts = _note_facts(change, data, run, answer)
                except Exception:
                    facts = None
                if facts:
                    ok, text = _call_with_timeout(llm_ask.note, question, facts, timeout=seconds, seconds=seconds + 0.5)
                    if ok and isinstance(text, str) and text:
                        answer = f"{answer} {text}"
        elif source == "llm" and explain is not None and _model_explains():
            ok, text = _call_with_timeout(explain, question, _resolved(model_change, change, label),
                                          _explainer_input(run))
            if ok and isinstance(text, str) and text.strip():
                text = re.sub(r"\s*—\s*", ", ", text).replace("–", "-").replace("**", "")
                answer = " ".join(text.split())
        return {"understood": True, "answer": answer, "source": source, "change": {**change, "label": label},
                "replaces": replaces}
    return _not_understood(problem)


def ask(question: str, history: list[dict] | None = None, *, data: dict,
        applied: list[dict] | None = None, context: dict | None = None) -> dict:
    """data    = baseline engine input (late-payout predictions already applied).
    applied = engine-format change dicts already applied before this question (may carry a "label" key).
    context = {"primary_processor": str | None, "as_of": "YYYY-MM-DD", "company": str}
    Returns {"understood": bool, "answer": str, "source": "llm" | "fallback", "change": dict | None}.
    `change` is ONE engine-format scenario change (valid for src.forecast.scenarios.apply_scenario)
    plus a human "label" such as "Northgate Payments pays 30 days late". When the change
    supersedes an earlier one, "replaces" is that one's index in `applied` (else None).
    Never raises."""
    try:
        return _ask(question, history, data, applied, context)
    except Exception:
        return _not_understood()
