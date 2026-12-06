"""POST /upload: validation, tagging, and the CSV -> engine input mapping."""
import json

from src.api import csv_upload
from src.api.state import session
from src.forecast.engine import forecast
from src.forecast.late_payouts import apply_predictions, predict_late
from src.forecast.runway import calculate_runway

from .conftest import SAMPLE, sample_files

SAMPLE_TAGS = {"acct_operating": "operating", "acct_tax": "customer_funds", "acct_savings": "customer_funds"}


def upload(client, tags=None, **kwargs):
    data = {"account_tags": json.dumps(tags)} if tags is not None else None
    return client.post("/upload", files=sample_files(**kwargs), data=data)


def replace_in_sample(name, old, new):
    text = (SAMPLE / f"{name}.csv").read_text()
    assert old in text
    return text.replace(old, new, 1).encode()


def test_needs_tagging_then_loaded(client):
    r = upload(client)
    body = r.json()
    assert r.status_code == 200
    assert set(body) == {"status", "files", "accounts", "errors", "active"}
    assert body["status"] == "needs_tagging" and body["errors"] == [] and body["active"] is None
    assert [f["file"] for f in body["files"]] == ["accounts", "transactions", "invoices"]
    accounts_file = body["files"][0]
    assert set(accounts_file) == {"file", "filename", "row_count", "columns", "missing_columns", "preview"}
    assert accounts_file["row_count"] == 3 and accounts_file["missing_columns"] == []
    assert accounts_file["filename"] == "accounts.csv"
    assert accounts_file["preview"][0] == {
        "account_id": "acct_operating", "account_name": "Operating Checking", "balance": "19434.51",
        "currency": "USD", "balance_datetime": "2026-10-31 23:59:59"}
    assert body["files"][1]["row_count"] == 83 and len(body["files"][1]["preview"]) == 5
    assert body["files"][2]["row_count"] == 30
    assert body["accounts"] == [
        {"account_id": "acct_operating", "account_name": "Operating Checking", "balance": 19434.51,
         "currency": "USD", "suggested_type": "operating", "type": "operating"},
        {"account_id": "acct_tax", "account_name": "Tax Reserve", "balance": 4200.0,
         "currency": "USD", "suggested_type": "customer_funds", "type": "customer_funds"},
        {"account_id": "acct_savings", "account_name": "Business Savings", "balance": 7512.47,
         "currency": "USD", "suggested_type": "customer_funds", "type": "customer_funds"}]
    assert session.dataset is None, "step 1 loads nothing"
    assert client.get("/summary").status_code == 409
    assert [d["id"] for d in client.get("/datasets").json()["datasets"]] == ["normal", "danger"]

    body = upload(client, SAMPLE_TAGS).json()
    assert body["status"] == "loaded" and body["errors"] == [] and body["active"] == "upload"
    datasets = client.get("/datasets").json()
    assert datasets["active"] == "upload"
    assert datasets["datasets"][-1] == {"id": "upload", "name": "Your upload",
                                        "description": "3 files, 3 accounts", "kind": "upload"}

    summary = client.get("/summary").json()
    assert summary["dataset"] == {"id": "upload", "name": "Your upload", "kind": "upload"}
    assert summary["as_of"] == "2026-10-31"
    assert summary["operating_cash"] == 19434.51
    assert summary["runway"]["months"] is not None and summary["headline"].startswith("About ")
    assert summary["upcoming_costs"]
    assert len(summary["suggested_questions"]) == 3
    assert [a["counts_toward_runway"] for a in summary["accounts"]] == [True, False, False]
    assert client.get("/forecast?days=90").status_code == 200


def test_upload_numbers_come_from_engine(client):
    upload(client, SAMPLE_TAGS)
    raw = session.dataset["raw"]
    base = apply_predictions(raw, predict_late(raw))
    assert session.dataset["baseline"] == base
    summary = client.get("/summary").json()
    runway = calculate_runway(base)
    assert summary["runway"]["months"] == runway["months_of_runway"]
    assert summary["runway"]["cash_out_date"] == runway["cash_out_date"]
    assert summary["operating_cash"] == forecast(base, 30)["starting_balance"]
    body = client.get("/forecast?days=60").json()
    engine = forecast(base, 60)
    assert body["baseline"]["ending_balance"] == engine["ending_balance"]
    assert [d["balance"] for d in body["baseline"]["daily"]] == [d["balance"] for d in engine["daily"]]


