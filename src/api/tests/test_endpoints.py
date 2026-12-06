"""Endpoint happy paths, error codes, and the money-comes-from-the-engine checks."""
import json

from src.api import adapter, main
from src.api.state import session
from src.forecast.engine import forecast
from src.forecast.late_payouts import apply_predictions, predict_late
from src.forecast.runway import calculate_runway, scenario_runway
from src.forecast.scenarios import apply_scenario

from .conftest import FIXTURES, FakeBridge


def raw_input(dataset_id="danger", root=FIXTURES):
    return json.loads((root / dataset_id / "engine_input.json").read_text())


def baseline_input(dataset_id="danger", root=FIXTURES):
    raw = raw_input(dataset_id, root)
    return apply_predictions(raw, predict_late(raw))


def error_code(response):
    body = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message", "details"}
    return body["error"]["code"]


# ---------------------------------------------------------------- health, datasets

def test_health_without_dataset(client):
    assert client.get("/health").json() == {"ok": True, "active": None, "llm": False}


def test_health_llm_false_when_bridge_cannot_be_imported(client, monkeypatch):
    def broken():
        raise ImportError("no bridge")
    monkeypatch.setattr(main, "_bridge", broken)
    assert client.get("/health").json()["llm"] is False


def test_datasets_lists_demo_folders(client):
    body = client.get("/datasets").json()
    assert body["active"] is None
    assert [d["id"] for d in body["datasets"]] == ["normal", "danger"]
    assert all(d["kind"] == "demo" and d["name"] == "Larkfield Pay" for d in body["datasets"])
    assert set(body["datasets"][0]) == {"id", "name", "description", "kind"}


def test_new_dataset_folder_is_discovered(client, demo_dir):
    (demo_dir / "extra").mkdir()
    for name in ("company.json", "engine_input.json"):
        (demo_dir / "extra" / name).write_text((demo_dir / "normal" / name).read_text())
    assert "extra" in [d["id"] for d in client.get("/datasets").json()["datasets"]]
    assert client.post("/datasets/select", json={"id": "extra"}).json() == {"active": "extra"}


def test_select_dataset(client):
    assert client.post("/datasets/select", json={"id": "danger"}).json() == {"active": "danger"}
    assert client.get("/datasets").json()["active"] == "danger"
    assert client.get("/health").json()["active"] == "danger"


def test_select_unknown_dataset_is_404(client):
    r = client.post("/datasets/select", json={"id": "nope"})
    assert r.status_code == 404 and error_code(r) == "unknown_dataset"
    r = client.post("/datasets/select", json={"id": "../danger"})
    assert r.status_code == 404 and error_code(r) == "unknown_dataset"


def test_select_without_id_is_400(client):
    for kwargs in ({"json": {}}, {"json": {"id": 3}}, {"content": b"not json"}):
        r = client.post("/datasets/select", **kwargs)
        assert r.status_code == 400 and error_code(r) == "bad_request"


def test_select_clears_scenario_and_history(danger):
    danger.post("/ask", json={"question": "what if they pay late"})
    assert session.changes and session.history
    danger.post("/datasets/select", json={"id": "normal"})
    assert session.changes == [] and session.history == []
    assert danger.get("/summary").json()["scenario"] is None


def test_demo_dataset_env_preloads(demo_dir, monkeypatch):
    session.clear_all()
    monkeypatch.setenv("DEMO_DATASET", "danger")
    main.create_app()
    assert session.active_id == "danger"
    session.clear_all()
    monkeypatch.setenv("DEMO_DATASET", "missing")
    main.create_app()  # an unknown id must not stop the app from starting
    assert session.active_id is None


def test_unknown_route_uses_error_shape(client):
    r = client.get("/nothing-here")
    assert r.status_code == 404 and error_code(r) == "not_found"


def test_cors_allows_local_web_app(client):
    for origin in ("http://localhost:3000", "http://127.0.0.1:3000"):
        r = client.get("/health", headers={"Origin": origin})
        assert r.headers["access-control-allow-origin"] == origin


# ---------------------------------------------------------------- no dataset, bad days

def test_no_dataset_is_409(client):
    for r in (client.get("/forecast?days=30"), client.get("/summary"),
              client.post("/ask", json={"question": "what if they pay late"})):
        assert r.status_code == 409 and error_code(r) == "no_dataset"
    assert client.post("/reset").json() == {"active": None, "scenario": None}


def test_bad_days_is_400(danger):
    for days in ("45", "0", "abc", "30.0", ""):
        r = danger.get(f"/forecast?days={days}")
        assert r.status_code == 400 and error_code(r) == "bad_days", days


# ---------------------------------------------------------------- forecast

