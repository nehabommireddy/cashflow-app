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

## Phase 1 and 2 (Dec 5)

**Sync.** `git fetch --all` before phase 1 and before phase 2: origin/main still at
`93704ef`, no other remote branches. Nothing to merge or switch over.

**Demo story numbers (danger).** Baseline 4.3 months, cash-out Apr 16, 2027, urgent.
Processor 30 days late: 2.2 months, Feb 10, 2027, urgent. Bridge round on top: 7.1
months, Jul 10, 2027, watch. `make check` reasserts these against the real forecast.

**Follow-up order matters.** Asking all three suggested questions in order ends urgent
(4.3, 2.2, 2.0, 5.7), and a bridge dated after the cash-out date does nothing because
runway stops at the first day at or below zero. The script in `DEMO.md` asks the late
payout question, then the bridge round.

**A repeat on the same target replaces.** "30 days late" followed by "what about 60
days?" means 60, not 90. A new change of the same type aimed at the same source, client,
bill or name takes the earlier one's place; anything else stacks.

**Rules first for questions the team's model types cannot express.** The shared
`ScenarioChange` only has `late_payment` and `one_time_expense`. For volume changes,
funding, cancelling or delaying a cost, and follow-ups, the bridge uses its own rules
even when a model key is present, so a bridge round is never forced into an expense.

**Hand-set expected dates show a day count.** For a payout with its own
`expected_date`, `days_late` is the day difference between that date and the scheduled
date. It is the one figure the API derives itself; it is a count of days, not money.

**Baseline summary stays baseline.** With a scenario applied, `/summary` sentences still
describe the baseline and the dashboard labels that panel as such. The scenario's
numbers are in the hero, the chart, and the chat answer.

**Uploads have no payouts.** `SCHEMA.md` has no payout concept, so an uploaded business
shows an empty upcoming-payouts list and its runway only counts issued invoices and
scheduled receipts.

**Fixtures regenerated.** `web/fixtures/*.json` now come from the live API on the danger
dataset (`upload-invalid.json` is still hand-made).

## Language layer and data screen (after the rehearsal)

**A model reader in `src/api/llm_ask.py`, ahead of the team's agent.** The team's
`ScenarioChange` has two types and its lookup tool reads a CSV column that does not
exist, so most questions fell through to the rules. The new reader calls the model
directly (Anthropic SDK, structured output), sees a text sheet of the loaded data plus
the applied changes and recent turns, and can name any change type the engine accepts.
It returns fields only. `agent_bridge._from_model` validates every field against the
dataset (names and ids must exist, days and amounts in range, dates after `as_of`)
before the engine runs. The team's agent is still used when the reader is unavailable
and their module imports; the rules are the last fallback and need no key.

**The answer is still built from engine output.** The model never writes the headline.
After the engine-built answer it may add one sentence. That sentence is kept only if
every dollar amount, date and number in it appears, to the cent, in the facts it was
given, all of which are engine output (`llm_ask.figures_ok`). Otherwise it is dropped
silently. The same check applies to model replies to plain questions about the data,
against the data sheet. This closes the numbers check finding that model prose could
replace the engine answer; the team's explainer stays behind `ASK_MODEL_EXPLAIN`.

**One change per question, said out loud.** The contract returns one change per ask. When
a question asks for two things, or for something that repeats monthly, the first is
modelled and the answer ends "Not included here: ...".

**Plain questions return `understood: false` with `source: "llm"`.** The contract has no
shape for an answer without a change, so a grounded reply ("Payroll is your biggest
cost at ...") uses the not-understood shape. The chat shows it as a normal answer.

**Speed over cost for the wait.** Requests use fast output and low effort with one
attempt and no retry, inside a 13 second overall budget (8 for reading, the note only if
time remains). Measured on the demo data: 2 to 3 seconds per question. All of it can be
turned off with `ASK_MODEL=off`.

**The first screen is a Data workspace, not a landing page.** Feedback after the
rehearsal was that it read as marketing. `/` now has the same top bar as the dashboard
(Forecast and Data tabs), a current-dataset panel with real figures from `/summary`, a
dataset list, and the upload flow as three numbered steps. The navy gradient and the
pastel fill from the design direction are kept as accents on one panel and one row.

**Sync before push.** `git fetch --all`: `origin/main` still at `93704ef`, nothing to merge, nothing switched to team code.

**The Data screen leads with the upload.** Feedback: the screen still felt odd and the
upload should be shown in the demo. The navy panel repeated the dashboard, so it is now
one row ("In the forecast now"), the import steps come next, and the sample datasets
moved to the bottom.

**Sample CSVs are the danger dataset, exported.** The team's `data/sample` CSVs are a
freelancer's books with no customer funds account, so `data/demo/make_csv.py` writes the
danger dataset as three CSVs (`data/demo/csv/`, and `web/public/sample-files/` for the
"Use sample files" button). Uploaded, they give the same 4.3 months and Apr 16, 2027; a
test asserts that and that both copies match the generator. Biweekly payroll and dated
bills are written as scheduled transactions because the upload path only infers monthly
costs.

**"Biggest customer pays late" on data without payouts.** An upload lists expected money
in as invoices, so a late-payout change there is applied as the same delay for the named
payer, or the one owed the most (`_fit_data`). This fixes the dead-end suggested question
noted earlier.

**Sync: merged `origin/main` at `b6c9f98`.** First time main moved. It brings the team's
CSV loader (`src/data/data_processing.py`, `src/data/recurring.py`), optional
`day_of_month` and `skip_dates` on bills, and `processing_warnings` in the forecast
output. Merged cleanly, theirs untouched; all API tests and `make check` pass on the
merged engine.

**Uploads stay on the adapter for now.** The team's loader was tried on the sample CSVs:
it adds every account balance together, so customer funds are counted as operating cash
($4,535,558.58 instead of $349,206.18), and it has no way to tag accounts. That breaks
the one rule of the product, so the upload path was not switched. Logged for the team in
`docs/integration-notes.md`.

**`make test` and an empty team tests folder.** Newer Pythons exit with an error when
`unittest` finds no tests. The target now says so and carries on; real failures still
fail.
