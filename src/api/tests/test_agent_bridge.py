"""agent_bridge.ask: the built-in rules, the engine-backed answers, and the agent path
(simulated with fakes, since the team's agent cannot be imported without its library)."""
import re
import time
from datetime import date, timedelta

import pytest

from src.api import agent_bridge as bridge
from src.forecast.engine import add_months, forecast
from src.forecast.late_payouts import apply_predictions, predict_late
from src.forecast.runway import calculate_runway
from src.forecast.scenarios import apply_scenario
from src.shared.models import ScenarioChange

AS_OF = date(2026, 12, 5)
NG, BL = "Northgate Payments", "Brightline Card Network"
CONTEXT = {"primary_processor": NG, "as_of": AS_OF.isoformat(), "company": "Larkfield Pay"}
DEMO_QUESTIONS = (
    "What if our processor pays 30 days late?",
    "What if payment volume drops 20%?",
    "What if we close a $400k bridge round on Feb 1?",
)


def build():
    """Danger-style engine input: a held payout, weekly and biweekly payouts for 24 months,
    biweekly payroll, and usage costs stored as one dated bill per month."""
    bills = [
        {"id": "payroll", "name": "Payroll", "amount": 71500, "frequency": "biweekly", "next_due": "2026-12-11", "category": "fixed"},
        {"id": "rent", "name": "Office lease", "amount": 9500, "frequency": "monthly", "next_due": "2027-01-01", "category": "fixed"},
        {"id": "bank-program", "name": "Sponsor bank program fee", "amount": 12000, "frequency": "monthly", "next_due": "2026-12-08", "category": "fixed"},
    ]
    kyc, cloud = 21000.0, 14000.0
    for n in range(24):
        d1, d2 = add_months(date(2026, 12, 10), n), add_months(date(2026, 12, 18), n)
        bills.append({"id": f"kyc-{d1:%Y-%m}", "name": "Veridian KYC checks", "amount": round(kyc, 2), "frequency": "one_time", "next_due": d1.isoformat(), "category": "usage"})
        bills.append({"id": f"cloud-{d2:%Y-%m}", "name": "Cloud hosting", "amount": round(cloud, 2), "frequency": "one_time", "next_due": d2.isoformat(), "category": "usage"})
        kyc *= 1.06
        cloud *= 1.04
    payouts = []
    d = AS_OF - timedelta(days=7 * 27 + 1)
    amt = 19400.0
    lates = [4, 3, 5, 4, 4, 3, 5, 4, 2, 4, 5, 3, 4]
    for i in range(26):
        d += timedelta(days=7)
        payouts.append({"id": f"po-ng-{d:%m%d}", "source": NG, "amount": round(amt, 2), "scheduled_date": d.isoformat(), "status": "received", "paid_date": (d + timedelta(days=lates[i % len(lates)])).isoformat()})
        amt *= 1.012
    payouts[-1].update(status="pending", amount=88400.0, id="po-ng-held")
    del payouts[-1]["paid_date"]
    payouts[-1]["scheduled_date"] = "2026-11-27"
    payouts[-1]["expected_date"] = "2027-01-15"
    d = AS_OF - timedelta(days=14 * 13 + 3)
    bamt = 8200.0
    for i in range(12):
        d += timedelta(days=14)
        payouts.append({"id": f"po-bl-{d:%m%d}", "source": BL, "amount": round(bamt, 2), "scheduled_date": d.isoformat(), "status": "received", "paid_date": d.isoformat()})
        bamt *= 1.01
    d = date(2026, 12, 11)
    while d <= add_months(AS_OF, 24):
        payouts.append({"id": f"po-ng-{d:%y%m%d}", "source": NG, "amount": round(amt, 2), "scheduled_date": d.isoformat(), "status": "scheduled"})
        amt *= 1.006
        d += timedelta(days=7)
    d = date(2026, 12, 14)
    while d <= add_months(AS_OF, 24):
        payouts.append({"id": f"po-bl-{d:%y%m%d}", "source": BL, "amount": round(bamt, 2), "scheduled_date": d.isoformat(), "status": "scheduled"})
        bamt *= 1.006
        d += timedelta(days=14)
    return {"account_id": "acct_operating", "currency": "USD", "as_of": AS_OF.isoformat(), "starting_balance": 318400.0,
            "recurring_bills": bills, "invoices": [], "payouts": payouts}


@pytest.fixture(scope="module")
def data():
    raw = build()
    return apply_predictions(raw, predict_late(raw))


@pytest.fixture(scope="module")
def invoice_data(data):
    """The same company plus two invoice clients."""
    out = dict(data)
    out["invoices"] = [
        {"id": "INV-104", "client": "Acme Corp", "amount": 40000, "due_date": "2027-01-10", "status": "unpaid"},
        {"id": "INV-105", "client": "Globex", "amount": 25000, "due_date": "2027-01-20", "status": "unpaid"},
    ]
    return out


