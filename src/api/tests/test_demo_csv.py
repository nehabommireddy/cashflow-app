"""The CSV files used to show the upload flow: both copies match the generator, load
cleanly, and give the same forecast as the dataset they were written from."""
import csv
import importlib.util
import io

import pytest

from src.api import adapter, agent_bridge, csv_upload
from src.api.tests.conftest import REPO_ROOT

CSV_DIR = REPO_ROOT / "data" / "demo" / "csv"
PUBLIC_DIR = REPO_ROOT / "web" / "public" / "sample-files"
NAMES = ("accounts", "transactions", "invoices")


def _generator():
    spec = importlib.util.spec_from_file_location("make_csv", REPO_ROOT / "data" / "demo" / "make_csv.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def uploaded(monkeypatch):
    monkeypatch.setattr(agent_bridge.llm_ask, "available", lambda: False)
    monkeypatch.setattr(agent_bridge, "llm_available", lambda: False)
    files = {name: (f"{name}.csv", (CSV_DIR / f"{name}.csv").read_bytes()) for name in NAMES}
    parsed = csv_upload.parse_upload(files)
    assert parsed["errors"] == []
    tags = {a["account_id"]: a["suggested_type"] for a in parsed["accounts"]}
    return adapter.make_upload_dataset(csv_upload.parse_upload(files, tags), tags)


def test_both_copies_match_the_generator():
    for name, (columns, rows) in _generator().build().items():
        out = io.StringIO(newline="")
        writer = csv.DictWriter(out, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)
        expected = out.getvalue().encode("utf-8")
        assert (CSV_DIR / name).read_bytes() == expected
        assert (PUBLIC_DIR / name).read_bytes() == expected


def test_upload_matches_the_dataset_it_came_from(uploaded):
    demo = adapter.summary_payload(adapter.load_demo_dataset("danger"), [])
    mine = adapter.summary_payload(uploaded, [])
    assert mine["runway"] == demo["runway"]
    assert mine["runway"]["months"] == 4.3
    assert mine["runway"]["cash_out_date"] == "2027-04-16"
    assert mine["operating_cash"] == demo["operating_cash"] == 349206.18
    counted = {a["account_name"]: a["counts_toward_runway"] for a in mine["accounts"]}
    assert counted == {"Operating": True, "Customer funds (FBO)": False}


def test_suggested_late_question_works_on_the_upload(uploaded):
    data = adapter.baseline_copy(uploaded)
    result = agent_bridge.ask("What if our biggest customer pays 30 days late?", [], data=data,
                              applied=[], context={"primary_processor": None, "as_of": data["as_of"]})
    assert result["understood"] is True
    assert result["change"]["type"] == "delay_client"
    assert result["change"]["client"] == "Northgate Payments"
    assert "from 4.3 to 2.2 months" in result["answer"]
