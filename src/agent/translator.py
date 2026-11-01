"""Question -> ScenarioChange."""

import csv
import json
import os
from datetime import date
from pathlib import Path

from langchain.agents import create_agent

from src.agent.prompts import TRANSLATOR_PROMPT
from src.shared.models import ScenarioChange  # format owned by Lara, see SCHEMA.md

MODEL = os.getenv("SCENARIO_MODEL", "claude-sonnet-4-6")  # e.g. "openai:gpt-5.5"
INVOICES_PATH = Path(__file__).parents[2] / "data" / "sample" / "invoices.csv"


def load_invoices(path: Path = INVOICES_PATH) -> list[dict]:
    """Read invoices from the shared sample CSV. Adjust column names to match SCHEMA.md."""
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def lookup_invoices(client: str) -> str:
    """Find upcoming unpaid invoices for a client by name. Returns JSON."""
    matches = [i for i in load_invoices() if client.lower() in i["client"].lower()]
    return json.dumps(matches) if matches else "No invoices found for that client."


translator = create_agent(
    model=MODEL,
    tools=[lookup_invoices],
    system_prompt=TRANSLATOR_PROMPT.format(today=date.today().isoformat()),
    response_format=ScenarioChange,
)


def translate_question(question: str) -> ScenarioChange:
    result = translator.invoke({"messages": [{"role": "user", "content": question}]})
    return result["structured_response"]