@pytest.fixture(autouse=True)
def no_agent(monkeypatch):
    """The rules path, whatever keys the machine running the tests has."""
    monkeypatch.setattr(bridge, "_load_agent", lambda: (None, None))
    monkeypatch.setattr(bridge.llm_ask, "available", lambda: False)


def ask(question, data, **kwargs):
    kwargs.setdefault("context", CONTEXT)
    return bridge.ask(question, data=data, **kwargs)


def engine_change(result):
    return {k: v for k, v in result["change"].items() if k != "label"}


def nice(iso):
    d = date.fromisoformat(iso)
    return f"{d:%b} {d.day}, {d.year}"


# ---------------------------------------------------------------- the three demo questions

def test_demo_late_processor(data):
    r = ask(DEMO_QUESTIONS[0], data)
    assert r["understood"] is True and r["source"] == "fallback"
    assert r["change"] == {"type": "late_payout", "source": NG, "days": 30,
                           "label": "Northgate Payments pays 30 days late"}
    before, after = calculate_runway(data), calculate_runway(apply_scenario(data, engine_change(r)))
    assert after["cash_out_date"] < before["cash_out_date"]
    assert r["answer"].startswith(
        f"If {NG} pays 30 days late, operating cash runs out on {nice(after['cash_out_date'])} "
        f"instead of {nice(before['cash_out_date'])}.")
    assert f"Runway goes from {before['months_of_runway']:.1f} to {after['months_of_runway']:.1f} months." in r["answer"]


def test_demo_volume_drop(data):
    r = ask(DEMO_QUESTIONS[1], data)
    assert r["understood"] is True and r["source"] == "fallback"
    assert r["change"] == {"type": "volume_change", "factor": 0.8, "applies_to": "payouts",
                           "label": "Payout volume down 20%"}
    after = calculate_runway(apply_scenario(data, engine_change(r)))
    assert nice(after["cash_out_date"]) in r["answer"]
    assert "drops 20%" in r["answer"]


def test_demo_bridge_round(data):
    r = ask(DEMO_QUESTIONS[2], data)
    assert r["understood"] is True and r["source"] == "fallback"
    assert r["change"] == {"type": "add_income", "amount": 400000.0, "date": "2027-02-01", "name": "Bridge round",
                           "label": "Bridge round of $400,000.00 on Feb 1, 2027"}
    before, after = calculate_runway(data), calculate_runway(apply_scenario(data, engine_change(r)))
    assert after["cash_out_date"] > before["cash_out_date"]
    assert r["answer"].startswith(
        f"With a $400,000.00 bridge round on Feb 1, 2027, operating cash lasts until {nice(after['cash_out_date'])}")


@pytest.mark.parametrize("question", DEMO_QUESTIONS)
def test_demo_questions_survive_small_wording_changes(data, question):
    expected = ask(question, data)["change"]
    for variant in (question.upper(), question.lower(), question.rstrip("?"), "  " + question + "  ",
                    question.replace("What if", "what happens if"), question.replace("What if ", "Suppose ")):
        assert ask(variant, data)["change"] == expected, variant


def test_answers_are_deterministic(data):
    for question in DEMO_QUESTIONS:
        assert ask(question, data) == ask(question, data)


def test_answers_have_no_dashes_or_vendor_words(data):
    for question in DEMO_QUESTIONS + ("what is the weather", ""):
        answer = ask(question, data)["answer"]
        assert "—" not in answer and "–" not in answer
        for word in ("llm", "model", "fallback", "regex", "agent"):
            assert word not in answer.lower()


# ---------------------------------------------------------------- paraphrases

