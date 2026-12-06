"""The model side of /ask: read a question against the loaded data, and add a short note.

Two calls, both optional and both checked:

    read(question, sheet, turns)  -> what the question asks for, as plain fields
    note(question, facts)         -> one or two sentences on why the result looks as it does

Neither call does any maths and neither is trusted with a figure. `read` only picks a
kind of change and copies the numbers the person typed; the caller validates every field
against the dataset and runs the forecast itself. `note` may only repeat figures that
appear, character for character, in the facts it was given: `figures_ok` rejects the text
otherwise and the caller keeps the answer it built from the forecast.

Everything here returns None on any failure (no key, no SDK, timeout, refusal, bad
output), so the caller can fall back to the built-in rules.
"""
from __future__ import annotations

import json
import os
import re
import threading

DEFAULT_MODEL = "claude-opus-5-5"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
OFF_VALUES = ("off", "0", "false", "rules")

CHANGE_TYPES = (
    "late_payout", "volume_change", "delayed_raise", "delay_client", "lose_client",
    "delay_invoice", "cancel_invoice", "delay_bill", "cancel_bill", "add_expense", "add_income",
)

READ_SYSTEM = """\
You read questions for a cash flow forecasting tool used by the finance lead of an early-stage \
fintech startup. A separate forecasting program does all the maths. Your job is only to work out \
what the person is asking and hand it over as fields. You never calculate, estimate or predict a \
result.

You are given a data sheet describing the company's loaded data, the changes already applied to \
the forecast, the last few turns of the conversation, and the new question.

Decide which of three things the question is.

1. "scenario": a what-if that one of the changes below can model. Fill in the fields for it.
2. "question": something about the current data that the sheet answers directly (for example \
"what is our biggest cost?" or "when is payroll next due?"). Answer it in `reply`.
3. "unclear": anything else, including what-ifs the changes below cannot model, and questions \
missing the number they need. Use `reply` to say what is missing or what can be asked instead.

The changes the forecast can model, and the fields each needs:

- late_payout: payouts from a processor or payout source arrive late. `days`. `target` is the \
exact payout source name from the sheet, or "ALL" when the person means every source. Leave \
`target` null when they just say "our processor" or name nothing: the primary processor is used.
- volume_change: payment or payout volume goes up or down. `percent`, negative for a drop \
(a 20% drop is -20, doubling is 100, halving is -50).
- delayed_raise: a funding round already in the data arrives late. `days`.
- delay_client: a named client pays their open invoices late. `target` is the exact client \
name. `days`.
- lose_client: a named client leaves. `target` is the exact client name.
- delay_invoice or cancel_invoice: one specific invoice. `target` is the invoice id. `days` for \
a delay.
- delay_bill: a cost in the data is paid later. `target` is the bill id. `days`.
- cancel_bill: a cost in the data is removed. `target` is the bill id. Costs listed as a series \
are billed one month at a time; pick the id of the next one due unless a month is named.
- add_expense: a new one-time cost. `amount`, `date`, and a short `name`: a singular noun phrase of 2 to 4 \
words with no numbers that reads well after "a $5,000.00 ...", for example "compliance audit" or \
"engineering hire".
- add_income: new one-time money in, such as a bridge round, grant or refund. `amount`, `date`, \
`name`.

Rules for the fields:

- Copy numbers from the question. Convert units only ("three weeks" is 21 days, "a month" is 30 \
days, "$400k" is 400000). When the question gives several amounts that add up to one cost paid \
on one day ("two laptops at $2,000 each"), total them.
- `date` is YYYY-MM-DD and must be after the sheet's as-of date. Resolve "Feb 1", "next month" \
or "end of January" to the next such date after the as-of date. If no date is given for a new \
cost or income, leave `date` null and the day after the as-of date is used.
- Follow-ups lean on the conversation. "What about 60 days?" after a late-payout question is the \
same change with 60 days. "Make it $500k" after a bridge round is the same income with the new \
amount and the same date and name.
- One change per question. If the question asks for more than one, model the first and name \
the rest in `left_out` as a short phrase (for example "the 20% drop in volume"). Also use \
`left_out` for a part that cannot be modelled, such as a cost that repeats every month: model \
the first payment and put "the repeat each month" in `left_out`.
- If nothing in the list fits, it is "unclear". Do not force a question into the wrong change.

Rules for `reply` (only for "question" and "unclear"):

- Two sentences at most, plain words, no lists, no markdown, no dashes used as punctuation.
- Any dollar amount, date or other figure in it must be copied exactly as it is written in the \
sheet. Never add, subtract, average or round figures. If answering would need arithmetic, say \
which figures the sheet shows instead.
- When suggesting what to ask instead, describe it in words without example figures ("ask \
what happens if volume falls by a percentage you choose"), because a figure that is not in the \
sheet or the question gets the whole reply thrown away.
- Customer funds are never operating cash. Do not suggest using them.

For a "scenario" leave `reply` null. Fields that do not apply are null."""

