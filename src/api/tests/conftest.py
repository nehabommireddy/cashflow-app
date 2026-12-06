import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.api import main
from src.api.state import session

FIXTURES = Path(__file__).parent / "fixtures" / "demo_like"
REPO_ROOT = Path(__file__).resolve().parents[3]
SAMPLE = REPO_ROOT / "data" / "sample"


class FakeBridge:
    """Stands in for agent_bridge: maps known questions to fixed changes."""

    CHANGES = {
        "late": {"type": "late_payout", "source": "Northgate Payments", "days": 30,
                 "label": "Northgate Payments pays 30 days late"},
        "expense": {"type": "add_expense", "amount": 5000, "date": "2027-01-05",
                    "name": "New hire laptop", "label": "Add a $5,000 expense"},
        "broken": {"type": "late_payout", "source": "Nobody", "days": 30, "label": "Nobody pays late"},
    }

    def __init__(self):
        self.calls = []

    def llm_available(self):
        return False

    def ask(self, question, history=None, *, data, applied=None, context=None):
        self.calls.append({"question": question, "history": history, "data": data,
                           "applied": applied, "context": context})
        for key, change in self.CHANGES.items():
            if key in question:
                return {"understood": True, "answer": f"Applied: {change['label']}.",
                        "source": "fallback", "change": dict(change)}
        return {"understood": False, "answer": "Try one of the suggested questions.",
                "source": "fallback", "change": None}


@pytest.fixture
def demo_dir(tmp_path, monkeypatch):
    """A private, editable copy of the demo-like datasets."""
    target = tmp_path / "demo"
    shutil.copytree(FIXTURES, target)
    monkeypatch.setenv("DEMO_DATA_DIR", str(target))
    monkeypatch.delenv("DEMO_DATASET", raising=False)
    return target


@pytest.fixture
def bridge(monkeypatch):
    fake = FakeBridge()
    monkeypatch.setattr(main, "_bridge", lambda: fake)
    return fake


@pytest.fixture
def client(demo_dir, bridge):
    session.clear_all()
    with TestClient(main.create_app()) as c:
        yield c
    session.clear_all()


@pytest.fixture
def danger(client):
    assert client.post("/datasets/select", json={"id": "danger"}).status_code == 200
    return client


def sample_files(overrides=None, skip=()):
    """Multipart `files` for POST /upload from data/sample, with optional replaced content."""
    files = {}
    for name in ("accounts", "transactions", "invoices"):
        if name in skip:
            continue
        content = (SAMPLE / f"{name}.csv").read_bytes()
        if overrides and name in overrides:
            content = overrides[name]
        files[name] = (f"{name}.csv", content, "text/csv")
    return files