def test_forecast_matches_engine_exactly(danger):
    base = baseline_input()
    for days in (30, 60, 90):
        body = danger.get(f"/forecast?days={days}").json()
        engine = forecast(base, days)
        assert body["days"] == days
        assert body["as_of"] == engine["as_of"] and body["currency"] == engine["currency"]
        assert body["scenario"] is None
        series = body["baseline"]
        assert set(series) == {"starting_balance", "ending_balance", "lowest_balance", "lowest_date",
                               "goes_below_zero", "first_negative_date", "daily", "warnings"}
        for key in ("starting_balance", "ending_balance", "lowest_balance", "lowest_date",
                    "goes_below_zero", "first_negative_date", "warnings"):
            assert series[key] == engine[key], key
        assert len(series["daily"]) == days
        for got, want in zip(series["daily"], engine["daily"]):
            assert set(got) == {"date", "balance", "change", "events"}
            assert got == {k: want[k] for k in ("date", "balance", "change", "events")}


def test_forecast_uses_predicted_late_dates(danger):
    """The baseline is apply_predictions(raw): late payers land on their expected date."""
    raw = raw_input()
    body = danger.get("/forecast?days=30").json()["baseline"]
    assert body["daily"] != [
        {k: d[k] for k in ("date", "balance", "change", "events")} for d in forecast(raw, 30)["daily"]]
    payout_days = {e["id"]: d["date"] for d in body["daily"] for e in d["events"] if e["kind"] == "payout"}
    assert payout_days["po-ng-261211"] == "2026-12-15"


def test_forecast_scenario_series_matches_engine(danger):
    change = FakeBridge.CHANGES["late"]
    danger.post("/ask", json={"question": "what if they pay late"})
    body = danger.get("/forecast?days=60").json()
    base = baseline_input()
    engine = forecast(apply_scenario(base, {k: v for k, v in change.items() if k != "label"}), 60)
    assert body["scenario"]["ending_balance"] == engine["ending_balance"]
    assert body["scenario"]["lowest_balance"] == engine["lowest_balance"]
    assert [d["balance"] for d in body["scenario"]["daily"]] == [d["balance"] for d in engine["daily"]]
    assert [d["date"] for d in body["scenario"]["daily"]] == [d["date"] for d in body["baseline"]["daily"]]
    assert body["baseline"]["ending_balance"] == forecast(base, 60)["ending_balance"]


# ---------------------------------------------------------------- summary

SUMMARY_KEYS = {"dataset", "company", "as_of", "currency", "accounts", "operating_cash", "runway",
                "status", "headline", "summary", "warnings", "upcoming_window_days",
                "upcoming_payouts", "upcoming_costs", "suggested_questions", "scenario"}


def test_summary_matches_engine_exactly(danger):
    base = baseline_input()
    runway, f30, f90 = calculate_runway(base), forecast(base, 30), forecast(base, 90)
    body = danger.get("/summary").json()
    assert set(body) == SUMMARY_KEYS
    assert body["dataset"] == {"id": "danger", "name": "Larkfield Pay", "kind": "demo"}
    assert body["company"] == "Larkfield Pay"
    assert body["as_of"] == base["as_of"]
    assert body["operating_cash"] == f30["starting_balance"] == runway["starting_balance"]
    assert body["runway"] == {"months": runway["months_of_runway"], "cash_out_date": runway["cash_out_date"],
                              "beyond_horizon": False, "max_months": 24}
    assert body["status"] == {"level": "urgent", "label": "Urgent"}
    assert body["warnings"] == f30["warnings"]
    assert body["headline"] == f"About {runway['months_of_runway']} months of operating cash left."
    assert body["summary"][0] == (
        f"At the current pace, operating cash runs out on {adapter.nice_date(runway['cash_out_date'])}.")
    assert body["summary"][1] == (
        f"The lowest point in the next 90 days is {adapter.usd(f90['lowest_balance'])} "
        f"on {adapter.nice_date(f90['lowest_date'])}.")
    assert "$2,350,000.00" in body["summary"][2] and "not counted" in body["summary"][2]
    assert len(body["summary"]) == 3
    assert body["scenario"] is None
    assert len(body["suggested_questions"]) == 3

    costs = [{"id": e["id"], "name": e["name"], "amount": -e["amount"], "date": d["date"]}
             for d in f30["daily"] for e in d["events"] if e["kind"] == "bill"]
    assert [{k: c[k] for k in ("id", "name", "amount", "date")} for c in body["upcoming_costs"]] == costs
    assert all(c["amount"] > 0 for c in body["upcoming_costs"])
    types = {c["id"]: c["cost_type"] for c in body["upcoming_costs"]}
    assert types["payroll"] == "fixed" and types["kyc-2026-12"] == "usage"