NOTE_SYSTEM = """\
You add a short note to an answer in a cash flow forecasting tool used by the finance lead of an \
early-stage fintech startup. The forecasting program has already run the scenario and written \
the headline (cash-out date and runway). You are given those results as a list of facts.

Write ONE sentence that adds the single most useful thing the headline does not already say: \
for example which payment lands on the day cash runs short, how the low point compares with \
before the change, or how much is left at the end of the 90 days. Never restate anything in the \
headline, including its dates, runway months, lowest balance, or its "not included" remarks.

Hard rules:

- Every dollar amount and date you mention must be copied exactly as written in the facts, \
including cents and the year. Use no other figures. No arithmetic: no differences, totals, \
percentages or rounding of your own.
- Do not give advice that needs a number you were not given. Do not suggest using customer \
funds.
- Amounts in the facts are marked "out" or "in". Write "payroll of $64,817.42", never a minus \
sign in front of a payment.
- One plain sentence, 28 words at most, no lists, no markdown, no dashes used as punctuation, \
no greeting. If the facts give you nothing useful to add, reply with an empty string."""

_NULLABLE_STRING = {"type": ["string", "null"]}
READ_SCHEMA = {
    "type": "object",
    "properties": {
        "intent": {"type": "string", "enum": ["scenario", "question", "unclear"]},
        "type": {"anyOf": [{"type": "string", "enum": list(CHANGE_TYPES)}, {"type": "null"}]},
        "target": _NULLABLE_STRING,
        "days": {"type": ["integer", "null"]},
        "percent": {"type": ["number", "null"]},
        "amount": {"type": ["number", "null"]},
        "date": _NULLABLE_STRING,
        "name": _NULLABLE_STRING,
        "left_out": _NULLABLE_STRING,
        "reply": _NULLABLE_STRING,
    },
    "required": ["intent", "type", "target", "days", "percent", "amount", "date", "name", "left_out", "reply"],
    "additionalProperties": False,
}

_client = None
_client_lock = threading.Lock()
_fallbacks_ok = True  # cleared the first time the API turns the refusal-fallback option down
_fast_ok = True       # cleared the first time the API turns fast output down


def _wants_fast() -> bool:
    return os.environ.get("ASK_MODEL_SPEED", "fast").strip().lower() == "fast"


def enabled() -> bool:
    """A key is set and the model has not been switched off with ASK_MODEL=off."""
    if os.environ.get("ASK_MODEL", "").strip().lower() in OFF_VALUES:
        return False
    return bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())


def available() -> bool:
    """enabled() and the SDK is installed. Never raises."""
    if not enabled():
        return False
    try:
        import anthropic  # noqa: F401
    except Exception:
        return False
    return True


def model_id() -> str:
    return os.environ.get("ASK_MODEL_ID", "").strip() or DEFAULT_MODEL


def _get_client():
    global _client
    if _client is None:
        with _client_lock:
            if _client is None:
                import anthropic
                # One attempt: the caller has its own deadline and a fallback, so a retry
                # would only make the person wait longer for the same answer.
                _client = anthropic.Anthropic(max_retries=0)
    return _client


def _create(*, system: str, user: str, timeout: float, schema: dict | None = None) -> str | None:
    """One request; the text of the reply, or None for a refusal or an empty reply."""
    global _fallbacks_ok, _fast_ok
    import anthropic

    output_config: dict = {"effort": os.environ.get("ASK_MODEL_EFFORT", "").strip() or "low"}
    if schema is not None:
        output_config["format"] = {"type": "json_schema", "schema": schema}
    request = dict(model=model_id(), max_tokens=4000, system=system,
                   messages=[{"role": "user", "content": user}], output_config=output_config)
    client = _get_client().with_options(timeout=timeout)
    rejected = (anthropic.BadRequestError, anthropic.NotFoundError, anthropic.PermissionDeniedError,
                anthropic.RateLimitError, TypeError)

    response = None
    if _fast_ok and _wants_fast():
        # Same model, faster output. Someone is waiting on the answer, so speed is worth it.
        # (Sent without the refusal fallback, which reruns at standard speed on another model.)
        try:
            response = client.messages.create(speed="fast", **request)
        except rejected:
            _fast_ok = False
    if response is None and _fallbacks_ok:
        # If the model declines a request, the API reruns it on a fallback model in the same call.
        try:
            response = client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **request)
        except rejected:
            _fallbacks_ok = False
    if response is None:
        response = client.messages.create(**request)

    if response.stop_reason in ("refusal", "max_tokens"):
        return None
    text = "".join(block.text for block in response.content if block.type == "text").strip()
    return text or None


