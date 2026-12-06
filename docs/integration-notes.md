# Integration notes

Where teammates' code was missing or did not line up, what glue covers it in `src/api/`,
and who owns the real fix. Nothing under `src/data`, `src/forecast`, `src/agent`,
`src/shared`, `data/sample`, `tests`, or the root docs was edited.

| # | What we found | Glue | Real fix owner |
| --- | --- | --- | --- |
| 1 | `src/data/loader.py`, `recurring.py`, `validate.py` are empty. There is no `load_company_data()`. | `src/api/adapter.py` reads `SCHEMA.md` CSVs and builds engine input. | Ruijia (src/data) |
| 2 | No `run_forecast()` / `run_scenario()` wrappers; the engine exposes `forecast()`, `calculate_runway()`, `scenario_runway()`, `forecast_with_scenario()`. | `src/api` calls the engine functions directly. | Lara (src/forecast), only if the wrappers are still wanted |
| 3 | No `ask()`. `translate_question()` and `explain()` exist but are not chained. | `src/api/agent_bridge.py` | Neha (src/agent) |
| 4 | `src/shared/models.py` `ScenarioChange` has types `late_payment` and `one_time_expense`; `src/forecast/scenarios.py` expects `late_payout`, `delay_invoice`, `add_expense` and nine others, with different field names (`days_late` vs `days`). | Mapping in `agent_bridge.py`. | Neha + Lara: agree one type list |
| 5 | `src/agent/translator.py` builds the agent at import time, so importing it without a model key or `langchain` raises. | Lazy import inside a try, with a timeout, in `agent_bridge.py`. | Neha |
| 6 | `translator.lookup_invoices` reads `data/sample/invoices.csv` and indexes `i["client"]`; that file's column is `counterparty_name`, so the tool raises `KeyError`. It also always reads the sample file, not the loaded dataset. | None possible without editing; the bridge treats a failed translation as a fallback case. | Neha |
| 7 | `explain()` expects a `ScenarioChange` model and a forecast dict. | The bridge passes the model and the scenario forecast. | none |
| 8 | `SCHEMA.md` has no operating vs customer-funds field on accounts. | Tags are sent with the upload (`account_tags`) and stored in the demo datasets. | Ruijia: add an `account_type` column |
| 9 | `tests/*.py` are empty (0 tests run). `data/sample/test_forecast.py` imports `forecast` from `src/` and loads `data/sample_input.json`; neither path exists, so it cannot run from where it sits. | New endpoint tests live in `src/api/tests/`. | Lara: move the test file and fix its paths |
| 10 | Root `requirements.txt` is empty. | `src/api/requirements.txt` | whoever owns packaging |
| 11 | Root `README.md` describes `src/forecast.py` and `data/sample_input.json`; the code is at `src/forecast/engine.py` and `data/sample/sample_input.json`. | `DEMO.md` has working commands. | Lara |
| 12 | No danger dataset. | `data/demo/danger` | Ruijia, if a CSV version is wanted |
| 13 | No `__init__.py` under `src/`; imports work as namespace packages only when run from the repo root. | The Makefile runs everything from the root. | anyone |
| 14 | `ScenarioChange` cannot express most engine changes: no volume change, funding, cancel or delay a cost, or lose a client (widens row 4). | Rules in `agent_bridge.py` cover them; the model path is skipped for those questions. | Neha + Lara |
| 15 | The translator prompt bakes in `date.today()` at import time; forecasts run from the dataset's `as_of`, and the engine ignores anything dated on or before it. | The bridge moves such dates to `as_of` + 1 day. | Neha |
| 16 | `translate_question()` takes no history, so the model cannot resolve follow-ups. | Follow-ups are handled by rules only. | Neha |
| 17 | `late_payment` has only client and invoice, no payout source or processor. | The bridge matches `client` against payout sources, then falls back to the primary processor. | Neha |
| 18 | The explainer prompt is written for freelancers and knows nothing about runway. Model-written answers are not checked against engine numbers. | The bridge passes a compact 90-day summary plus runway before and after. | Neha |
| 19 | `cancel_bill` takes one `bill_id` and there is no recurring `add_expense`. Usage costs are one dated bill per month, so "cancel cloud hosting" removes one month, and "$12k a month" can only be modelled once. The answer text says so. | None. | Lara |
| 20 | The engine drops a one-time bill dated on or before `as_of` with no warning (overdue invoices and payouts do get one), so an overdue supplier bill in an upload vanishes. | None. | Lara |
| 21 | `predict_late` falls back to the average across all payouts when a source has fewer than three past payments, so a new on-time processor inherits another's lateness. | None; the demo data gives both sources enough history. | Lara |
| 22 | `late_payout` by source also shifts a held payout with a hand-set date, and `volume_change` also scales it. | None; the demo numbers account for it. | Lara, if unintended |
| 23 | `src/agent/tools.lookup_invoices` indexes a `client` column the sample CSV does not have, so every tool call raises `KeyError`. | The bridge swaps `translator.load_invoices` at runtime for rows built from the loaded dataset; their file is not edited. | Neha |
| 24 | `ScenarioChange` cannot express volume changes, funding, cancelling or delaying a cost, or follow-ups, and the translator sees no dataset, so it cannot resolve "our processor". | `src/api/llm_ask.py` reads questions against a sheet of the loaded data and covers every engine change type. The team's translator is the second choice. If the team adopts the wider type list, the reader can go. | Neha |
| 25 | `/ask` has no shape for several changes from one question or for a recurring new cost. | The first change is modelled and the answer says what was left out. | Neha, Lara |
| 26 | `src/data/data_processing.build_forecast_input` sums every account into `starting_balance`, so a customer funds (FBO) account is counted as operating cash. On the sample CSVs in `data/demo/csv/` it starts from $4,535,558.58 instead of $349,206.18. It takes no account tags. | Uploads stay on `src/api/adapter.build_engine_input`, which reads only accounts tagged operating. Once the loader takes a set of operating account ids, the adapter's CSV mapping can go. | Whoever owns `src/data` |
| 27 | The same loader rejects an invoice whose issue date is after the snapshot date ("Invalid invoice"), and requires all accounts to share one balance timestamp. | None needed; the sample CSVs satisfy both. | Whoever owns `src/data` |