def test_summary_upcoming_payouts(danger):
    raw = raw_input()
    predictions = {p["id"]: p for p in predict_late(raw) if p["kind"] == "payout"}
    payouts = danger.get("/summary").json()["upcoming_payouts"]
    assert payouts, "expected payouts in the window"
    assert set(payouts[0]) == {"id", "source", "amount", "scheduled_date", "expected_date", "days_late",
                               "likely_late", "p_late", "overdue", "note"}
    # the held payout: overdue, listed first, with its hand-set release date
    held = payouts[0]
    assert held["id"] == "po-ng-held" and held["overdue"] is True
    assert held["expected_date"] == "2027-01-15" and held["days_late"] == 49
    assert held["note"] == "Release date set by hand"
    # everything else is copied from predict_late()
    for row in payouts[1:]:
        p = predictions[row["id"]]
        assert row["overdue"] is False
        assert (row["amount"], row["scheduled_date"], row["expected_date"], row["days_late"],
                row["p_late"], row["likely_late"], row["note"], row["source"]) == (
            p["amount"], p["scheduled_date"], p["predicted_date"], p["predicted_days_late"],
            p["p_late"], p["likely_late"], p["note"], p["counterparty"])
        assert "2026-12-05" < min(row["scheduled_date"], row["expected_date"]) <= "2027-01-04"
    expected_dates = [r["expected_date"] for r in payouts[1:]]
    assert expected_dates == sorted(expected_dates)
    assert not any(r["id"].startswith("po-ng-1") for r in payouts), "received payouts are not upcoming"


def test_summary_beyond_horizon(client):
    client.post("/datasets/select", json={"id": "normal"})
    body = client.get("/summary").json()
    runway = calculate_runway(baseline_input("normal"))
    assert runway["runway_beyond_horizon"] is True
    assert body["runway"] == {"months": None, "cash_out_date": None, "beyond_horizon": True, "max_months": 24}
    assert body["status"] == {"level": "safe", "label": "Safe"}
    assert body["headline"] == "More than 24 months of operating cash."


def test_summary_stays_baseline_when_scenario_applied(danger):
    before = danger.get("/summary").json()
    danger.post("/ask", json={"question": "what if they pay late"})
    after = danger.get("/summary").json()
    assert after["scenario"] is not None
    for key in SUMMARY_KEYS - {"scenario"}:
        assert after[key] == before[key], key


def test_status_thresholds():
    def status(months, beyond=False):
        return adapter.shape_status({"months_of_runway": months, "runway_beyond_horizon": beyond})["level"]
    assert [status(m) for m in (0.0, 5.9, 6.0, 11.9, 12.0, 23.0)] == [
        "urgent", "urgent", "watch", "watch", "safe", "safe"]
    assert status(None, beyond=True) == "safe"


def test_money_and_date_formatting():
    assert adapter.usd(12345.67) == "$12,345.67"
    assert adapter.usd(-1840.5) == "-$1,840.50"
    assert adapter.nice_date("2027-03-06") == "Mar 6, 2027"


# ---------------------------------------------------------------- customer funds never count

def test_customer_funds_balance_never_reaches_engine(client, demo_dir):
    client.post("/datasets/select", json={"id": "danger"})
    before_summary = client.get("/summary").json()
    before_forecast = client.get("/forecast?days=90").json()
    assert session.dataset["baseline"]["starting_balance"] == 318400.0

    company_path = demo_dir / "danger" / "company.json"
    company = json.loads(company_path.read_text())
    fbo = next(a for a in company["accounts"] if a["type"] == "customer_funds")
    fbo["balance"] = 99_000_000.0
    company_path.write_text(json.dumps(company))
    client.post("/datasets/select", json={"id": "danger"})

    after_summary = client.get("/summary").json()
    listed = next(a for a in after_summary["accounts"] if a["type"] == "customer_funds")
    assert listed["balance"] == 99_000_000.0 and listed["counts_toward_runway"] is False
    assert any("$99,000,000.00" in line for line in after_summary["summary"])
    for key in ("operating_cash", "runway", "status", "headline", "upcoming_costs", "upcoming_payouts"):
        assert after_summary[key] == before_summary[key], key
    assert client.get("/forecast?days=90").json() == before_forecast
    assert session.dataset["baseline"]["starting_balance"] == 318400.0
    assert session.dataset["raw"]["starting_balance"] == 318400.0


# ---------------------------------------------------------------- ask, stacking, reset

def scenario_keys():
    return {"changes", "runway_before", "runway_after", "status_before", "status_after",
            "months_change", "engine_summary"}