def read(question: str, sheet: str, turns: list[dict], *, timeout: float) -> dict | None:
    """The question as fields (see READ_SCHEMA), or None. The caller validates every field."""
    lines = []
    for turn in turns[-6:]:
        role = "Person" if turn.get("role") == "user" else "Tool"
        content = " ".join(str(turn.get("content", "")).split())[:400]
        if content:
            lines.append(f"{role}: {content}")
    user = (f"<data_sheet>\n{sheet}\n</data_sheet>\n\n"
            f"<conversation>\n{chr(10).join(lines) or '(none yet)'}\n</conversation>\n\n"
            f"<question>\n{question}\n</question>")
    try:
        text = _create(system=READ_SYSTEM, user=user, timeout=timeout, schema=READ_SCHEMA)
        out = json.loads(text) if text else None
    except Exception:
        return None
    if not isinstance(out, dict) or out.get("intent") not in ("scenario", "question", "unclear"):
        return None
    return out


def note(question: str, facts: str, *, timeout: float) -> str | None:
    """A short note on the result, already checked against `facts`, or None."""
    user = f"<question>\n{question}\n</question>\n\n<facts>\n{facts}\n</facts>"
    try:
        text = _create(system=NOTE_SYSTEM, user=user, timeout=timeout)
    except Exception:
        return None
    text = tidy(text or "")
    if not text or len(text.split()) > 40 or not figures_ok(text, facts):
        return None
    return text


# ---------------------------------------------------------------- checking a sentence's figures

_MONTH_NAMES = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTH = (r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
          r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?")
_DATE_RE = re.compile(rf"\b{_MONTH}\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+(\d{{4}}))?(?!\d)", re.I)
_MONTH_YEAR_RE = re.compile(rf"\b{_MONTH}\s+(\d{{4}})\b", re.I)
_ISO_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_MONEY_RE = re.compile(r"-?\$\s?\d[\d,]*(?:\.\d+)?(?:\s?(?:k|m|mm|bn|thousand|million|billion)\b)?", re.I)
_NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")


def tidy(text: str) -> str:
    """One line, no markdown emphasis, no dashes used as punctuation."""
    text = re.sub(r"\s*[—–]\s*", ", ", text).replace("**", "").replace("`", "")
    return " ".join(text.split()).strip(' "')


def _figures(text: str) -> tuple[set, set, set, set]:
    """(dates with a year, month-day pairs, money strings, other numbers) found in text."""
    dated, month_days, money, numbers = set(), set(), set(), set()

    def take_date(match):
        month = _MONTH_NAMES.index(match.group(1)[:3].lower()) + 1
        day, year = int(match.group(2)), match.group(3)
        month_days.add((month, day))
        if year:
            dated.add((int(year), month, day))
        return " "

    def take_iso(match):
        year, month, day = (int(g) for g in match.groups())
        dated.add((year, month, day))
        month_days.add((month, day))
        return " "

    def take_month_year(match):
        numbers.add(match.group(2))  # "February 2027": the year is checked as a number
        return " "

    def take_money(match):
        # The sign is dropped: "-$14,945.00" in the facts may be written "$14,945.00 below zero".
        money.add(re.sub(r"[\s,-]", "", match.group(0)).lower())
        return " "

    rest = _ISO_RE.sub(take_iso, text)
    rest = _DATE_RE.sub(take_date, rest)
    rest = _MONTH_YEAR_RE.sub(take_month_year, rest)
    rest = _MONEY_RE.sub(take_money, rest)
    for match in _NUMBER_RE.finditer(rest):
        numbers.add(match.group(0).replace(",", "").rstrip("."))
    return dated, month_days, money, numbers


def figures_ok(text: str, *sources: str) -> bool:
    """True when every date, dollar amount and number in `text` appears in one of `sources`.

    Dollar amounts must match to the cent and in the same form ("$64,817.42" does not
    permit "$64,817" or "$65k"). A date with a year must match a date with that year; a
    date without one must match some date's month and day. This checks that a figure is
    one the forecast produced, not that the sentence uses it sensibly, which is why model
    text is only ever added after the answer built from the forecast, never in its place.
    """
    allowed = _figures("\n".join(sources))
    found = _figures(text)
    years = {str(year) for year, _, _ in allowed[0]}
    return (found[0] <= allowed[0] and found[1] <= allowed[1] and found[2] <= allowed[2]
            and found[3] <= (allowed[3] | years))
