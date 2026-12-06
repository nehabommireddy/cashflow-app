"""Turn a "what if" question into one engine scenario change and a plain-English answer.

    ask("What if our processor pays 30 days late?", data=engine_input, context={...})
    -> {"understood": True, "answer": "...", "source": "fallback", "change": {...}}

Two ways to read the question:

1. The team's agent (`src.agent.translator.translate_question`), when a model key is set
   and the module imports. Its `ScenarioChange` is mapped onto the engine's change format.
2. Built-in rules (regexes), used whenever the agent is unavailable, slow, or wrong for
   the question. Deterministic: the same question always gives the same change.

Either way the change is run through the real forecast (`apply_scenario`,
`calculate_runway`, `forecast`) and every number in the answer comes from that output.
`ask` never raises.
"""
from __future__ import annotations

import calendar
import os
import re
import threading
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from src.forecast.engine import add_months, forecast
from src.forecast.runway import calculate_runway
from src.forecast.scenarios import apply_scenario

DEFAULT_TIMEOUT_SECONDS = 8.0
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
    return any(os.environ.get(name, "").strip() for name in MODEL_KEY_VARS)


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
                        from src.agent.translator import translate_question as translate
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
    """True only if a model key is set AND src.agent.translator imports cleanly. Cached. Never raises."""
    try:
        return _load_agent()[0] is not None
    except BaseException:
        return False


def _timeout_seconds() -> float:
    try:
        value = float(os.environ.get("ASK_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS))
    except (TypeError, ValueError):
        return DEFAULT_TIMEOUT_SECONDS
    return value if value > 0 else DEFAULT_TIMEOUT_SECONDS


def _call_with_timeout(fn, *args):
    """(True, result) or (False, None) if fn raised or took too long. Runs in a daemon
    thread so a stuck call can neither block the answer nor keep the process alive."""
    box: dict = {}

    def run():
        try:
            box["value"] = fn(*args)
        except BaseException as err:  # includes SystemExit from a library
            box["error"] = err

    worker = threading.Thread(target=run, daemon=True, name="ask-agent-call")
    worker.start()
    worker.join(_timeout_seconds())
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

    rule = _rules(question, history, applied, data, context, as_of)
    rule_change = rule.get("change") if rule else None

    # (change, source, notes, agent's own model or None), best candidate first.
    candidates = []
    explain = None
    use_agent = (rule is None or (rule_change is not None and rule_change["type"] in _AGENT_CAN_EXPRESS
                                  and not rule.get("follow_up")))
    if use_agent and llm_available():
        translate, explain = _load_agent()
        ok, model_change = _call_with_timeout(translate, question)
        mapped = None
        if ok and model_change is not None:
            try:
                mapped = _from_agent(model_change, data, context, as_of)
            except Exception:
                mapped = None
        if mapped:
            candidates.append((mapped, "llm", [], model_change))
    if rule_change:
        candidates.append((rule_change, "fallback", rule.get("notes", []), None))
    if not candidates:
        return _not_understood(rule["error"] if rule and rule.get("error") else HELP)

    problem = HELP
    for change, source, notes, model_change in candidates:
        try:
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
        if source == "llm" and explain is not None:
            ok, text = _call_with_timeout(explain, question, model_change, _explainer_input(run))
            if ok and isinstance(text, str) and text.strip():
                answer = " ".join(re.sub(r"\s*—\s*", ", ", text).replace("–", "-").split())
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