PARAPHRASES = [
    ("what if payouts arrive two weeks late", {"type": "late_payout", "source": NG, "days": 14}),
    ("What if our processor is a week late?", {"type": "late_payout", "source": NG, "days": 7}),
    ("what if the processor delays settlements by a month", {"type": "late_payout", "source": NG, "days": 30}),
    ("What if payouts are delayed 2 months?", {"type": "late_payout", "source": NG, "days": 60}),
    ("Brightline Card Network pays 10 days late", {"type": "late_payout", "source": BL, "days": 10}),
    ("what if brightline pays 10 days late?", {"type": "late_payout", "source": BL, "days": 10}),
    ("What if Northgate holds our payouts for a month?", {"type": "late_payout", "source": NG, "days": 30}),
    ("What if there is a 45-day delay on payouts?", {"type": "late_payout", "source": NG, "days": 45}),
    ("revenue falls by 15 percent", {"type": "volume_change", "factor": 0.85, "applies_to": "payouts"}),
    ("income grows 10%", {"type": "volume_change", "factor": 1.1, "applies_to": "payouts"}),
    ("What if sales are down 12.5%?", {"type": "volume_change", "factor": 0.875, "applies_to": "payouts"}),
    ("What if we see a 20% drop in payment volume?", {"type": "volume_change", "factor": 0.8, "applies_to": "payouts"}),
    ("we raise $1.5M on March 15", {"type": "add_income", "amount": 1500000.0, "date": "2027-03-15", "name": "Raise"}),
    ("we get a $250,000 grant in January", {"type": "add_income", "amount": 250000.0, "date": "2027-01-01", "name": "Grant"}),
    ("What if we close a 400000 round on 2027-02-01?", {"type": "add_income", "amount": 400000.0, "date": "2027-02-01", "name": "Funding round"}),
    ("what if we close a $400K bridge round on February 1st", {"type": "add_income", "amount": 400000.0, "date": "2027-02-01", "name": "Bridge round"}),
    ("What if we land a $2 million investment next month?", {"type": "add_income", "amount": 2000000.0, "date": "2027-01-01", "name": "Investment"}),
    ("What if we spend $50k on a compliance audit in January?", {"type": "add_expense", "amount": 50000.0, "date": "2027-01-01", "name": "Compliance audit"}),
    ("add a $5,000 expense next month", {"type": "add_expense", "amount": 5000.0, "date": "2027-01-01", "name": "One-time expense"}),
    ("hire an engineer at $12k a month", {"type": "add_expense", "amount": 12000.0, "date": "2026-12-06", "name": "Engineer hire"}),
    ("What if we pay $30k for a new server in March?", {"type": "add_expense", "amount": 30000.0, "date": "2027-03-01", "name": "Server"}),
    ("what if we pause payroll", {"type": "cancel_bill", "bill_id": "payroll"}),
    ("What if we cut the office lease?", {"type": "cancel_bill", "bill_id": "rent"}),
    ("what if we drop the sponsor bank fee", {"type": "cancel_bill", "bill_id": "bank-program"}),
    ("What if we cancel cloud hosting?", {"type": "cancel_bill", "bill_id": "cloud-2026-12"}),
    ("delay rent by 10 days", {"type": "delay_bill", "bill_id": "rent", "days": 10}),
    ("What if we push payroll back a week?", {"type": "delay_bill", "bill_id": "payroll", "days": 7}),
]


@pytest.mark.parametrize("question,expected", PARAPHRASES)
def test_paraphrases(data, question, expected):
    r = ask(question, data)
    assert r["understood"] is True, r["answer"]
    assert r["source"] == "fallback"
    assert engine_change(r) == expected
    assert isinstance(r["change"]["label"], str) and r["change"]["label"]
    apply_scenario(data, engine_change(r))  # the engine accepts it
    after = calculate_runway(apply_scenario(data, engine_change(r)))
    if after["cash_out_date"]:
        assert nice(after["cash_out_date"]) in r["answer"]
    else:
        assert "more than 24 months" in r["answer"]


def test_labels(data):
    assert ask("income grows 10%", data)["change"]["label"] == "Payout volume up 10%"
    assert ask("What if sales are down 12.5%?", data)["change"]["label"] == "Payout volume down 12.5%"
    assert ask("what if we pause payroll", data)["change"]["label"] == "Cancel Payroll"
    assert ask("What if we cancel cloud hosting?", data)["change"]["label"] == "Cancel the Dec 18, 2026 Cloud hosting bill"
    assert ask("What if our processor is a day late?", data)["change"]["label"] == f"{NG} pays 1 day late"


def test_no_primary_processor_means_all_payouts(data):
    for context in (None, {}, {"primary_processor": None}, {"primary_processor": "Someone Else"}):
        r = bridge.ask(DEMO_QUESTIONS[0], data=data, context=context)
        assert r["understood"] is True
        assert r["change"] == {"type": "late_payout", "days": 30, "label": "Payouts arrive 30 days late"}
        assert r["answer"].startswith("If payouts arrive 30 days late")


def test_volume_applies_to_everything_without_payouts():
    data = {"as_of": "2026-12-05", "starting_balance": 50000, "invoices": [
        {"id": "INV-1", "client": "Acme Corp", "amount": 20000, "due_date": "2027-01-10", "status": "unpaid"}],
        "recurring_bills": [{"id": "rent", "name": "Rent", "amount": 9000, "frequency": "monthly", "next_due": "2027-01-01"}]}
    r = ask("What if revenue drops 20%?", data)
    assert engine_change(r) == {"type": "volume_change", "factor": 0.8, "applies_to": "all"}
    assert r["change"]["label"] == "Income down 20%"


