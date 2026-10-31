# Cash Flow Forecast (v1)

Plain Python, no AI. It answers: *"Starting from today's balance, will I run out of money in the next 30 days?"* The same input always gives the same output, and all math uses `Decimal` so cents are exact.

## How it works

1. Start from `starting_balance` (the balance at the end of `as_of`, i.e. today).
2. Walk forward one day at a time for 30 days (day 1 = `as_of` + 1).
3. On each day, **subtract** any recurring bill due that day and **add** any unpaid invoice due that day.
4. Record the balance after each day, then report the lowest balance, the date it happens, and whether it ever drops below zero.

Rules worth knowing:

- Invoices are assumed to be paid on their `due_date`. Paid invoices are skipped.
- Unpaid invoices already past due on `as_of` are **not counted**; they show up in `warnings`.
- Bills support `monthly`, `weekly`, `biweekly` and `one_time`. Monthly bills keep their original day and clamp to month end (Jan 31 -> Feb 28 -> Mar 31).
- Ties for the lowest balance report the earliest date.

## Run it

Needs Python 3.9+ and nothing else.

```bash
# baseline forecast
python src/forecast.py data/sample_input.json

# with one scenario change
python src/forecast.py data/sample_input.json --scenario data/scenario_delay_inv11.json

# full result as JSON (the shared result format)
python src/forecast.py data/sample_input.json --json

# tests
python -m unittest discover -s tests -v
```

From Python:

```python
import sys; sys.path.insert(0, "src")
import forecast as fc

data = fc.load_input("data/sample_input.json")
result = fc.forecast(data)
what_if = fc.forecast_with_scenario(data, {"type": "delay_invoice", "invoice_id": "inv-11", "days": 30})
```

## Input format

See `data/sample_input.json`: `as_of`, `starting_balance`, `recurring_bills[]` (`id, name, amount, frequency, next_due`), `invoices[]` (`id, client, amount, due_date, status`). Amounts are positive numbers.

## Result format

`as_of`, `horizon_days`, `starting_balance`, `daily[]` (`date, balance, change, events[]`), `ending_balance`, `lowest_balance`, `lowest_date`, `goes_below_zero`, `first_negative_date`, `warnings[]`. Scenario runs add `scenario` and `vs_baseline`.

## Scenario changes

One change per run. Each is a small JSON object:

| type | fields | effect |
| --- | --- | --- |
| `delay_invoice` | `invoice_id`, `days` | client pays `days` later |
| `cancel_invoice` | `invoice_id` | invoice is never paid |
| `delay_bill` | `bill_id`, `days` | bill's next due date (and the schedule after it) moves `days` later |
| `cancel_bill` | `bill_id` | bill removed |
| `add_expense` | `amount`, `date`, `name?` | one-time cost |
| `add_income` | `amount`, `date`, `name?` | one-time money in |

`forecast_with_scenario` never edits the original data; it works on a copy and compares against the baseline.

## Demo (sample data)

Baseline: lowest balance $340.00 on 2026-11-10, never below zero. Delay Acme's invoice (inv-11) by 30 days: balance hits -$65.00 on 2026-11-18 when health insurance is due.

## Files

- `src/forecast.py` forecast, scenarios, CLI
- `data/` sample input and an example scenario
- `tests/test_forecast.py` 21 tests with hand-computed expected values
- `SCHEMA_FEEDBACK.md` proposed forecast result and scenario formats
