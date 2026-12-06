# API contract (frozen for phase 1)

Base URL: `http://localhost:8000`. The web app calls it through a Next.js rewrite at
`/api/*` (so `/api/summary` -> `http://localhost:8000/summary`). CORS is also open for
`http://localhost:3000`.

Rules that hold for every endpoint:

- Money is a JSON number in dollars with cents (`412000.0`, `-1840.55`). Dates are
  `YYYY-MM-DD` strings. The API never rounds, sums, or derives dollar figures or dates
  for display: every one is copied from engine output (`forecast()`, `calculate_runway()`,
  `scenario_runway()`, `predict_late()`) or from the loaded dataset. The frontend only
  formats.
- Only accounts tagged `operating` feed the forecast and the runway. `customer_funds`
  accounts are listed so the UI can show them as excluded; they never reach the engine.
- State is one in-memory session: the active dataset, the stack of scenario changes, and
  the chat history.
- Errors use one shape, with a 4xx status:

```json
{"error": {"code": "no_dataset", "message": "Load a dataset first.", "details": []}}
```

Codes: `no_dataset` (409), `unknown_dataset` (404), `bad_days` (400), `bad_request` (400),
`engine_error` (422).

## Shared shapes

### Runway

```json
{"months": 4.2, "cash_out_date": "2027-04-12", "beyond_horizon": false, "max_months": 24}
```

`months` and `cash_out_date` are `null` when `beyond_horizon` is true (cash lasts past
`max_months`). Source: `calculate_runway()` (`months_of_runway`, `cash_out_date`,
`runway_beyond_horizon`, `max_months`).

### Status

```json
{"level": "urgent", "label": "Urgent"}
```

`level` is `safe` (12 months or more, or beyond horizon), `watch` (6 up to 12), or
`urgent` (under 6). `label` is `Safe`, `Watch`, `Urgent`.

### Change

One scenario change in the engine's own format (`src/forecast/scenarios.py`), plus a
display `label`:

```json
{"type": "late_payout", "source": "Northgate Payments", "days": 30,
 "label": "Northgate Payments pays 30 days late"}
```

### ScenarioState

```json
{
  "changes": [Change, ...],
  "runway_before": Runway,
  "runway_after": Runway,
  "status_before": Status,
  "status_after": Status,
  "months_change": -1.2,
  "engine_summary": "Runway changes from 4.2 to 3.0 months (-1.2); cash-out moves from 2027-04-12 to 2027-03-06."
}
```

Changes stack: each `/ask` adds one change on top of the ones already applied, until
`/reset`. `runway_before` is always the baseline. `months_change` and `engine_summary`
come from `scenario_runway()` and are only filled when exactly one change is applied;
otherwise both are `null` (show before and after, no delta).

### Series

One forecast line. Source: `forecast(data, days)`.

```json
{
  "starting_balance": 412000.0,
  "ending_balance": 318450.25,
  "lowest_balance": 301220.1,
  "lowest_date": "2026-12-28",
  "goes_below_zero": false,
  "first_negative_date": null,
  "daily": [
    {"date": "2026-12-06", "balance": 412000.0, "change": 0.0, "events": []},
    {"date": "2026-12-10", "balance": 391000.0, "change": -21000.0,
     "events": [{"kind": "bill", "id": "kyc-2026-12", "name": "Veridian KYC checks",
                 "amount": -21000.0, "category": "usage"}]}
  ],
  "warnings": ["payout po-1127 (Northgate Payments) is overdue (expected 2026-11-27); not counted in the forecast"]
}
```

`daily` has exactly `days` entries; day 1 is `as_of` + 1. Event `kind` is one of `bill`,
`payout`, `invoice`, `retainer`, `raise`. Bills are negative, money in is positive.
`category` is only present on bills that have one.

## GET /datasets

```json
{
  "datasets": [
    {"id": "normal", "name": "Larkfield Pay", "description": "Steady growth, payouts on schedule.", "kind": "demo"},
    {"id": "danger", "name": "Larkfield Pay", "description": "A held payout and rising vendor fees.", "kind": "demo"},
    {"id": "upload", "name": "Your upload", "description": "3 files, 2 accounts", "kind": "upload"}
  ],
  "active": "danger"
}
```

The `upload` entry appears only after a successful upload. `active` is `null` when
nothing is loaded.

## POST /datasets/select

Request `{"id": "danger"}`. Loads the dataset, clears any scenario and chat history.
Response `{"active": "danger"}`. Unknown id: 404 `unknown_dataset`.

## POST /upload

`multipart/form-data` with file fields `accounts` (required), `transactions` (required),
`invoices` (optional), in the column layout of `SCHEMA.md`, and an optional text field
`account_tags`: a JSON object mapping `account_id` to `"operating"` or `"customer_funds"`.

Two steps, same endpoint:

1. Send the files without `account_tags`: the API validates and returns previews and a
   suggested tag per account. Nothing is loaded. `status` is `needs_tagging` or `invalid`.
2. Send the same files again with `account_tags`: if valid, the upload becomes the active
   dataset. `status` is `loaded`.

Response (always 200 when the request itself is well formed):