def test_dates_resolve_after_as_of_not_todays_clock(data):
    shifted = dict(data, as_of="2027-03-10")
    assert ask("we raise $1M on Feb 1", shifted)["change"]["date"] == "2028-02-01"
    assert ask("we raise $1M on March 15", shifted)["change"]["date"] == "2027-03-15"
    assert ask("we raise $1M next month", shifted)["change"]["date"] == "2027-04-01"
    assert ask("we raise $1M", shifted)["change"]["date"] == "2027-03-11"


def test_date_in_the_past_is_explained(data):
    r = ask("what if we raise $2M on Nov 1 2026", data)
    assert r["understood"] is False and r["change"] is None
    assert "Nov 1, 2026" in r["answer"]


def test_client_questions(invoice_data):
    r = ask("What if Acme pays 20 days late?", invoice_data)
    assert engine_change(r) == {"type": "delay_client", "client": "Acme Corp", "days": 20}
    assert r["change"]["label"] == "Acme Corp pays 20 days late"
    r = ask("What if we lose Globex?", invoice_data)
    assert engine_change(r) == {"type": "lose_client", "client": "Globex"}
    assert r["change"]["label"] == "Lose Globex"
    for result in (r, ask("What if Acme pays 20 days late?", invoice_data)):
        apply_scenario(invoice_data, engine_change(result))


# ---------------------------------------------------------------- not understood

@pytest.mark.parametrize("question", [
    "What is the weather?", "hello", "What if costs rise 10%?", "what if we cut $20k of costs",
    "How much runway do we have?", "what about 60 days?",
])
def test_unknown_question(data, question):
    r = ask(question, data)
    assert r == {"understood": False, "answer": bridge.HELP, "source": "fallback", "change": None}
    assert "What if our processor pays 30 days late?" in r["answer"]


def test_unknown_bill_name(data):
    r = ask("What if we cancel the Zorblat subscription?", data)
    assert r["understood"] is False and r["change"] is None and r["source"] == "fallback"
    assert "Payroll" in r["answer"]


def test_engine_rejection_becomes_a_sentence(data):
    r = ask("What if our funding round closes 2 months late?", data)  # no raises in the data
    assert r["understood"] is False and r["change"] is None
    assert r["answer"] == "There is no funding round in this data to delay."
    assert bridge._friendly_engine_error("no payouts from 'Nobody' (known sources: A, B)") == \
        "I couldn't find any payouts from Nobody. Payout sources in this data: A, B."


# ---------------------------------------------------------------- follow-ups and stacking

def test_follow_up_reuses_last_applied_change(data):
    first = ask("What if Brightline pays 30 days late?", data)
    r = ask("what about 60 days?", data, applied=[first["change"]])
    assert engine_change(r) == {"type": "late_payout", "source": BL, "days": 60}
    assert r["change"]["label"] == f"{BL} pays 60 days late"
    r = ask("and if it's only two weeks?", data, applied=[first["change"]])
    assert engine_change(r) == {"type": "late_payout", "source": BL, "days": 14}


def test_follow_up_reuses_last_question_in_history(data):
    history = [{"role": "user", "content": "What if Brightline pays 30 days late?"},
               {"role": "assistant", "content": "..."}]
    r = ask("What about 60 days?", data, history=history)
    assert engine_change(r) == {"type": "late_payout", "source": BL, "days": 60}
    history = [{"role": "user", "content": DEMO_QUESTIONS[1]}, {"role": "assistant", "content": "..."},
               {"role": "user", "content": "what about 35%?"}]  # current question already logged
    r = ask("what about 35%?", data, history=history)
    assert engine_change(r) == {"type": "volume_change", "factor": 0.65, "applies_to": "payouts"}
    history = [{"role": "user", "content": DEMO_QUESTIONS[2]}]
    r = ask("what about $600k?", data, history=history)
    assert engine_change(r) == {"type": "add_income", "amount": 600000.0, "date": "2027-02-01", "name": "Bridge round"}


def test_a_full_question_is_not_treated_as_a_follow_up(data):
    first = ask(DEMO_QUESTIONS[0], data)
    r = ask(DEMO_QUESTIONS[1], data, applied=[first["change"]])
    assert r["change"]["type"] == "volume_change"


def test_stacked_answer_uses_engine_numbers(data):
    first = ask(DEMO_QUESTIONS[0], data)
    r = ask(DEMO_QUESTIONS[2], data, applied=[first["change"]])
    assert r["understood"] is True
    stacked = apply_scenario(apply_scenario(data, engine_change(first)), engine_change(r))
    before, after = calculate_runway(data), calculate_runway(stacked)
    assert r["answer"].startswith("With the earlier change still applied and a $400,000.00 bridge round on Feb 1, 2027,")
    assert nice(after["cash_out_date"]) in r["answer"] and nice(before["cash_out_date"]) in r["answer"]
    assert f"Runway goes from {before['months_of_runway']:.1f} to {after['months_of_runway']:.1f} months." in r["answer"]


