# Decisions log

Calls made during the demo build, newest at the bottom. Nobody was asked; change any of
these by editing the code the entry points at.

## Phase 0 (Dec 5)

**Sync.** `git fetch --all` at start: origin/main at `93704ef`, nothing new. Branch
`demo/build` created from it.

**Engine entry points.** We call `src/forecast/engine.py` (`forecast`), `runway.py`
(`calculate_runway`, `scenario_runway`), `scenarios.py` (`apply_scenario`,
`forecast_with_scenario`) and `late_payouts.py` (`predict_late`, `apply_predictions`),
imported as `src.forecast.*` from the repo root. `src/forecast/forecast.py` is an older
standalone copy without payouts or raises; we do not use it.

**Late payouts feed the baseline.** The baseline forecast runs on
`apply_predictions(data, predict_late(data))`, so a processor that usually pays 3 to 5
days late is forecast on its expected date, not its scheduled date.

**Demo data is engine JSON.** `data/demo/*` is stored in the engine's own input format
plus an accounts list with operating / customer-funds tags. CSV upload goes through a
separate adapter that builds the same input from `SCHEMA.md` files.

**Future payouts are listed explicitly.** `calculate_runway` only counts payouts that are
in the input, so the demo datasets list scheduled payouts for the full 24-month horizon.
That also gives "processor pays late" something to move.

**Usage costs are dated one-time bills.** The engine's recurring bills have a fixed
amount, so rising usage-based fees are stored as one bill per month with a growing
amount. Bills carry `category: "fixed"` or `"usage"`; the engine passes `category`
through to forecast events, which is where the dashboard label comes from.

**A held payout needs a hand-set `expected_date`.** An overdue payout with no expected
date is dropped from the forecast with a warning. A `late_payout` scenario then shifts it
forward into the window and *adds* cash, which makes "pays 30 days late" look like good
news. The danger dataset gives the held payout an explicit future `expected_date` so it
is counted in the baseline and moves later under the scenario.

**Cash-out is lumpy with monthly payroll.** With one large monthly bill the cash-out date
snaps to that bill's day and a 30-day payout delay can leave runway unchanged. Demo
payroll is biweekly so scenarios move the date.

**Scenario changes stack.** Each question adds a change on top of the ones already
applied until reset. `months_change` and the engine's one-line summary come from
`scenario_runway()`, which takes one change, so they are only shown when exactly one
change is applied.

**Status thresholds.** Safe is 12 months or more (or beyond the 24-month horizon), watch
is 6 up to 12, urgent is under 6. Classified in the API from `months_of_runway`.

**Two account tags only.** `operating` and `customer_funds`. Anything not tagged
operating is left out of the forecast.

**One in-memory session.** The API holds one active dataset and one scenario stack. Fine
for a single-presenter demo; not multi-user.

**Extra endpoints.** The contract adds `POST /datasets/select` and `GET /health` to the
six asked for; picking a dataset needed its own call.

**LLM path will not run on this machine as is.** No `ANTHROPIC_API_KEY` in the
environment and `langchain` is not installed. `/ask` falls back to built-in rules and
still runs every change through the real forecast. Responses are marked
`"source": "fallback"`.

**Web stack.** Next.js 16.5 (app router), Tailwind 4, Recharts 3. The template's
`cacheComponents` and `partialPrefetching` flags were removed: every page is a client
component fetching from the API, so they add risk and no benefit. Fonts are Plus Jakarta
Sans and Inter through `next/font/google` (both open licence).

**Untracked build output.** The root `.gitignore` is empty and belongs to teammates, so
the Makefile sets `PYTHONDONTWRITEBYTECODE=1` and keeps the virtualenv in `.venv/` (which
ignores itself). `web/.gitignore` covers `node_modules` and `.next`.

**Fixtures are provisional.** `web/fixtures/*.json` were produced by running the real
engine on a hand-built danger-style input. They are regenerated from the live API in
phase 2.

**Template leftovers dropped.** `web/AGENTS.md` (rewritten by `next dev` on every run) is
git-ignored, and the template favicon and logo SVGs were removed.
