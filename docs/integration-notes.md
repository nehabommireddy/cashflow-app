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