def test_no_effect_answer(data):
    r = ask("What if our processor pays 1 day late?", data)
    before = calculate_runway(data)
    assert calculate_runway(apply_scenario(data, engine_change(r)))["cash_out_date"] == before["cash_out_date"]
    assert r["answer"].startswith(
        f"If {NG} pays 1 day late, that doesn't move the cash-out date: operating cash still runs out on "
        f"{nice(before['cash_out_date'])}.")


def test_beyond_horizon_answer(data):
    r = ask("What if we raise $5M on Jan 15?", data)
    assert calculate_runway(apply_scenario(data, engine_change(r)))["cash_out_date"] is None
    assert "operating cash lasts more than 24 months" in r["answer"]


def test_negative_balance_is_mentioned_with_engine_values(data):
    r = ask(DEMO_QUESTIONS[0], data)
    f90 = forecast(apply_scenario(data, engine_change(r)), 90)
    assert f90["goes_below_zero"]
    assert f"The balance first goes negative on {nice(f90['first_negative_date'])}" in r["answer"]
    assert f"-${abs(f90['lowest_balance']):,.2f} on {nice(f90['lowest_date'])}" in r["answer"]


# ---------------------------------------------------------------- never raises

@pytest.mark.parametrize("question", ["", "   ", None, 42, "?" * 5000, "what if $ % late days 99999999999 days late",
                                      "What if payouts are 999999999 days late?", "raise $1e999 on Feb 30",
                                      "spend $0 on nothing", "\x00\n\t", "What if volume drops 250%?"])
def test_never_raises_on_garbage_questions(data, question):
    r = bridge.ask(question, None, data=data, applied=None, context=None)
    assert set(r) == {"understood", "answer", "source", "change"}
    assert isinstance(r["answer"], str) and r["answer"]
    if r["understood"]:
        apply_scenario(data, engine_change(r))
    else:
        assert r["change"] is None


@pytest.mark.parametrize("bad_data", [None, {}, [], {"as_of": "not a date"}, {"as_of": "2026-12-05"},
                                      {"as_of": "2026-12-05", "starting_balance": "x", "recurring_bills": [{}], "invoices": [{}]}])
def test_never_raises_on_bad_data(bad_data):
    for question in DEMO_QUESTIONS + ("cancel payroll", "Acme pays 10 days late"):
        r = bridge.ask(question, data=bad_data)
        assert r["understood"] is False and r["change"] is None and r["answer"]


def test_never_raises_on_bad_history_and_applied(data):
    r = bridge.ask("what about 60 days?", [None, "x", {"role": "user"}, {"role": "user", "content": 5}],
                   data=data, applied=["junk", {"type": "nope"}, {"type": "late_payout", "source": "Nobody", "days": 3}],
                   context="not a dict")
    assert set(r) == {"understood", "answer", "source", "change"}


def test_llm_available_is_false_and_quiet_without_a_key(monkeypatch):
    monkeypatch.undo()  # use the real loader
    monkeypatch.setattr(bridge, "_agent_cache", None)
    for name in bridge.MODEL_KEY_VARS:
        monkeypatch.delenv(name, raising=False)
    assert bridge.llm_available() is False
    assert bridge.llm_available() is False  # cached


def test_llm_available_survives_a_broken_loader(monkeypatch):
    def boom():
        raise RuntimeError("import failed")
    monkeypatch.setattr(bridge, "_load_agent", boom)
    assert bridge.llm_available() is False


# ---------------------------------------------------------------- the agent path, simulated

def use_agent(monkeypatch, translate, explain=None):
    monkeypatch.setattr(bridge, "_load_agent", lambda: (translate, explain))


def test_agent_late_payment_maps_to_late_payout(data, monkeypatch):
    seen = {}

    def translate(question):
        return ScenarioChange(type="late_payment", description="Northgate pays late",
                              client="northgate", invoice_id="INV-999", days_late=21)

    def explain(question, change, forecast_dict):
        seen.update(question=question, change=change, forecast=forecast_dict)
        return "You run short on Feb 5 — plan for it."

    use_agent(monkeypatch, translate, explain)
    assert bridge.llm_available() is True

    # By default the model picks the change and the answer is built from engine numbers.
    r = ask("What if Northgate is three weeks late?", data)
    assert r["understood"] is True and r["source"] == "llm"
    assert r["change"] == {"type": "late_payout", "days": 21, "source": NG, "label": f"{NG} pays 21 days late"}
    assert r["answer"].startswith(f"If {NG} pays 21 days late")
    assert not seen

    # With ASK_MODEL_EXPLAIN the team's explainer writes it, and is told the resolved target.
    monkeypatch.setenv("ASK_MODEL_EXPLAIN", "1")
    r = ask("What if Northgate is three weeks late?", data)
    assert r["answer"] == "You run short on Feb 5, plan for it."
    assert seen["change"].client == NG
    assert isinstance(seen["change"], ScenarioChange)
    after = calculate_runway(apply_scenario(data, engine_change(r)))
    assert seen["forecast"]["runway_after"]["cash_out_date"] == after["cash_out_date"]
    assert seen["forecast"]["horizon_days"] == 90 and "daily" not in seen["forecast"]


