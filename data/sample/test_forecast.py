"""Tests for src/forecast.py. Expected numbers were worked out by hand from
data/sample_input.json (start $1,800.00 on 2026-11-02).

Run from the project root:  python -m unittest discover -s tests -v
"""
import copy
import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import forecast as fc  # noqa: E402

SAMPLE = fc.load_input(os.path.join(os.path.dirname(__file__), "..", "data", "sample_input.json"))


def balance_on(result, day):
    return next(d["balance"] for d in result["daily"] if d["date"] == day)


class BaselineTests(unittest.TestCase):
    def setUp(self):
        self.r = fc.forecast(SAMPLE)

    def test_shape(self):
        self.assertEqual(len(self.r["daily"]), 30)
        self.assertEqual(self.r["daily"][0]["date"], "2026-11-03")
        self.assertEqual(self.r["daily"][-1]["date"], "2026-12-02")

    def test_hand_computed_balances(self):
        expected = {"2026-11-04": 1800.00, "2026-11-05": 400.00, "2026-11-10": 340.00,
                    "2026-11-12": 2140.00, "2026-11-15": 2055.00, "2026-11-18": 1735.00,
                    "2026-11-20": 4235.00, "2026-11-28": 5135.00, "2026-12-01": 6335.00,
                    "2026-12-02": 6335.00}
        for day, bal in expected.items():
            self.assertEqual(balance_on(self.r, day), bal, day)

    def test_summary_fields(self):
        self.assertEqual(self.r["lowest_balance"], 340.00)
        self.assertEqual(self.r["lowest_date"], "2026-11-10")
        self.assertFalse(self.r["goes_below_zero"])
        self.assertIsNone(self.r["first_negative_date"])
        self.assertEqual(self.r["ending_balance"], 6335.00)

    def test_two_things_on_one_day(self):
        # Make a bill and an invoice land on the same day: both must be counted.
        data = copy.deepcopy(SAMPLE)
        data["invoices"][0]["due_date"] = "2026-11-10"  # same day as bill-2 (-60)
        self.assertEqual(balance_on(fc.forecast(data), "2026-11-10"), 400 - 60 + 1800)

    def test_does_not_modify_input(self):
        before = copy.deepcopy(SAMPLE)
        fc.forecast(SAMPLE)
        self.assertEqual(SAMPLE, before)


class RecurrenceTests(unittest.TestCase):
    def bill(self, freq, first):
        return {"id": "b", "name": "b", "amount": 10, "frequency": freq, "next_due": first}

    def dates(self, freq, first, after="2026-01-01", through="2026-03-31"):
        return [d.isoformat() for d in fc._bill_dates(
            self.bill(freq, first), date.fromisoformat(after), date.fromisoformat(through))]

    def test_weekly_and_biweekly(self):
        self.assertEqual(self.dates("weekly", "2026-01-05", through="2026-01-26"),
                         ["2026-01-05", "2026-01-12", "2026-01-19", "2026-01-26"])
        self.assertEqual(self.dates("biweekly", "2026-01-05", through="2026-02-02"),
                         ["2026-01-05", "2026-01-19", "2026-02-02"])

    def test_monthly_clamps_to_month_end_without_drifting(self):
        self.assertEqual(self.dates("monthly", "2026-01-31"),
                         ["2026-01-31", "2026-02-28", "2026-03-31"])

    def test_bill_due_on_as_of_is_not_counted(self):
        self.assertEqual(self.dates("weekly", "2026-01-05", after="2026-01-05", through="2026-01-20"),
                         ["2026-01-12", "2026-01-19"])


class InvoiceRuleTests(unittest.TestCase):
    def test_paid_invoice_is_ignored(self):
        data = copy.deepcopy(SAMPLE)
        data["invoices"][1]["status"] = "paid"  # inv-12, $2,500
        self.assertEqual(fc.forecast(data)["ending_balance"], 6335.00 - 2500.00)

    def test_overdue_invoice_is_warned_and_excluded(self):
        data = copy.deepcopy(SAMPLE)
        data["invoices"][0]["due_date"] = "2026-10-20"
        r = fc.forecast(data)
        self.assertEqual(r["ending_balance"], 6335.00 - 1800.00)
        self.assertEqual(len(r["warnings"]), 1)
        self.assertIn("inv-11", r["warnings"][0])

    def test_invoice_after_the_window_is_ignored(self):
        data = copy.deepcopy(SAMPLE)
        data["invoices"][3]["due_date"] = "2026-12-03"  # one day past the 30-day window
        self.assertEqual(fc.forecast(data)["ending_balance"], 6335.00 - 1200.00)

    def test_cents_are_exact(self):
        data = copy.deepcopy(SAMPLE)
        data["recurring_bills"] = []
        data["invoices"] = [{"id": "i", "client": "c", "amount": 0.10, "due_date": "2026-11-03",
                             "status": "unpaid"},
                            {"id": "j", "client": "c", "amount": 0.20, "due_date": "2026-11-04",
                             "status": "unpaid"}]
        data["starting_balance"] = 0
        self.assertEqual(balance_on(fc.forecast(data), "2026-11-04"), 0.30)  # floats give 0.30000000000000004