def test_ask_applies_one_change(danger, bridge):
    change = FakeBridge.CHANGES["late"]
    engine_change = {k: v for k, v in change.items() if k != "label"}
    base = baseline_input()
    report = scenario_runway(base, engine_change)

    body = danger.post("/ask", json={"question": "what if they pay late"}).json()
    assert set(body) == {"question", "understood", "answer", "source", "change", "scenario"}
    assert body["understood"] is True and body["source"] == "fallback"
    assert body["question"] == "what if they pay late"
    assert body["change"] == change
    scenario = body["scenario"]
    assert set(scenario) == scenario_keys()
    assert scenario["changes"] == [change]
    assert scenario["runway_before"]["cash_out_date"] == calculate_runway(base)["cash_out_date"]
    assert scenario["runway_before"]["months"] == report["baseline"]["months_of_runway"]
    assert scenario["runway_after"]["months"] == report["after"]["months_of_runway"]
    assert scenario["runway_after"]["cash_out_date"] == report["after"]["cash_out_date"]
    assert scenario["months_change"] == report["months_change"]
    assert scenario["engine_summary"] == report["summary"]
    assert danger.get("/summary").json()["scenario"] == scenario

    call = bridge.calls[0]
    assert call["data"] == base and call["applied"] == []
    assert call["context"] == {"primary_processor": "Northgate Payments", "as_of": "2026-12-05",
                               "company": "Larkfield Pay"}


def test_changes_stack_and_reset_clears(danger, bridge):
    base = baseline_input()
    first = danger.post("/ask", json={"question": "what if they pay late"}).json()
    assert first["scenario"]["months_change"] is not None

    second = danger.post("/ask", json={"question": "add an expense"}).json()
    scenario = second["scenario"]
    assert [c["type"] for c in scenario["changes"]] == ["late_payout", "add_expense"]
    assert scenario["months_change"] is None and scenario["engine_summary"] is None
    assert bridge.calls[1]["applied"] == [FakeBridge.CHANGES["late"]]
    # the second question sees the first exchange as history
    assert [h["role"] for h in bridge.calls[1]["history"]] == ["user", "assistant"]

    stacked = base
    for key in ("late", "expense"):
        stacked = apply_scenario(stacked, {k: v for k, v in FakeBridge.CHANGES[key].items() if k != "label"})
    after = calculate_runway(stacked)
    assert scenario["runway_after"] == {"months": after["months_of_runway"], "cash_out_date": after["cash_out_date"],
                                        "beyond_horizon": after["runway_beyond_horizon"], "max_months": 24}
    before = calculate_runway(base)
    assert scenario["runway_before"]["cash_out_date"] == before["cash_out_date"]
    forecast_body = danger.get("/forecast?days=90").json()
    assert forecast_body["scenario"]["ending_balance"] == forecast(stacked, 90)["ending_balance"]

    assert danger.post("/reset").json() == {"active": "danger", "scenario": None}
    assert danger.get("/summary").json()["scenario"] is None
    assert danger.get("/forecast?days=90").json()["scenario"] is None
    assert session.history == []


def test_ask_not_understood_keeps_existing_scenario(danger):
    body = danger.post("/ask", json={"question": "what is the weather"}).json()
    assert body["understood"] is False and body["change"] is None and body["scenario"] is None
    assert body["answer"]

    applied = danger.post("/ask", json={"question": "what if they pay late"}).json()["scenario"]
    body = danger.post("/ask", json={"question": "what is the weather"}).json()
    assert body["understood"] is False and body["change"] is None
    assert body["scenario"] == applied


def test_ask_change_rejected_by_engine_is_not_pushed(danger):
    r = danger.post("/ask", json={"question": "this one is broken"})
    body = r.json()
    assert r.status_code == 200
    assert body["understood"] is False and body["change"] is None and body["scenario"] is None
    assert "Nobody" in body["answer"]
    assert session.changes == []
    assert danger.get("/forecast?days=30").json()["scenario"] is None


def test_ask_uses_request_history_when_given(danger, bridge):
    history = [{"role": "user", "content": "hello"}, {"role": "assistant", "content": "hi"}]
    danger.post("/ask", json={"question": "what is the weather", "history": history})
    assert bridge.calls[0]["history"] == history


def test_ask_bad_request(danger):
    for payload in ({}, {"question": ""}, {"question": "   "}, {"question": 5}):
        r = danger.post("/ask", json=payload)
        assert r.status_code == 400 and error_code(r) == "bad_request"


def test_ask_survives_missing_or_failing_bridge(danger, monkeypatch):
    def broken():
        raise ImportError("no bridge")
    monkeypatch.setattr(main, "_bridge", broken)
    r = danger.post("/ask", json={"question": "what if they pay late"})
    body = r.json()
    assert r.status_code == 200
    assert body["understood"] is False and body["change"] is None and body["source"] == "fallback"
    assert body["answer"]


def test_ask_understood_without_change_is_not_understood(danger, monkeypatch, bridge):
    monkeypatch.setattr(bridge, "ask", lambda *a, **k: {"understood": True, "answer": "ok",
                                                         "source": "llm", "change": None})
    body = danger.post("/ask", json={"question": "anything"}).json()
    assert body["understood"] is False and body["change"] is None and body["source"] == "llm"