def test_agent_late_payment_without_a_known_name_uses_primary_processor(data, monkeypatch):
    use_agent(monkeypatch, lambda q: ScenarioChange(type="late_payment", description="x", client="the processor", days_late=30))
    r = ask(DEMO_QUESTIONS[0], data)
    assert r["source"] == "llm"
    assert engine_change(r) == {"type": "late_payout", "source": NG, "days": 30}
    assert r["answer"] == bridge._template(  # template is used when explain is missing
        engine_change(r), data, bridge._run(data, [], engine_change(r)), [])


def test_agent_late_payment_maps_to_invoice_and_client(invoice_data, monkeypatch):
    use_agent(monkeypatch, lambda q: ScenarioChange(type="late_payment", description="x", client="Acme", invoice_id="inv-104", days_late=15))
    r = ask("What if Acme pays invoice INV-104 15 days late?", invoice_data)
    assert r["source"] == "llm"
    assert engine_change(r) == {"type": "delay_invoice", "invoice_id": "INV-104", "days": 15}
    use_agent(monkeypatch, lambda q: ScenarioChange(type="late_payment", description="x", client="acme", days_late=15))
    r = ask("What if Acme pays 15 days late?", invoice_data)
    assert engine_change(r) == {"type": "delay_client", "client": "Acme Corp", "days": 15}
    apply_scenario(invoice_data, engine_change(r))


def test_agent_one_time_expense(data, monkeypatch):
    use_agent(monkeypatch, lambda q: ScenarioChange(type="one_time_expense", description="Laptop",
                                                    amount=1200, date=date(2027, 1, 4)))
    r = ask("What if I buy a $1,200 laptop on Jan 4?", data)
    assert r["understood"] is True and r["source"] == "llm"
    assert r["change"] == {"type": "add_expense", "amount": 1200.0, "date": "2027-01-04", "name": "Laptop",
                           "label": "Laptop of $1,200.00 on Jan 4, 2027"}
    apply_scenario(data, engine_change(r))


def test_agent_expense_without_a_date_lands_the_day_after_as_of(data, monkeypatch):
    use_agent(monkeypatch, lambda q: ScenarioChange(type="one_time_expense", amount=900,
                                                    description="Buy a $900 monitor today", date=date(2026, 1, 1)))
    r = ask("What if I buy a $900 monitor?", data)
    assert r["source"] == "llm" and r["change"]["date"] == "2026-12-06"
    assert r["change"]["label"] == "One-time expense of $900.00 on Dec 6, 2026"


def test_agent_missing_numbers_falls_back_to_rules(data, monkeypatch):
    use_agent(monkeypatch, lambda q: ScenarioChange(type="late_payment", description="How late?", client="processor"))
    r = ask(DEMO_QUESTIONS[0], data)
    assert r["source"] == "fallback" and engine_change(r) == {"type": "late_payout", "source": NG, "days": 30}
    use_agent(monkeypatch, lambda q: ScenarioChange(type="one_time_expense", description="How much?"))
    r = ask("What is the weather?", data)
    assert r["understood"] is False and r["source"] == "fallback"


def test_agent_is_not_asked_about_things_it_cannot_express(data, monkeypatch):
    calls = []

    def translate(question):
        calls.append(question)
        return ScenarioChange(type="one_time_expense", description="Bridge round", amount=400000, date=date(2027, 2, 1))

    use_agent(monkeypatch, translate)
    assert ask(DEMO_QUESTIONS[1], data)["change"]["type"] == "volume_change"
    r = ask(DEMO_QUESTIONS[2], data)
    assert r["change"]["type"] == "add_income" and r["source"] == "fallback"
    assert calls == []


def test_agent_raising_falls_back(data, monkeypatch):
    def translate(question):
        raise KeyError("client")  # what lookup_invoices does on the sample CSV

    use_agent(monkeypatch, translate)
    r = ask(DEMO_QUESTIONS[0], data)
    assert r["understood"] is True and r["source"] == "fallback"
    assert engine_change(r) == {"type": "late_payout", "source": NG, "days": 30}

    def bail(question):
        raise SystemExit(1)

    use_agent(monkeypatch, bail)
    assert ask(DEMO_QUESTIONS[0], data)["source"] == "fallback"