class ScenarioTests(unittest.TestCase):
    def test_delay_invoice_pushes_balance_below_zero(self):
        r = fc.forecast_with_scenario(SAMPLE, {"type": "delay_invoice", "invoice_id": "inv-11", "days": 30})
        self.assertEqual(balance_on(r, "2026-11-15"), 255.00)
        self.assertEqual(balance_on(r, "2026-11-18"), -65.00)
        self.assertEqual(r["lowest_balance"], -65.00)
        self.assertEqual(r["lowest_date"], "2026-11-18")
        self.assertTrue(r["goes_below_zero"])
        self.assertEqual(r["first_negative_date"], "2026-11-18")
        self.assertEqual(r["ending_balance"], 4535.00)
        self.assertEqual(r["vs_baseline"], {
            "lowest_balance_change": -405.00, "ending_balance_change": -1800.00,
            "goes_below_zero_before": False, "goes_below_zero_after": True})

    def test_cancel_invoice_only_hurts_after_it_was_due(self):
        r = fc.forecast_with_scenario(SAMPLE, {"type": "cancel_invoice", "invoice_id": "inv-12"})
        self.assertEqual(balance_on(r, "2026-11-18"), 1735.00)  # before the invoice: unchanged
        self.assertEqual(balance_on(r, "2026-11-20"), 1735.00)  # 4235 - 2500
        self.assertEqual(r["lowest_balance"], 340.00)           # unchanged
        self.assertEqual(r["ending_balance"], 3835.00)
        self.assertFalse(r["goes_below_zero"])

    def test_add_expense(self):
        r = fc.forecast_with_scenario(SAMPLE, {"type": "add_expense", "amount": 500, "date": "2026-11-08",
                                               "name": "Laptop"})
        self.assertEqual(balance_on(r, "2026-11-08"), -100.00)  # 400 - 500
        self.assertEqual(r["lowest_balance"], -160.00)          # 11-10: -100 - 60
        self.assertEqual(r["lowest_date"], "2026-11-10")
        self.assertEqual(r["first_negative_date"], "2026-11-08")
        self.assertEqual(r["ending_balance"], 5835.00)

    def test_delay_bill_changes_the_lowest_point(self):
        r = fc.forecast_with_scenario(SAMPLE, {"type": "delay_bill", "bill_id": "bill-1", "days": 10})
        self.assertEqual(balance_on(r, "2026-11-10"), 1740.00)
        self.assertEqual(balance_on(r, "2026-11-15"), 2055.00)  # +1800 inv, -85 phone, -1400 rent
        self.assertEqual(r["lowest_balance"], 1735.00)
        self.assertEqual(r["lowest_date"], "2026-11-18")

    def test_cancel_bill_and_add_income(self):
        r = fc.forecast_with_scenario(SAMPLE, {"type": "cancel_bill", "bill_id": "bill-1"})
        self.assertEqual(r["ending_balance"], 6335.00 + 1400.00)
        r = fc.forecast_with_scenario(SAMPLE, {"type": "add_income", "amount": 250, "date": "2026-11-06"})
        self.assertEqual(r["ending_balance"], 6585.00)

    def test_scenario_never_changes_the_original_data(self):
        before = copy.deepcopy(SAMPLE)
        fc.forecast_with_scenario(SAMPLE, {"type": "cancel_invoice", "invoice_id": "inv-11"})
        self.assertEqual(SAMPLE, before)

    def test_bad_scenarios_raise_clear_errors(self):
        with self.assertRaisesRegex(ValueError, "no invoice with id 'inv-99'"):
            fc.apply_scenario(SAMPLE, {"type": "delay_invoice", "invoice_id": "inv-99", "days": 5})
        with self.assertRaisesRegex(ValueError, "unknown scenario type"):
            fc.apply_scenario(SAMPLE, {"type": "make_it_rain"})


class ValidationTests(unittest.TestCase):
    def test_missing_key(self):
        data = copy.deepcopy(SAMPLE)
        del data["starting_balance"]
        with self.assertRaisesRegex(ValueError, "starting_balance"):
            fc.forecast(data)

    def test_unknown_frequency(self):
        data = copy.deepcopy(SAMPLE)
        data["recurring_bills"][0]["frequency"] = "daily"
        with self.assertRaisesRegex(ValueError, "unknown frequency"):
            fc.forecast(data)


if __name__ == "__main__":
    unittest.main()