def test_sample_mapping_counts_each_obligation_once(client):
    upload(client, SAMPLE_TAGS)
    raw = session.dataset["raw"]
    assert raw["as_of"] == "2026-10-31" and raw["starting_balance"] == 19434.51
    invoices = {i["id"]: i for i in raw["invoices"]}
    # Cedar's October invoice is unpaid; Orbit has paid half and scheduled the rest (counted once).
    assert set(invoices) == {"JDS-2610-02", "JDS-2610-03"}
    assert invoices["JDS-2610-03"]["amount"] == 2500.0
    assert invoices["JDS-2610-02"]["client"] == "Cedar & Finch Consulting"
    bills = {b["id"]: b for b in raw["recurring_bills"]}
    assert "txn_0082" not in bills and "txn_0082" not in invoices
    # the supplier bill with a blank account is still owed
    assert bills["CLP-9067"]["frequency"] == "one_time" and bills["CLP-9067"]["amount"] == 725.5
    # the scheduled internet payment is counted once; the monthly estimate starts the month after
    assert bills["txn_0083"]["next_due"] == "2026-11-16"
    assert bills["recurring-vendor_internet"]["next_due"] == "2026-12-14"
    # rent: paid for October, repeats monthly from November
    rent = bills["recurring-vendor_harbor"]
    assert (rent["frequency"], rent["amount"], rent["next_due"], rent["category"]) == (
        "monthly", 950.0, "2026-11-05", "fixed")
    assert bills["recurring-vendor_alex"]["category"] == "usage"
    assert bills["recurring-owner_jamie"]["amount"] == 1800.0
    # internal transfers, one-off purchases and tax-account payments are not recurring costs
    assert not any(k in bills for k in ("recurring-self_studio", "recurring-vendor_equipment",
                                        "recurring-vendor_print", "recurring-vendor_tax"))
    assert all(b["amount"] > 0 for b in bills.values())
    # payment history feeds late-payment prediction
    cedar = [h for h in raw["payment_history"] if h["counterparty"] == "Cedar & Finch Consulting"]
    assert len(cedar) == 5
    prediction = next(p for p in session.dataset["predictions"] if p["id"] == "JDS-2610-02")
    assert prediction["basis"] == "counterparty" and prediction["likely_late"] is True


def test_retagging_changes_operating_cash(client):
    upload(client, SAMPLE_TAGS)
    one = client.get("/summary").json()
    one_forecast = client.get("/forecast?days=30").json()
    assert one["operating_cash"] == 19434.51
    assert session.dataset["raw"]["starting_balance"] == 19434.51

    both = dict(SAMPLE_TAGS, acct_savings="operating")
    assert upload(client, both).json()["status"] == "loaded"
    two = client.get("/summary").json()
    raw = session.dataset["raw"]
    assert raw["starting_balance"] == 26946.98  # 19434.51 + 7512.47, the two operating balances
    assert two["operating_cash"] == forecast(session.dataset["baseline"], 30)["starting_balance"] == 26946.98
    assert two["operating_cash"] != one["operating_cash"]
    assert client.get("/forecast?days=30").json()["baseline"]["starting_balance"] == 26946.98
    assert [a["counts_toward_runway"] for a in two["accounts"]] == [True, False, True]

    # tag it back: the savings balance drops out again
    upload(client, SAMPLE_TAGS)
    assert client.get("/summary").json()["operating_cash"] == 19434.51
    assert client.get("/forecast?days=30").json() == one_forecast


def test_customer_funds_balance_in_upload_never_counts(client):
    upload(client, SAMPLE_TAGS)
    before = client.get("/forecast?days=90").json()
    before_runway = client.get("/summary").json()["runway"]
    bigger = replace_in_sample("accounts", "acct_tax,Tax Reserve,4200.00", "acct_tax,Tax Reserve,9994200.00")
    body = upload(client, SAMPLE_TAGS, overrides={"accounts": bigger}).json()
    assert body["status"] == "loaded"
    assert session.dataset["raw"]["starting_balance"] == 19434.51
    assert client.get("/forecast?days=90").json() == before
    summary = client.get("/summary").json()
    assert summary["runway"] == before_runway and summary["operating_cash"] == 19434.51
    assert any("$9,994,200.00" in line for line in summary["summary"])


def test_user_tags_override_suggestions(client):
    tags = {"acct_operating": "customer_funds", "acct_tax": "operating"}
    body = upload(client, tags).json()
    assert body["status"] == "loaded"
    assert [(a["suggested_type"], a["type"]) for a in body["accounts"]] == [
        ("operating", "customer_funds"), ("customer_funds", "operating"),
        ("customer_funds", "customer_funds")]
    assert client.get("/summary").json()["operating_cash"] == 4200.0


def test_missing_column(client):
    no_due = replace_in_sample("invoices", "issue_date,due_date,amount", "issue_date,amount")
    body = upload(client, overrides={"invoices": no_due}).json()
    assert body["status"] == "invalid"
    assert {"file": "invoices", "row": None, "column": "due_date",
            "message": "Missing column: due_date"} in body["errors"]
    assert body["files"][2]["missing_columns"] == ["due_date"]
    assert body["active"] is None
    # still invalid, and nothing loads, when tags are sent
    body = upload(client, SAMPLE_TAGS, overrides={"invoices": no_due}).json()
    assert body["status"] == "invalid" and body["active"] is None and session.dataset is None


