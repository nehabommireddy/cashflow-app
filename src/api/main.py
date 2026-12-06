"""HTTP API for the cash flow demo. Contract: docs/contract.md.

Run from the repo root:
    uvicorn src.api.main:app --port 8000

Env:
    DEMO_DATASET   id of a demo dataset to load at startup (for example "danger")
    DEMO_DATA_DIR  folder holding the demo datasets (default data/demo)
"""
from __future__ import annotations

import json
import logging
import os

from fastapi import Body, FastAPI, File, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import adapter, csv_upload
from .state import session

log = logging.getLogger("cashflow.api")

ALLOWED_DAYS = (30, 60, 90)
CANNOT_ASK = ("Questions are not available right now. The forecast and runway above are "
              "still up to date.")
WHAT_CAN_BE_ASKED = ("I can model late payouts, volume changes, new costs, cancelled costs, "
                     "and new funding. Try one of the suggested questions.")


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, details: list | None = None) -> None:
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details or []


def _error(status: int, code: str, message: str, details: list | None = None) -> JSONResponse:
    return JSONResponse(status_code=status,
                        content={"error": {"code": code, "message": message, "details": details or []}})


def _require_dataset() -> dict:
    if session.dataset is None:
        raise ApiError(409, "no_dataset", "Load a dataset first.")
    return session.dataset


def _engine_error(err: Exception) -> ApiError:
    return ApiError(422, "engine_error", f"The forecast could not be run: {err}")


# ---------------------------------------------------------------- agent bridge

def _bridge():
    """The question bridge, imported on first use so the app starts without it."""
    from . import agent_bridge
    return agent_bridge


def _llm_available() -> bool:
    try:
        return bool(_bridge().llm_available())
    except Exception:  # missing file, missing packages, anything: the model path is off
        return False


# ---------------------------------------------------------------- handlers

def health() -> dict:
    return {"ok": True, "active": session.active_id, "llm": _llm_available()}


def list_datasets() -> dict:
    with session.lock:
        datasets = adapter.list_demo_datasets()
        if session.upload is not None:
            up = session.upload
            datasets.append({"id": up["id"], "name": up["name"],
                             "description": up["description"], "kind": up["kind"]})
        return {"datasets": datasets, "active": session.active_id}


def _load_dataset(dataset_id: str) -> dict:
    if dataset_id == adapter.UPLOAD_ID and session.upload is not None:
        return session.upload
    try:
        return adapter.load_demo_dataset(dataset_id)
    except KeyError:
        raise ApiError(404, "unknown_dataset", f'No dataset called "{dataset_id}".') from None
    except adapter.DatasetError as err:
        raise ApiError(422, "engine_error", f'Dataset "{dataset_id}" could not be loaded: {err}') from None
    except adapter.ENGINE_ERRORS as err:
        raise ApiError(422, "engine_error",
                       f'Dataset "{dataset_id}" could not be loaded: {err}') from None


def select_dataset(body: dict = Body(default=None)) -> dict:
    dataset_id = body.get("id") if isinstance(body, dict) else None
    if not isinstance(dataset_id, str) or not dataset_id:
        raise ApiError(400, "bad_request", 'Send the dataset to load as {"id": "..."}.')
    with session.lock:
        session.activate(_load_dataset(dataset_id))
        return {"active": session.active_id}


def _parse_tags(text: str | None) -> dict[str, str] | None:
    if text is None or not text.strip():
        return None
    try:
        tags = json.loads(text)
    except ValueError:
        raise ApiError(400, "bad_request", "account_tags is not valid JSON.") from None
    if not isinstance(tags, dict):
        raise ApiError(400, "bad_request", "account_tags must map each account_id to a tag.")
    bad = [f"{k}: {v!r}" for k, v in tags.items() if v not in csv_upload.TAGS]
    if bad:
        raise ApiError(400, "bad_request",
                       'Each account tag must be "operating" or "customer_funds".', bad)
    return tags


def upload(accounts: UploadFile | None = File(default=None),
           transactions: UploadFile | None = File(default=None),
           invoices: UploadFile | None = File(default=None),
           account_tags: str | None = Form(default=None)) -> dict:
    missing = [name for name, f in (("accounts", accounts), ("transactions", transactions)) if f is None]
    if missing:
        raise ApiError(400, "bad_request", f"Missing file: {', '.join(missing)}.", missing)
    tags = _parse_tags(account_tags)

    files = {}
    for name, f in (("accounts", accounts), ("transactions", transactions), ("invoices", invoices)):
        if f is not None:
            files[name] = (f.filename or f"{name}.csv", f.file.read())
    parsed = csv_upload.parse_upload(files, tags)
    errors = parsed["errors"]

    with session.lock:
        status = "invalid" if errors else "needs_tagging"
        if not errors and tags is not None:
            final_tags = {a["account_id"]: a["type"] for a in parsed["accounts"]}
            if csv_upload.OPERATING not in final_tags.values():
                errors.append({"file": "accounts", "row": None, "column": None,
                               "message": "Tag at least one account as operating."})
                status = "invalid"
            else:
                try:
                    dataset = adapter.make_upload_dataset(parsed, final_tags)
                except adapter.ENGINE_ERRORS as err:
                    errors.append({"file": "accounts", "row": None, "column": None,
                                   "message": f"The forecast could not be run on these files: {err}"})
                    status = "invalid"
                else:
                    session.upload = dataset
                    session.activate(dataset)
                    status = "loaded"
        return {"status": status, "files": parsed["files"], "accounts": parsed["accounts"],
                "errors": errors, "active": session.active_id}


