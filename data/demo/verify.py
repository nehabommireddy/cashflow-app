"""Check that both demo datasets still tell the demo story, using the real forecast engine.

    PYTHONDONTWRITEBYTECODE=1 python3 data/demo/verify.py

Reads the JSON files on disk (it never writes anything), prints every number the demo
leans on, and exits 0 only if every check passes.
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import json
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

import generate  # noqa: E402  (data/demo/generate.py)
from src.forecast.engine import forecast, validate_input  # noqa: E402
from src.forecast.late_payouts import apply_predictions, predict_late  # noqa: E402
from src.forecast.runway import calculate_runway  # noqa: E402
from src.forecast.scenarios import apply_scenario  # noqa: E402

FAILED: list[str] = []


def check(ok: bool, label: str) -> None:
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")
    if not ok:
        FAILED.append(label)


def load(dataset_id: str, name: str) -> dict:
    with open(HERE / dataset_id / name, encoding="utf-8") as f:
        return json.load(f)


def status(runway: dict) -> str:
    if runway["runway_beyond_horizon"] or runway["months_of_runway"] >= 12:
        return "safe"
    return "watch" if runway["months_of_runway"] >= 6 else "urgent"


def show(runway: dict) -> str:
    if runway["runway_beyond_horizon"]:
        return f"beyond {runway['max_months']} months (safe)"
    return f"{runway['months_of_runway']} months, cash-out {runway['cash_out_date']} ({status(runway)})"


def usd(x: float) -> str:
    return f"-${abs(x):,.2f}" if x < 0 else f"${x:,.2f}"


def low(f: dict) -> str:
    text = f"lowest {usd(f['lowest_balance'])} on {f['lowest_date']}"
    if f["goes_below_zero"]:
        text += f", first below zero {f['first_negative_date']}"
    return text


def stack(data: dict, *changes: dict) -> dict:
    for change in changes:
        data = apply_scenario(data, change)
    return data


def check_files(dataset_id: str, raw: dict, company: dict) -> None:
    try:
        validate_input(raw)
        check(True, "engine validate_input passes")
    except ValueError as err:
        check(False, f"engine validate_input passes ({err})")
    for key in ("account_id", "currency", "as_of", "starting_balance", "recurring_bills",
                "invoices", "payouts"):
        if key not in raw:
            check(False, f"engine_input has '{key}'")
    check("tax_set_aside_rate" not in raw, "tax_set_aside_rate is not set")
    categories = {b.get("category") for b in raw["recurring_bills"]}
    check(categories == {"fixed", "usage"}, f"every bill is fixed or usage (found {sorted(map(str, categories))})")

    operating = [a for a in company["accounts"] if a["type"] == "operating"]
    funds = [a for a in company["accounts"] if a["type"] == "customer_funds"]
    check(len(operating) == 1 and len(funds) == 1, "one operating and one customer_funds account")
    check(operating[0]["balance"] == raw["starting_balance"]
          and operating[0]["account_id"] == raw["account_id"],
          f"operating balance {usd(operating[0]['balance'])} equals starting_balance")
    check(funds[0]["balance"] > 3 * operating[0]["balance"],
          f"customer funds {usd(funds[0]['balance'])} are much larger than operating cash")
    check(company["id"] == dataset_id and company["as_of"] == raw["as_of"] == "2026-12-05",
          "company id and as_of match")

    as_of = date.fromisoformat(raw["as_of"])
    end = generate.add_months(as_of, 24)
    primary = company["primary_processor"]
    sources = sorted({p["source"] for p in raw["payouts"]})
    check(len(sources) == 2 and primary in sources, f"two payout sources: {', '.join(sources)}")
    for source in sources:
        past = [p for p in raw["payouts"] if p["source"] == source and p["status"] == "received"]
        ahead = [p for p in raw["payouts"] if p["source"] == source and p["status"] == "scheduled"]
        first, last = min(p["scheduled_date"] for p in past), max(p["scheduled_date"] for p in ahead)
        check(date.fromisoformat(first) <= as_of - timedelta(days=355)
              and date.fromisoformat(last) >= end - timedelta(days=14),
              f"{source}: {len(past)} received since {first}, {len(ahead)} scheduled through {last}")
        check(all(p.get("paid_date") and p["paid_date"] <= raw["as_of"] for p in past),
              f"{source}: every received payout has a paid_date on or before as_of")
    weekly = [p["amount"] for p in raw["payouts"]
              if p["source"] == primary and p["status"] == "received" and "reserve" not in p["id"]]
    first_q, last_q = sum(weekly[:13]), sum(weekly[-13:])
    check(last_q > 1.3 * first_q,
          f"{primary} volume grew over the year: first 13 weeks {usd(first_q)}, last 13 weeks {usd(last_q)}")
    usage = [b for b in raw["recurring_bills"] if b["category"] == "usage"]
    vendors = sorted({b["name"] for b in usage})
    check(all(len([b for b in usage if b["name"] == v]) == 24 for v in vendors) and len(vendors) >= 2,
          f"24 monthly bills for each usage vendor: {', '.join(vendors)}")
    payroll = [b for b in raw["recurring_bills"] if "payroll" in b["name"].lower()]
    check(bool(payroll) and all(b["frequency"] == "biweekly" for b in payroll), "payroll is biweekly")


def usage_growth(raw: dict) -> dict[str, float]:
    """Average month-over-month growth of each usage vendor over the first 12 bills."""
    out = {}
    for name in sorted({b["name"] for b in raw["recurring_bills"] if b["category"] == "usage"}):
        amounts = [b["amount"] for b in raw["recurring_bills"] if b["name"] == name]
        out[name] = (amounts[11] / amounts[0]) ** (1 / 11) - 1
    return out


def check_predictions(raw: dict, primary: str) -> None:
    predictions = [p for p in predict_late(raw) if p["kind"] == "payout"]
    window_end = (date.fromisoformat(raw["as_of"]) + timedelta(days=30)).isoformat()
    upcoming = [p for p in predictions if raw["as_of"] < p["scheduled_date"] <= window_end]
    from_primary = [p for p in upcoming if p["counterparty"] == primary]
    from_second = [p for p in upcoming if p["counterparty"] != primary]
    days = sorted({p["predicted_days_late"] for p in from_primary})
    print(f"  upcoming {primary} payouts: {len(from_primary)}, predicted days late {days}, "
          f"p_late {from_primary[0]['p_late']}")
    check(bool(from_primary) and all(p["likely_late"] and 3 <= p["predicted_days_late"] <= 5
                                     for p in from_primary),
          f"{primary} payouts are flagged likely late by 3 to 5 days")
    check(bool(from_second) and all(not p["likely_late"] and p["predicted_days_late"] == 0
                                    for p in from_second),
          f"{from_second[0]['counterparty']} payouts are not predicted late")


def check_next_30_days(base: dict) -> None:
    f30 = forecast(base, 30)
    events = [e for day in f30["daily"] for e in day["events"]]
    payouts = [e for e in events if e["kind"] == "payout"]
    costs = [e for e in events if e["kind"] == "bill"]
    kinds = {e.get("category") for e in costs}
    print(f"  next 30 days: {len(payouts)} payouts ({usd(sum(e['amount'] for e in payouts))}), "
          f"{len(costs)} costs ({usd(-sum(e['amount'] for e in costs))}), {low(f30)}")
    check(len(payouts) >= 4, "at least 4 payouts land in the next 30 days")
    check(len(costs) >= 4 and {"fixed", "usage"} <= kinds,
          "at least 4 costs in the next 30 days, both fixed and usage")


def verify_danger() -> None:
    print("\n== danger ==")
    raw, company = load("danger", "engine_input.json"), load("danger", "company.json")
    check_files("danger", raw, company)
    primary = company["primary_processor"]
    base = apply_predictions(raw, predict_late(raw))

    held = [p for p in raw["payouts"] if p["status"] == "pending"]
    check(len(held) == 1, "exactly one held (pending) payout")
    if held:
        h = held[0]
        normal_size = sorted(p["amount"] for p in raw["payouts"]
                             if p["source"] == primary and p["status"] == "scheduled")[0:8][-1]
        print(f"  held payout {h['id']}: {usd(h['amount'])} from {h['source']}, scheduled "
              f"{h['scheduled_date']}, expected {h.get('expected_date')} "
              f"(weekly payouts are about {usd(normal_size)})")
        check(h["source"] == primary and h["scheduled_date"] < raw["as_of"]
              and h.get("expected_date", "") > raw["as_of"] and h["amount"] > 2.5 * normal_size,
              "held payout is from the primary processor, past its date, large, with a future expected_date")

    print("  usage fee growth per month: "
          + ", ".join(f"{name} {g:.1%}" for name, g in usage_growth(raw).items()))
    check(0.06 <= max(usage_growth(raw).values()) <= 0.09, "biggest usage fee rises 6 to 9 percent a month")

    q1 = {"type": "late_payout", "source": primary, "days": 30}
    q1_half = {"type": "late_payout", "source": primary, "days": 15}
    q2 = {"type": "volume_change", "factor": 0.8, "applies_to": "payouts"}
    q3 = {"type": "add_income", "amount": 400000, "date": "2027-02-01", "name": "Bridge round"}

    print("\n  1. baseline")
    r0, f90 = calculate_runway(base), forecast(base, 90)
    print(f"     runway {show(r0)}; 90 days: {low(f90)}")
    check(not r0["runway_beyond_horizon"] and 3.6 <= r0["months_of_runway"] <= 4.4, "baseline runway is 3.6 to 4.4 months")
    check(status(r0) == "urgent", "baseline status is urgent")
    check(not f90["goes_below_zero"], "baseline stays above zero for 90 days")
    check(not forecast(base, 30)["warnings"] and not r0["warnings"], "baseline has no warnings")
    m0 = r0["months_of_runway"] or 0.0

    print("\n  2. Q1: processor pays 30 days late")
    s1 = stack(base, q1)
    r1, f1_90, f1_30 = calculate_runway(s1), forecast(s1, 90), forecast(s1, 30)
    print(f"     runway {show(r1)}; 90 days: {low(f1_90)}; 30 days: {low(f1_30)}")
    m1 = r1["months_of_runway"] or 99.0
    check(m0 - m1 >= 1.0, f"runway drops by at least 1.0 month (drops {m0 - m1:.1f})")
    check(status(r1) == "urgent", "status stays urgent")
    check(f1_90["goes_below_zero"], "scenario dips below zero inside the 90-day view")
    check(not f1_30["goes_below_zero"], "scenario stays above zero for the first 30 days")

    print("\n  3. Q2: payment volume drops 20%")
    r2 = calculate_runway(stack(base, q2))
    print(f"     runway {show(r2)}")
    m2 = r2["months_of_runway"] or 99.0
    check(m0 - m2 >= 0.3, f"runway drops by at least 0.3 months (drops {m0 - m2:.1f})")

    print("\n  4. Q3: $400k bridge round on Feb 1")
    r3 = calculate_runway(stack(base, q3))
    print(f"     runway {show(r3)}")
    check(status(r3) == "watch", "status flips from urgent to watch (6 to 12 months)")

    print("\n  5. Q1 then Q3 stacked")
    r13 = calculate_runway(stack(base, q1, q3))
    print(f"     runway {show(r13)}")
    m13 = 99.0 if r13["runway_beyond_horizon"] else r13["months_of_runway"]
    check(m13 - m1 >= 2.0, f"clearly higher than Q1 alone (+{m13 - m1:.1f} months)")
    check(status(r13) == "watch", "the stack lands in watch")
    r123 = calculate_runway(stack(base, q1, q2, q3))
    print(f"     all three stacked (Q1, Q2, Q3): runway {show(r123)}")

    print("\n  6. late-payout predictions and the next 30 days")
    check_predictions(raw, primary)
    check_next_30_days(base)

    print("\n  7. cash-out date moves smoothly")
    r15 = calculate_runway(stack(base, q1_half))
    print(f"     15 days late: {show(r15)}")
    dates = [r0["cash_out_date"], r15["cash_out_date"], r1["cash_out_date"]]
    check(None not in dates and dates[0] > dates[1] > dates[2],
          f"0, 15 and 30 days late give three different cash-out dates ({', '.join(map(str, dates))})")
    steps = []
    for days in (5, 10, 20, 25):
        r = calculate_runway(stack(base, {"type": "late_payout", "source": primary, "days": days}))
        steps.append(f"{days}d {r['cash_out_date']}")
    print(f"     other delays: {', '.join(steps)}")


def verify_normal() -> None:
    print("\n== normal ==")
    raw, company = load("normal", "engine_input.json"), load("normal", "company.json")
    check_files("normal", raw, company)
    primary = company["primary_processor"]
    base = apply_predictions(raw, predict_late(raw))

    check(not [p for p in raw["payouts"] if p["status"] == "pending"], "no held payout")
    print("  usage fee growth per month: "
          + ", ".join(f"{name} {g:.1%}" for name, g in usage_growth(raw).items()))
    check(max(usage_growth(raw).values()) <= 0.025, "usage fees grow gently (under 2.5 percent a month)")

    print("\n  8. baseline")
    r0, f90, f30 = calculate_runway(base), forecast(base, 90), forecast(base, 30)
    print(f"     runway {show(r0)}; 90 days: {low(f90)}")
    print(f"     balance after 12 months {usd(r0['monthly_balances'][11]['balance'])}, "
          f"after 24 months {usd(r0['monthly_balances'][23]['balance'])}")
    check(r0["runway_beyond_horizon"] or r0["months_of_runway"] >= 14, "runway is 14+ months or beyond the horizon")
    check(status(r0) == "safe", "status is safe")
    check(not f90["goes_below_zero"], "stays above zero for 90 days")
    check(not f30["warnings"] and not f90["warnings"] and not r0["warnings"], "no warnings")

    q1 = {"type": "late_payout", "source": primary, "days": 30}
    s1 = stack(base, q1)
    r1 = calculate_runway(s1)
    print(f"     Q1 (processor pays 30 days late): runway {show(r1)}; 90 days: {low(forecast(s1, 90))}")
    check(status(r1) == "safe" and not forecast(s1, 90)["goes_below_zero"], "Q1 keeps it safe")
    for label, change in (("Q2 (volume drops 20%)", {"type": "volume_change", "factor": 0.8, "applies_to": "payouts"}),
                          ("Q3 ($400k bridge on Feb 1)", {"type": "add_income", "amount": 400000,
                                                          "date": "2027-02-01", "name": "Bridge round"})):
        print(f"     {label}: runway {show(calculate_runway(stack(base, change)))}")

    print("\n  late-payout predictions and the next 30 days")
    check_predictions(raw, primary)
    check_next_30_days(base)


def verify_generator() -> None:
    print("\n== generator ==")
    first, second = generate.render_all(), generate.render_all()
    check(first == second, "generate.py renders the same bytes twice in a row")
    stale = [name for name, text in first.items()
             if not (HERE / name).exists() or (HERE / name).read_text(encoding="utf-8") != text]
    check(not stale, "files on disk match generate.py" + (f" (stale: {', '.join(stale)})" if stale else ""))
    danger, normal = load("danger", "company.json"), load("normal", "company.json")
    check(danger["name"] == normal["name"] and danger["primary_processor"] == normal["primary_processor"],
          f"both datasets are {danger['name']} with processor {danger['primary_processor']}")
    print("  suggested questions:")
    for question in danger["suggested_questions"]:
        print(f"    - {question}")


def main() -> int:
    verify_danger()
    verify_normal()
    verify_generator()
    print()
    if FAILED:
        print(f"{len(FAILED)} check(s) FAILED:")
        for label in FAILED:
            print(f"  - {label}")
        return 1
    print("All checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
