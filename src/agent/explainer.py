"""ForecastResult -> plain English."""

import json
import os

from langchain.chat_models import init_chat_model

from src.agent.prompts import EXPLAINER_PROMPT
from src.shared.models import ScenarioChange

MODEL = os.getenv("SCENARIO_MODEL", "claude-sonnet-4-6")

explainer_model = init_chat_model(MODEL)


def explain(question: str, change: ScenarioChange, forecast: dict) -> str:
    message = (
        f"Question: {question}\n"
        f"Scenario change: {change.model_dump_json()}\n"
        f"Forecast result: {json.dumps(forecast)}"
    )
    response = explainer_model.invoke(
        [{"role": "system", "content": EXPLAINER_PROMPT}, {"role": "user", "content": message}]
    )
    return response.text