def test_agent_timeout_falls_back(data, monkeypatch):
    monkeypatch.setenv("ASK_TIMEOUT_SECONDS", "0.2")

    def translate(question):
        time.sleep(1.5)
        return ScenarioChange(type="late_payment", description="x", client="northgate", days_late=99)

    use_agent(monkeypatch, translate)
    started = time.monotonic()
    r = ask(DEMO_QUESTIONS[0], data)
    assert time.monotonic() - started < 1.2
    assert r["understood"] is True and r["source"] == "fallback"
    assert engine_change(r) == {"type": "late_payout", "source": NG, "days": 30}


def test_explain_failure_uses_the_template(data, monkeypatch):
    def explain(question, change, forecast_dict):
        raise RuntimeError("no key")

    use_agent(monkeypatch, lambda q: ScenarioChange(type="late_payment", description="x", client="northgate", days_late=30), explain)
    r = ask(DEMO_QUESTIONS[0], data)
    assert r["source"] == "llm"
    assert r["answer"] == bridge.ask(DEMO_QUESTIONS[0], data=data, context=CONTEXT)["answer"]
    assert r["answer"].startswith(f"If {NG} pays 30 days late, operating cash runs out on")


def test_bad_timeout_setting_is_ignored(monkeypatch):
    monkeypatch.setenv("ASK_TIMEOUT_SECONDS", "soon")
    assert bridge._timeout_seconds() == bridge.DEFAULT_TIMEOUT_SECONDS
    monkeypatch.setenv("ASK_TIMEOUT_SECONDS", "-1")
    assert bridge._timeout_seconds() == bridge.DEFAULT_TIMEOUT_SECONDS


def test_same_target_follow_up_replaces_instead_of_stacking(data):
    context = {"primary_processor": "Northgate Payments"}
    first = bridge.ask("What if our processor pays 30 days late?", data=data, context=context)
    second = bridge.ask("What about 60 days?", data=data, applied=[first["change"]], context=context)
    assert first["replaces"] is None
    assert second["understood"] and second["change"]["days"] == 60
    assert second["replaces"] == 0
    assert "still applied" not in second["answer"]


# ---------------------------------------------------------------- the model reader (faked)

from src.api import llm_ask  # noqa: E402


def _reader(monkeypatch, fields=None, note=None, calls=None):
    """Stand in for the two model calls. `fields` is what read() returns; `note` is the raw
    text the model would write, which still goes through the real figure check."""
    blank = {"intent": "scenario", "type": None, "target": None, "days": None, "percent": None,
             "amount": None, "date": None, "name": None, "left_out": None, "reply": None}

    def fake_read(question, sheet, turns, *, timeout):
        if calls is not None:
            calls.append({"question": question, "sheet": sheet, "turns": turns})
        return None if fields is None else {**blank, **fields}

    def fake_note(question, facts, *, timeout):
        if calls is not None:
            calls.append({"facts": facts})
        text = llm_ask.tidy(note or "")
        return text if text and llm_ask.figures_ok(text, facts) else None

    monkeypatch.setattr(llm_ask, "available", lambda: True)
    monkeypatch.setattr(llm_ask, "read", fake_read)
    monkeypatch.setattr(llm_ask, "note", fake_note)


def test_reader_change_runs_through_the_engine_and_answer_is_engine_built(monkeypatch):
    data = build()
    _reader(monkeypatch, {"type": "late_payout", "days": 21})
    out = bridge.ask("Suppose the processor is three weeks behind", data=data, context=CONTEXT)
    assert out["understood"] and out["source"] == "llm"
    assert out["change"] == {"type": "late_payout", "days": 21, "source": NG, "label": f"{NG} pays 21 days late"}
    after = calculate_runway(apply_scenario(data, {"type": "late_payout", "days": 21, "source": NG}))
    if after["cash_out_date"]:
        d = date.fromisoformat(after["cash_out_date"])
        assert f"{d:%b} {d.day}, {d.year}" in out["answer"]


def test_reader_note_with_a_figure_the_engine_did_not_produce_is_dropped(monkeypatch):
    data = build()
    _reader(monkeypatch, {"type": "late_payout", "days": 30})
    plain = bridge.ask("What if our processor pays 30 days late?", data=data, context=CONTEXT)["answer"]
    _reader(monkeypatch, {"type": "late_payout", "days": 30},
            note="You will be short by about $12,000.00 on Feb 3, 2027.")
    assert bridge.ask("What if our processor pays 30 days late?", data=data, context=CONTEXT)["answer"] == plain