def test_bad_number_and_bad_status(client):
    text = (SAMPLE / "transactions.csv").read_text().splitlines()
    assert text[14].startswith("txn_0014") and text[31].startswith("txn_0031")
    text[14] = text[14].replace(",-64.99,", ',"12,00",')
    text[31] = text[31].replace(",completed,", ",pending,")
    body = upload(client, overrides={"transactions": "\n".join(text).encode()}).json()
    assert body["status"] == "invalid"
    assert {"file": "transactions", "row": 14, "column": "amount",
            "message": '"12,00" is not a number'} in body["errors"]
    assert {"file": "transactions", "row": 31, "column": "status",
            "message": '"pending" is not one of: completed, scheduled'} in body["errors"]


def test_bad_date_direction_and_unknown_account(client):
    invoices = replace_in_sample("invoices", "payable,2026-05-01,2026-05-05", "owed,2026-05-01,05/05/2026")
    transactions = replace_in_sample("transactions", "txn_0002,acct_operating", "txn_0002,acct_missing")
    body = upload(client, overrides={"invoices": invoices, "transactions": transactions}).json()
    assert body["status"] == "invalid"
    found = {(e["file"], e["row"], e["column"]): e["message"] for e in body["errors"]}
    assert found[("invoices", 1, "direction")] == '"owed" is not one of: receivable, payable'
    assert found[("invoices", 1, "due_date")] == '"05/05/2026" is not a date (use YYYY-MM-DD)'
    assert found[("transactions", 2, "account_id")] == '"acct_missing" is not in the accounts file'


def test_no_operating_account(client):
    tags = {k: "customer_funds" for k in SAMPLE_TAGS}
    body = upload(client, tags).json()
    assert body["status"] == "invalid" and body["active"] is None
    assert body["errors"] == [{"file": "accounts", "row": None, "column": None,
                               "message": "Tag at least one account as operating."}]
    assert session.dataset is None and session.upload is None


def test_missing_required_file_is_400(client):
    for skip in (("accounts",), ("transactions",), ("accounts", "transactions")):
        r = client.post("/upload", files=sample_files(skip=skip))
        assert r.status_code == 400 and r.json()["error"]["code"] == "bad_request"
    r = client.post("/upload")
    assert r.status_code == 400 and r.json()["error"]["code"] == "bad_request"


def test_bad_account_tags_is_400(client):
    for tags in ("not json", '["a"]', '{"acct_operating": "spending"}'):
        r = client.post("/upload", files=sample_files(), data={"account_tags": tags})
        assert r.status_code == 400 and r.json()["error"]["code"] == "bad_request", tags


def test_invoices_file_is_optional(client):
    body = upload(client, SAMPLE_TAGS, skip=("invoices",)).json()
    assert body["status"] == "loaded"
    assert [f["file"] for f in body["files"]] == ["accounts", "transactions"]
    assert client.get("/datasets").json()["datasets"][-1]["description"] == "2 files, 3 accounts"
    assert client.get("/summary").status_code == 200


def test_empty_and_unreadable_files(client):
    body = upload(client, overrides={"transactions": b""}).json()
    assert body["status"] == "invalid"
    assert any(e["file"] == "transactions" and e["message"] == "The file is empty." for e in body["errors"])
    body = upload(client, overrides={"accounts": b"\xff\xfe\x00bad"}).json()
    assert body["status"] == "invalid"


def test_upload_survives_selecting_a_demo_dataset(client):
    upload(client, SAMPLE_TAGS)
    client.post("/datasets/select", json={"id": "danger"})
    assert client.get("/summary").json()["company"] == "Larkfield Pay"
    assert client.post("/datasets/select", json={"id": "upload"}).json() == {"active": "upload"}
    assert client.get("/summary").json()["operating_cash"] == 19434.51


def test_upload_clears_scenario(danger):
    danger.post("/ask", json={"question": "add an expense"})
    assert session.changes
    upload(danger, SAMPLE_TAGS)
    assert session.changes == [] and danger.get("/summary").json()["scenario"] is None


def test_suggested_tags():
    cases = {"Operating Account": "operating", "Main checking": "operating", "Current account": "operating",
             "Customer funds (FBO)": "customer_funds", "Client money": "customer_funds",
             "Safeguarding": "customer_funds", "Escrow": "customer_funds", "Custodial": "customer_funds",
             "Held for merchants": "customer_funds", "Customer operating float": "customer_funds",
             "Tax Reserve": "customer_funds", "Business Savings": "customer_funds", "": "customer_funds"}
    for name, tag in cases.items():
        assert csv_upload.suggest_tag(name) == tag, name
