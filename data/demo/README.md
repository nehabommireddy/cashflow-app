# Demo datasets

Two synthetic datasets for the cash flow forecaster demo. Both are **Larkfield Pay**, a
small B2B payments startup, on the same day (2026-12-05) in two situations. Every company,
vendor, bank and figure here is invented.

| Folder | Situation | Operating cash | Runway |
| --- | --- | --- | --- |
| `normal/` | Steady growth, payouts on schedule. | $1,238,614.93 | beyond 24 months (safe) |
| `danger/` | A held payout and rising vendor fees. | $349,206.18 | 4.3 months (urgent) |

Each folder has two files:

- `engine_input.json` is the input for `src/forecast/engine.py`, for the single operating
  account. It goes to the engine as is.
- `company.json` is what the app shows around the forecast: company name, description,
  primary processor, suggested questions, and the account list. One account is tagged
  `operating` (its balance equals `starting_balance` in the engine input) and one is
  tagged `customer_funds` ($4,186,352.40 held for customers, which never counts as
  company cash).

## What is in the data

Shared by both datasets:

- **Payout history, 12 months.** Northgate Payments (the primary processor) pays weekly,
  scheduled on Tuesdays, and has landed 2 to 5 days late all year (median 4). Quillon Bank
  Transfers pays every other Monday, on the day. Weekly processor payouts grew from about
  $15k to about $26k over the year. These are `status: "received"` with a `paid_date`, which
  is what the engine's late-payment predictor reads.
- **Scheduled payouts, 24 months ahead.** The runway only counts payouts that are listed,
  so both sources are listed to 2028-12. Growth is modest: 0.5% a week for the processor,
  0.9% per payout for the second source.
- **Fixed costs** (`category: "fixed"`): payroll $64,817.42 every two weeks, health
  benefits, office lease, sponsor bank program fee, insurance, and an annual PCI and SOC 2
  audit each February.
- **Usage costs** (`category: "usage"`): one dated bill per vendor per month for 24
  months. Idenza Verify (identity checks, on the 10th), Cumulon Cloud (hosting, on the
  18th), Wardline (fraud screening, on the 22nd).
- **Invoices**: three paid and two open B2B invoices for integration work.

What differs:

| | normal | danger |
| --- | --- | --- |
| Operating cash | $1,238,614.93 | $349,206.18 |
| Reserve release from Northgate, $87,912.46, scheduled 2026-11-27 | received 2026-11-30 | held (`pending`), expected 2027-01-15 |
| Idenza Verify, first bill and monthly growth | $16.2k, 1.5% | $23.9k, 7.5% |
| Cumulon Cloud | $11.9k, 1.2% | $14.6k, 4.5% |
| Wardline | $6.4k, 1.0% | $8.3k, 5.5% |

The held payout carries a hand-set `expected_date`. Without one the engine drops an
overdue payout from the forecast, and a "pays late" scenario would then add cash instead
of removing it (see `docs/decisions.md`).

## The demo story

On `danger`, with the three suggested questions asked one after another (changes stack):

| Step | Runway | Cash-out | Status |
| --- | --- | --- | --- |
| Baseline | 4.3 months | 2027-04-16 | urgent |
| + processor pays 30 days late | 2.2 months | 2027-02-10 | urgent |
| + payment volume drops 20% | 2.0 months | 2027-02-05 | urgent |
| + $400k bridge round on Feb 1 | 5.7 months | 2027-05-28 | urgent |

Each question on its own, from the baseline:

| Question | Runway | Cash-out | Status |
| --- | --- | --- | --- |
| Processor pays 30 days late | 2.2 months | 2027-02-10 | urgent |
| Payment volume drops 20% | 3.1 months | 2027-03-10 | urgent |
| $400k bridge round on Feb 1 | 8.5 months | 2027-08-20 | watch |
| Late payouts, then the bridge round | 7.1 months | 2027-07-10 | watch |
| Volume drop, then the bridge round | 6.2 months | 2027-06-11 | watch |

The baseline 90-day chart stays above zero (lowest $97,795.83 on 2027-03-05). With the
30-day delay the line stays above zero for the first 30 days and first goes negative on
2027-02-10, four days before the held payout would arrive.

On `normal` the same late-payout question leaves the status at safe.

## Regenerate and verify

From the repo root:

```
PYTHONDONTWRITEBYTECODE=1 python3 data/demo/generate.py
PYTHONDONTWRITEBYTECODE=1 python3 data/demo/verify.py
```

`generate.py` holds every number as a named constant at the top and writes the same bytes
on every run (no clock, no unseeded randomness). `verify.py` loads the files, runs the real
engine the way the API does (`apply_predictions(raw, predict_late(raw))`, then
`apply_scenario`, `calculate_runway` and `forecast`), prints the numbers and exits non-zero
if any check fails. It also fails if the files on disk are out of date with `generate.py`.

## Things to know before changing numbers

- **The cash-out date lands on payroll days.** Payroll is the largest single cost, so the
  date moves in two-week steps: delays of 0 and 5 days both give 2027-04-16, and 15, 20
  and 25 days all give 2027-03-19.
- **A late bridge round does nothing.** The runway stops at the first day at or below
  zero, so money arriving after that day is ignored. With late payouts and the volume drop
  stacked, cash-out is 2027-02-05, four days after the Feb 1 bridge. The margins are
  deliberate but not large: in that stack the balance is $20.1k on 2027-01-22. If the
  bridge date moves later than early February, or costs before then go up, re-run
  `verify.py`.
- **The late-payout scenario moves every unpaid processor payout**, including the held
  one (2027-01-15 becomes 2027-02-14).
- **`volume_change` on payouts also scales the held payout.**

## Verified numbers

Output of `verify.py`:

```

== danger ==
  [PASS] engine validate_input passes
  [PASS] tax_set_aside_rate is not set
  [PASS] every bill is fixed or usage (found ['fixed', 'usage'])
  [PASS] one operating and one customer_funds account
  [PASS] operating balance $349,206.18 equals starting_balance
  [PASS] customer funds $4,186,352.40 are much larger than operating cash
  [PASS] company id and as_of match
  [PASS] two payout sources: Northgate Payments, Quillon Bank Transfers
  [PASS] Northgate Payments: 52 received since 2025-12-09, 105 scheduled through 2028-12-05
  [PASS] Northgate Payments: every received payout has a paid_date on or before as_of
  [PASS] Quillon Bank Transfers: 26 received since 2025-12-15, 52 scheduled through 2028-11-27
  [PASS] Quillon Bank Transfers: every received payout has a paid_date on or before as_of
  [PASS] Northgate Payments volume grew over the year: first 13 weeks $208,053.31, last 13 weeks $319,615.91
  [PASS] 24 monthly bills for each usage vendor: Cumulon Cloud hosting, Idenza Verify identity checks, Wardline fraud screening
  [PASS] payroll is biweekly
  [PASS] exactly one held (pending) payout
  held payout po-ng-reserve-2026q3: $87,912.46 from Northgate Payments, scheduled 2026-11-27, expected 2027-01-15 (weekly payouts are about $27,276.21)
  [PASS] held payout is from the primary processor, past its date, large, with a future expected_date
  usage fee growth per month: Cumulon Cloud hosting 4.6%, Idenza Verify identity checks 7.3%, Wardline fraud screening 5.3%
  [PASS] biggest usage fee rises 6 to 9 percent a month

  1. baseline
     runway 4.3 months, cash-out 2027-04-16 (urgent); 90 days: lowest $97,795.83 on 2027-03-05
  [PASS] baseline runway is 3.6 to 4.4 months
  [PASS] baseline status is urgent
  [PASS] baseline stays above zero for 90 days
  [PASS] baseline has no warnings

  2. Q1: processor pays 30 days late
     runway 2.2 months, cash-out 2027-02-10 (urgent); 90 days: lowest -$14,945.00 on 2027-03-05, first below zero 2027-02-10; 30 days: lowest $160,595.88 on 2027-01-01
  [PASS] runway drops by at least 1.0 month (drops 2.1)
  [PASS] status stays urgent
  [PASS] scenario dips below zero inside the 90-day view
  [PASS] scenario stays above zero for the first 30 days

  3. Q2: payment volume drops 20%
     runway 3.1 months, cash-out 2027-03-10 (urgent)
  [PASS] runway drops by at least 0.3 months (drops 1.2)

  4. Q3: $400k bridge round on Feb 1
     runway 8.5 months, cash-out 2027-08-20 (watch)
  [PASS] status flips from urgent to watch (6 to 12 months)

  5. Q1 then Q3 stacked
     runway 7.1 months, cash-out 2027-07-10 (watch)
  [PASS] clearly higher than Q1 alone (+4.9 months)
  [PASS] the stack lands in watch
     all three stacked (Q1, Q2, Q3): runway 5.7 months, cash-out 2027-05-28 (urgent)

  6. late-payout predictions and the next 30 days
  upcoming Northgate Payments payouts: 4, predicted days late [4], p_late 0.69
  [PASS] Northgate Payments payouts are flagged likely late by 3 to 5 days
  [PASS] Quillon Bank Transfers payouts are not predicted late
  next 30 days: 6 payouts ($125,711.27), 9 costs ($212,936.40), lowest $224,492.89 on 2026-12-25
  [PASS] at least 4 payouts land in the next 30 days
  [PASS] at least 4 costs in the next 30 days, both fixed and usage

  7. cash-out date moves smoothly
     15 days late: 3.4 months, cash-out 2027-03-19 (urgent)
  [PASS] 0, 15 and 30 days late give three different cash-out dates (2027-04-16, 2027-03-19, 2027-02-10)
     other delays: 5d 2027-04-16, 10d 2027-04-02, 20d 2027-03-19, 25d 2027-03-19

== normal ==
  [PASS] engine validate_input passes
  [PASS] tax_set_aside_rate is not set
  [PASS] every bill is fixed or usage (found ['fixed', 'usage'])
  [PASS] one operating and one customer_funds account
  [PASS] operating balance $1,238,614.93 equals starting_balance
  [PASS] customer funds $4,186,352.40 are much larger than operating cash
  [PASS] company id and as_of match
  [PASS] two payout sources: Northgate Payments, Quillon Bank Transfers
  [PASS] Northgate Payments: 53 received since 2025-12-09, 105 scheduled through 2028-12-05
  [PASS] Northgate Payments: every received payout has a paid_date on or before as_of
  [PASS] Quillon Bank Transfers: 26 received since 2025-12-15, 52 scheduled through 2028-11-27
  [PASS] Quillon Bank Transfers: every received payout has a paid_date on or before as_of
  [PASS] Northgate Payments volume grew over the year: first 13 weeks $208,053.31, last 13 weeks $319,615.91
  [PASS] 24 monthly bills for each usage vendor: Cumulon Cloud hosting, Idenza Verify identity checks, Wardline fraud screening
  [PASS] payroll is biweekly
  [PASS] no held payout
  usage fee growth per month: Cumulon Cloud hosting 1.3%, Idenza Verify identity checks 1.3%, Wardline fraud screening 0.8%
  [PASS] usage fees grow gently (under 2.5 percent a month)

  8. baseline
     runway beyond 24 months (safe); 90 days: lowest $943,853.42 on 2027-03-05
     balance after 12 months $509,159.21, after 24 months $224,833.39
  [PASS] runway is 14+ months or beyond the horizon
  [PASS] status is safe
  [PASS] stays above zero for 90 days
  [PASS] no warnings
     Q1 (processor pays 30 days late): runway 20.4 months, cash-out 2028-08-18 (safe); 90 days: lowest $831,112.59 on 2027-03-05
  [PASS] Q1 keeps it safe
     Q2 (volume drops 20%): runway 13.1 months, cash-out 2028-01-07 (safe)
     Q3 ($400k bridge on Feb 1): runway beyond 24 months (safe)

  late-payout predictions and the next 30 days
  upcoming Northgate Payments payouts: 4, predicted days late [4], p_late 0.68
  [PASS] Northgate Payments payouts are flagged likely late by 3 to 5 days
  [PASS] Quillon Bank Transfers payouts are not predicted late
  next 30 days: 6 payouts ($125,711.27), 9 costs ($200,602.22), lowest $1,126,235.82 on 2026-12-25
  [PASS] at least 4 payouts land in the next 30 days
  [PASS] at least 4 costs in the next 30 days, both fixed and usage

== generator ==
  [PASS] generate.py renders the same bytes twice in a row
  [PASS] files on disk match generate.py
  [PASS] both datasets are Larkfield Pay with processor Northgate Payments
  suggested questions:
    - What if our processor pays 30 days late?
    - What if payment volume drops 20%?
    - What if we close a $400k bridge round on Feb 1?

All checks passed.
```