def test_reader_note_made_of_engine_figures_is_added_after_the_answer(monkeypatch):
    data = build()
    calls = []
    _reader(monkeypatch, {"type": "late_payout", "days": 30}, calls=calls)
    plain = bridge.ask("What if our processor pays 30 days late?", data=data, context=CONTEXT)["answer"]
    facts = next(c["facts"] for c in calls if "facts" in c)
    amount = re.search(r"\$[\d,]+\.\d\d", facts).group(0)
    _reader(monkeypatch, {"type": "late_payout", "days": 30}, note=f"The figure to watch is {amount}.")
    out = bridge.ask("What if our processor pays 30 days late?", data=data, context=CONTEXT)
    assert out["answer"] == f"{plain} The figure to watch is {amount}."


def test_reader_target_must_exist_in_the_dataset(monkeypatch):
    data = build()
    _reader(monkeypatch, {"type": "cancel_bill", "target": "bill-that-is-not-there"})
    out = bridge.ask("what if we stop paying for the thing", data=data, context=CONTEXT)
    assert not out["understood"] and out["change"] is None
    assert "couldn't find a cost" in out["answer"]


def test_reader_covers_changes_the_rules_cannot_phrase(monkeypatch):
    data = build()
    _reader(monkeypatch, {"type": "cancel_bill", "target": "rent"})
    out = bridge.ask("what if we went fully remote", data=data, context=CONTEXT)
    assert out["understood"] and out["change"]["type"] == "cancel_bill" and out["change"]["bill_id"] == "rent"
    _reader(monkeypatch, {"type": "volume_change", "percent": -25})
    out = bridge.ask("a quarter of our merchants churn", data=data, context=CONTEXT)
    assert out["change"]["type"] == "volume_change" and out["change"]["factor"] == 0.75


def test_reader_past_date_is_refused_and_bad_numbers_fall_back_to_rules(monkeypatch):
    data = build()
    _reader(monkeypatch, {"type": "add_expense", "amount": 5000, "date": "2026-11-01", "name": "audit"})
    out = bridge.ask("what if a thing cost us money back then", data=data, context=CONTEXT)
    assert not out["understood"] and "already passed" in out["answer"]
    _reader(monkeypatch, {"type": "late_payout", "days": -4})
    out = bridge.ask("What if our processor pays 30 days late?", data=data, context=CONTEXT)
    assert out["understood"] and out["source"] == "fallback" and out["change"]["days"] == 30


def test_reader_names_what_it_left_out(monkeypatch):
    data = build()
    _reader(monkeypatch, {"type": "late_payout", "days": 30, "left_out": "the 20% drop in volume"})
    out = bridge.ask("What if volume drops 20% and our processor pays 30 days late?", data=data, context=CONTEXT)
    assert "Not included here: the 20% drop in volume." in out["answer"]


def test_reader_reply_is_kept_only_when_its_figures_are_in_the_sheet(monkeypatch):
    data = build()
    _reader(monkeypatch, {"intent": "question", "reply": "Payroll is $71,500.00 every two weeks."})
    out = bridge.ask("how much is payroll?", data=data, context=CONTEXT)
    assert not out["understood"] and out["source"] == "llm" and out["answer"] == "Payroll is $71,500.00 every two weeks."
    _reader(monkeypatch, {"intent": "question", "reply": "Payroll is about $72,000.00 every two weeks."})
    out = bridge.ask("how much is payroll?", data=data, context=CONTEXT)
    assert not out["understood"] and out["answer"] == bridge.HELP


def test_reader_failure_or_switch_off_leaves_the_rules_in_charge(monkeypatch):
    data = build()
    _reader(monkeypatch, None)
    out = bridge.ask("What if our processor pays 30 days late?", data=data, context=CONTEXT)
    assert out["understood"] and out["source"] == "fallback"


def test_reader_can_be_switched_off(monkeypatch):
    monkeypatch.undo()  # the real available(), not the fixture's
    monkeypatch.setenv("ANTHROPIC_API_KEY", "set")
    monkeypatch.setenv("ASK_MODEL", "off")
    assert llm_ask.enabled() is False and llm_ask.available() is False
    monkeypatch.delenv("ASK_MODEL")
    assert llm_ask.enabled() is True
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert llm_ask.enabled() is False


def test_figure_check():
    facts = "Lowest balance -$14,945.00 on Mar 5, 2027; Payroll $64,817.42 out; runway 2.2 months; next 90 days"
    ok = llm_ask.figures_ok
    assert ok("Payroll of $64,817.42 lands on Mar 5, 2027, in the next 90 days.", facts)
    assert ok("The low point is on Mar 5.", facts)
    assert not ok("Payroll of $64,817 lands then.", facts)        # rounded
    assert not ok("Payroll of $65k lands then.", facts)           # restated
    assert not ok("It lands on Mar 6, 2027.", facts)              # wrong day
    assert not ok("It lands on Mar 5, 2028.", facts)              # wrong year
    assert not ok("Runway falls by 2.1 months.", facts)           # computed
    assert not ok("That is 30% lower.", facts)                    # computed
    assert ok("No figures at all.", facts)
