# API

HTTP API for the cash flow demo. The contract is `docs/contract.md`.

## Run

From the repo root (the `src` tree is imported as namespace packages, so the working
directory matters):

```
pip install -r src/api/requirements.txt
DEMO_DATASET=danger uvicorn src.api.main:app --port 8000
```

| Env var | Meaning |
| --- | --- |
| `DEMO_DATASET` | Demo dataset to load at startup, for example `danger`. Unset: nothing is active until `POST /datasets/select` or an upload. |
| `DEMO_DATA_DIR` | Folder scanned for demo datasets (`<id>/company.json` + `<id>/engine_input.json`). Default `data/demo`. |

Tests:

```
PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -p no:cacheprovider src/api/tests -q
```

## Layout

| File | Role |
| --- | --- |
| `main.py` | Routes, error shape, CORS, startup preload. |
| `adapter.py` | The only file that knows the engine's input and output shapes: loads demo datasets, builds engine input from CSV rows, shapes engine output into contract shapes. |
| `csv_upload.py` | Parses and validates uploaded CSVs against `SCHEMA.md`, suggests account tags. |
| `state.py` | The single in-memory session: active dataset, scenario stack, chat history. |
| `agent_bridge.py` | Turns a question into a scenario change. Imported on first use, so the API starts without it. |

## Where the numbers come from

Every dollar figure and date in a response is copied from engine output (`forecast()`,
`calculate_runway()`, `scenario_runway()`, `predict_late()`) or from the loaded dataset.
The API writes sentences, filters and sorts. It does not add, subtract or invent money or
dates for display. The baseline is `apply_predictions(input, predict_late(input))`, and a
scenario is `apply_scenario` chained over the applied changes on top of that baseline.

Only accounts tagged `operating` feed the engine. `customer_funds` accounts are listed in
`/summary` and never reach it.

## CSV upload mapping

`adapter.build_engine_input()` turns the three `SCHEMA.md` files into engine input. The
full rules are in its docstring. In short:

- `as_of` is the date of the latest balance among operating accounts, and the starting
  balance is the sum of operating balances.
- A completed transaction settles the invoices named in its description (one payment can
  cover two invoices, one invoice can take two payments). An invoice nobody names is
  matched by counterparty and amount.
- Open receivables become unpaid invoices for the remaining amount. Open payables become
  one-time bills. Invoices on a non-operating account are skipped; a blank account is
  included.
- Scheduled transactions on operating accounts become a one-time bill or an unpaid
  invoice, unless they describe an open invoice that is already counted.
- A counterparty paid in three or more consecutive months becomes a monthly bill at the
  latest amount, starting after `as_of` and after any bill or scheduled payment already
  counted for it. `fixed` if the last three amounts match, otherwise `usage`. Internal
  transfers are skipped.
- Fully paid receivables become payment history, so late payers are forecast late.

What it does not handle:

- Recurring income. Only issued invoices and scheduled receipts count as money in, so
  runway for an uploaded business is conservative.
- Weekly, quarterly or irregular recurring costs.
- More than one currency (no conversion; the first operating account's currency is used).
- Open supplier bills that are already past due: the engine ignores a one-time bill dated
  on or before `as_of`.
- Transfers out of operating accounts into reserve accounts are not forecast as costs.
- Payouts: the CSV schema has no payout concept, so `upcoming_payouts` is empty for
  uploads.

Account tag suggestions come from the account name: customer-money words (customer, FBO,
client, safeguard, escrow, custody, held for) suggest `customer_funds`; operating,
checking, main or current suggest `operating`; anything else (tax reserve, savings)
suggests `customer_funds`, which keeps it out of the runway until the user says otherwise.
The tags sent with the upload always win.
