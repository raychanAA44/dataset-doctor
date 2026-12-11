"""Dataset Doctor — SFT dataset health check + heal with Adaption.

Sessions live in memory only (uploaded bytes, heal state, healed bytes).
API keys are accepted per request, used for that call, and never stored
or logged.
"""
from __future__ import annotations

import threading
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel

from . import adaption_client
from .health import analyze, clean_for_upload, parse_dataset

BASE = Path(__file__).resolve().parent.parent
MAX_UPLOAD = 10 * 1024 * 1024  # 10 MB
SESSION_TTL = 3600

app = FastAPI(title="Dataset Doctor")

_sessions: dict[str, dict] = {}
_lock = threading.Lock()


def _new_session(raw: bytes, filename: str, report: dict) -> str:
    sid = uuid.uuid4().hex
    with _lock:
        _gc()
        _sessions[sid] = {
            "raw": raw,
            "filename": filename,
            "report": report,
            "created": time.time(),
            "dataset_id": None,
            "heal_status": "idle",  # idle | estimating | estimated | running | done | failed
            "heal_error": None,
            "estimated_credits": None,
            "healed_bytes": None,
            "healed_report": None,
        }
    return sid


def _gc() -> None:
    now = time.time()
    for sid in [s for s, v in _sessions.items() if now - v["created"] > SESSION_TTL]:
        del _sessions[sid]


def _get_session(sid: str) -> dict:
    with _lock:
        sess = _sessions.get(sid)
    if not sess:
        raise HTTPException(404, "Session expired. Upload the dataset again.")
    return sess


@app.get("/")
def index() -> FileResponse:
    return FileResponse(BASE / "static" / "index.html", media_type="text/html")


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}


def _analyze_bytes(raw: bytes, filename: str) -> JSONResponse:
    if len(raw) > MAX_UPLOAD:
        raise HTTPException(413, "File too large. Limit is 10 MB.")
    if not raw.strip():
        raise HTTPException(400, "File is empty.")
    parsed = parse_dataset(raw, filename)
    if not parsed["rows"]:
        raise HTTPException(400, "No parseable rows found. Expected JSONL or CSV.")
    report = analyze(parsed)
    sid = _new_session(raw, filename, report)
    return JSONResponse({"session_id": sid, "report": report})


@app.post("/api/analyze")
async def analyze_upload(file: UploadFile = File(...)) -> JSONResponse:
    raw = await file.read(MAX_UPLOAD + 1)
    return _analyze_bytes(raw, file.filename or "dataset.jsonl")


@app.post("/api/analyze/demo")
def analyze_demo() -> JSONResponse:
    demo = BASE / "demo" / "demo_dataset.jsonl"
    return _analyze_bytes(demo.read_bytes(), "demo_dataset.jsonl")


class HealRequest(BaseModel):
    session_id: str
    api_key: str
    max_rows: int | None = None


def _require_columns(sess: dict) -> tuple[str, str | None, list[str]]:
    report = sess["report"]
    if not report["prompt_column"]:
        raise HTTPException(400, "No prompt column detected; cannot map columns for Adaption.")
    return report["prompt_column"], report["completion_column"], report["columns"]


@app.post("/api/heal/estimate")
def heal_estimate(req: HealRequest) -> dict:
    if not req.api_key.strip():
        raise HTTPException(400, "Paste your Adaption API key first.")
    sess = _get_session(req.session_id)
    prompt_col, completion_col, columns = _require_columns(sess)
    cleaned_raw, cleaned_rows, dropped_rows = clean_for_upload(
        sess["raw"], sess["filename"], completion_col
    )
    if not cleaned_rows:
        raise HTTPException(400, "Nothing left to heal after dropping bad/empty rows.")
    sess["heal_status"] = "estimating"
    try:
        result = adaption_client.upload_and_estimate(
            req.api_key.strip(), cleaned_raw, "cleaned_dataset.jsonl",
            prompt_col, completion_col, columns, req.max_rows,
        )
    except adaption_client.HealError as exc:
        sess["heal_status"] = "failed"
        sess["heal_error"] = str(exc)
        raise HTTPException(502, str(exc)) from exc
    sess["dataset_id"] = result["dataset_id"]
    sess["estimated_credits"] = result["estimated_credits"]
    sess["cleaned_rows"] = cleaned_rows
    sess["dropped_rows"] = dropped_rows
    sess["heal_status"] = "estimated"
    return {
        "estimated_credits": result["estimated_credits"],
        "row_count": result["row_count"],
        "cleaned_rows": cleaned_rows,
        "dropped_rows": dropped_rows,
    }


@app.post("/api/heal/run")
def heal_run(req: HealRequest) -> dict:
    if not req.api_key.strip():
        raise HTTPException(400, "Paste your Adaption API key first.")
    sess = _get_session(req.session_id)
    if not sess["dataset_id"]:
        raise HTTPException(400, "Run the estimate step first.")
    if sess["heal_status"] == "running":
        return {"status": "running"}
    prompt_col, completion_col, columns = _require_columns(sess)
    sess["heal_status"] = "running"
    sess["heal_error"] = None
    api_key = req.api_key.strip()

    def work() -> None:
        try:
            healed = adaption_client.run_and_download(
                api_key, sess["dataset_id"], prompt_col, completion_col,
                columns, req.max_rows,
            )
            sess["healed_bytes"] = healed
            sess["healed_report"] = analyze(parse_dataset(healed, "healed.jsonl"))
            sess["heal_status"] = "done"
        except Exception as exc:  # message already sanitized in client layer
            sess["heal_status"] = "failed"
            sess["heal_error"] = str(exc)[:300]

    threading.Thread(target=work, daemon=True).start()
    return {"status": "running"}


@app.get("/api/heal/status/{session_id}")
def heal_status(session_id: str) -> dict:
    sess = _get_session(session_id)
    out = {
        "status": sess["heal_status"],
        "error": sess["heal_error"],
        "estimated_credits": sess["estimated_credits"],
    }
    if sess["heal_status"] == "done":
        before, after = sess["report"], sess["healed_report"]
        out["comparison"] = {
            "before": {"rows": before["total_rows"], "health_score": before["health_score"]},
            "after": {"rows": after["total_rows"], "health_score": after["health_score"]},
            "after_issues": after["issues"],
            "after_sample_rows": after["sample_rows"],
        }
    return out


@app.get("/api/heal/download/{session_id}")
def heal_download(session_id: str) -> Response:
    sess = _get_session(session_id)
    if not sess["healed_bytes"]:
        raise HTTPException(404, "Healed dataset is not ready yet.")
    return Response(
        content=sess["healed_bytes"],
        media_type="application/x-ndjson",
        headers={"Content-Disposition": 'attachment; filename="healed_dataset.jsonl"'},
    )
