"""Run the agent in the terminal.

From the repo root:
    python -m src.agent.cli
"""

import json
from pathlib import Path

from src.agent.explainer import explain
from src.agent.translator import translate_question

FORECAST_PATH = Path(__file__).parents[2] / "data" / "sample" / "forecast_example.json"


def main() -> None:
    # TODO: replace with Lara's scenarios.py once it can rerun the forecast
    forecast = json.loads(FORECAST_PATH.read_text())

    print("Ask a 'what if' question (or 'quit').")
    print("Try: What if Acme pays 30 days late?  /  What if I buy a $1,200 laptop on Dec 1?\n")
    while True:
        question = input("> ").strip()
        if question.lower() in {"quit", "exit", "q"}:
            break
        if not question:
            continue

        change = translate_question(question)
        print("\nScenario change:")
        print(change.model_dump_json(indent=2, exclude_none=True))

        print("\nExplanation:")
        print(explain(question, change, forecast), "\n")


if __name__ == "__main__":
    main()