def get_forecast(days: str = "30") -> dict:
    if days not in {str(d) for d in ALLOWED_DAYS}:
        raise ApiError(400, "bad_days", "days must be 30, 60 or 90.")
    with session.lock:
        dataset = _require_dataset()
        try:
            return adapter.forecast_payload(dataset, session.changes, int(days))
        except adapter.ENGINE_ERRORS as err:
            raise _engine_error(err) from None


def get_summary() -> dict:
    with session.lock:
        dataset = _require_dataset()
        try:
            return adapter.summary_payload(dataset, session.changes)
        except adapter.ENGINE_ERRORS as err:
            raise _engine_error(err) from None


def _clean_history(history) -> list[dict] | None:
    if not isinstance(history, list):
        return None
    return [{"role": str(h["role"]), "content": str(h["content"])} for h in history
            if isinstance(h, dict) and "role" in h and "content" in h]


def ask(body: dict = Body(default=None)) -> dict:
    question = body.get("question") if isinstance(body, dict) else None
    if not isinstance(question, str) or not question.strip():
        raise ApiError(400, "bad_request", 'Send a question as {"question": "..."}.')
    question = question.strip()

    with session.lock:
        dataset = _require_dataset()
        baseline = dataset["baseline"]
        history = _clean_history(body.get("history"))
        if history is None:
            history = [dict(h) for h in session.history]

        understood, answer, source, change, replaces = False, CANNOT_ASK, "fallback", None, None
        try:
            result = _bridge().ask(
                question, history, data=adapter.baseline_copy(dataset),
                applied=[dict(c) for c in session.changes],
                context={"primary_processor": dataset["primary_processor"],
                         "as_of": baseline["as_of"], "company": dataset["name"]})
            understood = bool(result.get("understood"))
            answer = str(result.get("answer") or WHAT_CAN_BE_ASKED)
            source = "llm" if result.get("source") == "llm" else "fallback"
            change = result.get("change") if isinstance(result.get("change"), dict) else None
            replaces = result.get("replaces")
        except Exception:  # the bridge promises not to raise; never let a question take the API down
            log.exception("question bridge failed")

        if understood and change is None:
            understood = False
        if understood:
            change = dict(change)
            change.setdefault("label", str(change.get("type", "Change")).replace("_", " ").capitalize())
            # A repeat of the same kind of change on the same target takes the old one's place.
            kept = [c for i, c in enumerate(session.changes)
                    if not (isinstance(replaces, int) and i == replaces)]
            stacked = kept + [change]
            try:
                scenario = adapter.scenario_state(baseline, stacked)
                adapter.forecast_payload(dataset, stacked, ALLOWED_DAYS[0])
            except adapter.ENGINE_ERRORS as err:
                understood, change = False, None
                answer = f"That change could not be applied: {err}. Try one of the suggested questions."
            else:
                session.changes = stacked
        if not understood:
            change = None
            try:
                scenario = adapter.scenario_state(baseline, session.changes)
            except adapter.ENGINE_ERRORS as err:
                raise _engine_error(err) from None

        session.history.append({"role": "user", "content": question})
        session.history.append({"role": "assistant", "content": answer})
        return {"question": question, "understood": understood, "answer": answer,
                "source": source, "change": change, "scenario": scenario}


def reset() -> dict:
    with session.lock:
        session.clear_scenario()
        return {"active": session.active_id, "scenario": None}


# ---------------------------------------------------------------- app

def _preload() -> None:
    dataset_id = (os.environ.get("DEMO_DATASET") or "").strip()
    if not dataset_id:
        return
    try:
        session.activate(_load_dataset(dataset_id))
    except ApiError as err:
        log.warning("DEMO_DATASET=%s was not loaded: %s", dataset_id, err.message)


def create_app() -> FastAPI:
    api = FastAPI(title="Cash flow forecaster API")
    api.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
        allow_methods=["*"], allow_headers=["*"])

    @api.exception_handler(ApiError)
    async def _api_error(_: Request, err: ApiError) -> JSONResponse:
        return _error(err.status, err.code, err.message, err.details)

    @api.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, err: RequestValidationError) -> JSONResponse:
        details = [f"{'.'.join(str(p) for p in e.get('loc', []))}: {e.get('msg', '')}" for e in err.errors()]
        return _error(400, "bad_request", "The request could not be read.", details)

    @api.exception_handler(StarletteHTTPException)
    async def _http_error(_: Request, err: StarletteHTTPException) -> JSONResponse:
        code = "not_found" if err.status_code == 404 else "bad_request"
        return _error(err.status_code, code, str(err.detail))

    api.add_api_route("/health", health, methods=["GET"])
    api.add_api_route("/datasets", list_datasets, methods=["GET"])
    api.add_api_route("/datasets/select", select_dataset, methods=["POST"])
    api.add_api_route("/upload", upload, methods=["POST"])
    api.add_api_route("/forecast", get_forecast, methods=["GET"])
    api.add_api_route("/summary", get_summary, methods=["GET"])
    api.add_api_route("/ask", ask, methods=["POST"])
    api.add_api_route("/reset", reset, methods=["POST"])

    _preload()
    return api


app = create_app()