```json
{
  "status": "needs_tagging",
  "files": [
    {
      "file": "accounts",
      "filename": "accounts.csv",
      "row_count": 3,
      "columns": ["account_id", "account_name", "balance", "currency", "balance_datetime"],
      "missing_columns": [],
      "preview": [
        {"account_id": "acct_operating", "account_name": "Operating Checking",
         "balance": "19434.51", "currency": "USD", "balance_datetime": "2026-10-31 23:59:59"}
      ]
    }
  ],
  "accounts": [
    {"account_id": "acct_operating", "account_name": "Operating Checking",
     "balance": 19434.51, "currency": "USD", "suggested_type": "operating", "type": "operating"}
  ],
  "errors": [
    {"file": "transactions", "row": 14, "column": "amount", "message": "\"12,00\" is not a number"}
  ],
  "active": null
}
```

- `preview` holds the first 5 rows as raw strings, keyed by column.
- `row` is the 1-based data row (header is row 0); `row` and `column` are `null` for
  file-level problems such as a missing column
  (`{"file": "invoices", "row": null, "column": "due_date", "message": "Missing column: due_date"}`).
- Any entry in `errors` makes `status` `invalid`. At least one account must be tagged
  `operating` to reach `loaded`.
- `type` equals `suggested_type` until tags are sent.
- Missing `accounts` or `transactions` file: 400 `bad_request`.

## GET /forecast?days=30|60|90

```json
{
  "days": 30,
  "as_of": "2026-12-05",
  "currency": "USD",
  "baseline": Series,
  "scenario": null
}
```

`scenario` is a `Series` when changes are applied (same `days`, same dates as the
baseline), otherwise `null`. Any other `days`: 400 `bad_days`. Nothing loaded: 409
`no_dataset`.

## GET /summary

```json
{
  "dataset": {"id": "danger", "name": "Larkfield Pay", "kind": "demo"},
  "company": "Larkfield Pay",
  "as_of": "2026-12-05",
  "currency": "USD",
  "accounts": [
    {"account_id": "acct_operating", "account_name": "Operating", "type": "operating",
     "balance": 412000.0, "counts_toward_runway": true},
    {"account_id": "acct_fbo", "account_name": "Customer funds (FBO)", "type": "customer_funds",
     "balance": 2350000.0, "counts_toward_runway": false}
  ],
  "operating_cash": 412000.0,
  "runway": Runway,
  "status": Status,
  "headline": "About 4.2 months of operating cash left.",
  "summary": [
    "At the current pace, operating cash runs out on Apr 12, 2027.",
    "The lowest point in the next 90 days is $148,210.50 on Mar 5, 2027.",
    "Customer funds of $2,350,000.00 are held separately and are not counted."
  ],
  "warnings": ["payout po-1127 (Northgate Payments) is overdue (expected 2026-11-27); not counted in the forecast"],
  "upcoming_window_days": 30,
  "upcoming_payouts": [
    {"id": "po-1211", "source": "Northgate Payments", "amount": 14200.0,
     "scheduled_date": "2026-12-11", "expected_date": "2026-12-15",
     "days_late": 4, "likely_late": true, "p_late": 0.83, "overdue": false, "note": null}
  ],
  "upcoming_costs": [
    {"id": "payroll", "name": "Payroll", "amount": 118000.0, "date": "2026-12-28", "cost_type": "fixed"},
    {"id": "kyc-2026-12", "name": "Veridian KYC checks", "amount": 21000.0, "date": "2026-12-10", "cost_type": "usage"}
  ],
  "suggested_questions": [
    "What if our processor pays 30 days late?",
    "What if payment volume drops 20%?",
    "What if we close a $400k bridge round on Feb 1?"
  ],
  "scenario": null
}
```

- Top-level `runway` and `status` are always the baseline. When changes are applied,
  `scenario` is a `ScenarioState` and the UI shows `scenario.runway_after`.
- `operating_cash` is the engine's `starting_balance`.
- `headline` and `summary` are prewritten sentences built from engine numbers; render as is.
- `upcoming_payouts`: unpaid payouts scheduled or expected inside the window, plus overdue
  ones, sorted by `expected_date` (overdue first). From `predict_late()`. `days_late` and
  `expected_date` are `null` when no date can be predicted. `p_late` is `null` without history.
- `upcoming_costs`: bill events from the 30-day baseline forecast, `amount` positive,
  sorted by date. `cost_type` is `fixed` or `usage`.
- `upcoming_payouts` and `upcoming_costs` always describe the baseline.

## POST /ask

Request:

```json
{"question": "What if our processor pays 30 days late?",
 "history": [{"role": "user", "content": "..."}, {"role": "assistant", "content": "..."}]}
```

`history` is optional. Response:

```json
{
  "question": "What if our processor pays 30 days late?",
  "understood": true,
  "answer": "If Northgate Payments pays 30 days late, cash runs out on Mar 6, 2027 instead of Apr 12, 2027. Runway drops from 4.2 to 3.0 months.",
  "source": "fallback",
  "change": Change,
  "scenario": ScenarioState
}
```

- `source` is `llm` when the model translated and explained, `fallback` when the built-in
  rules did. The numbers come from the engine either way.
- When the question cannot be turned into a change: `understood` is `false`, `change` is
  `null`, `answer` says what can be asked, and `scenario` is whatever was already applied
  (or `null`). Still 200.
- After a successful ask the frontend refetches `/forecast` and `/summary`.

## POST /reset

Clears all scenario changes and the chat history; the dataset stays loaded.
Response `{"active": "danger", "scenario": null}`.

## GET /health

`{"ok": true, "active": "danger", "llm": false}`. `llm` says whether the model path is
available (key present and agent code importable).
