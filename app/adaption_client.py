"""Adaption Adaptive Data integration (BYOK).

Follows the official quickstart: https://docs.adaptionlabs.ai/adaptive-data-quickstart
and https://docs.adaptionlabs.ai/adaptive-data/configure-adaptive-data

The user's API key is passed in per call, held only in memory for the
duration of that call, and never written to disk or logs. Error messages
are sanitized so a key can never echo back to the client.
"""
from __future__ import annotations

import os
import tempfile
import time


class HealError(Exception):
    """User-facing error with a sanitized message."""


def _client(api_key: str):
    try:
        from adaption import Adaption
    except ImportError as exc:  # pragma: no cover
        raise HealError("Adaption SDK is not installed on the server.") from exc
    try:
        return Adaption(api_key=api_key)
    except Exception as exc:
        raise HealError(_sanitize(exc, api_key)) from exc


def _sanitize(exc: Exception, api_key: str) -> str:
    msg = str(exc) or exc.__class__.__name__
    if api_key:
        msg = msg.replace(api_key, "[redacted]")
    return msg[:300]


def _error_message(status, api_key: str) -> str:
    """Pull status.error_data.message (sanitized) for a failed run."""
    err = getattr(status, "error_data", None)
    msg = (getattr(err, "message", None) or "") if err else ""
    msg = str(msg).strip()
    if api_key:
        msg = msg.replace(api_key, "[redacted]")
    return msg[:300]


def _column_mapping(prompt_col: str, completion_col: str | None, columns: list[str]) -> dict:
    mapping: dict = {"prompt": prompt_col}
    if completion_col:
        mapping["completion"] = completion_col
    # Alpaca-style context column, per the quickstart's column mapping.
    if "input" in columns and prompt_col != "input":
        mapping["context"] = ["input"]
    return mapping


def _recipes() -> dict:
    # Documented recipes: deduplication + prompt rephrasing.
    return {"recipes": {"deduplication": True, "prompt_rephrase": True}}


def upload_and_estimate(
    api_key: str,
    raw: bytes,
    filename: str,
    prompt_col: str,
    completion_col: str | None,
    columns: list[str],
    max_rows: int | None = None,
) -> dict:
    """Upload the dataset, wait for ingestion, return a credit estimate."""
    client = _client(api_key)
    suffix = os.path.splitext(filename or "dataset.jsonl")[1] or ".jsonl"
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(raw)
            tmp_path = tmp.name
        dataset = client.datasets.upload_file(tmp_path)
        dataset_id = dataset.dataset_id

        deadline = time.time() + 300
        while True:
            status = client.datasets.get_status(dataset_id)
            if status.status == "failed":
                msg = _error_message(status, api_key) or "unknown error"
                raise HealError(f"Ingestion failed: {msg}")
            if status.row_count is not None:
                break
            if time.time() > deadline:
                raise HealError("Timed out waiting for dataset ingestion.")
            time.sleep(5)

        job_specification = {"max_rows": max_rows} if max_rows else None
        kwargs = {
            "column_mapping": _column_mapping(prompt_col, completion_col, columns),
            "recipe_specification": _recipes(),
            "estimate": True,
        }
        if job_specification:
            kwargs["job_specification"] = job_specification
        estimate = client.datasets.adapt(dataset_id, **kwargs)
        return {
            "dataset_id": dataset_id,
            "row_count": status.row_count,
            "estimated_credits": estimate.estimated_credits_consumed,
        }
    except HealError:
        raise
    except Exception as exc:
        raise HealError(_sanitize(exc, api_key)) from exc
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.unlink(tmp_path)


def run_and_download(
    api_key: str,
    dataset_id: str,
    prompt_col: str,
    completion_col: str | None,
    columns: list[str],
    max_rows: int | None = None,
) -> bytes:
    """Start the adaptation run, wait for completion, return JSONL bytes."""
    client = _client(api_key)
    try:
        kwargs = {
            "column_mapping": _column_mapping(prompt_col, completion_col, columns),
            "recipe_specification": _recipes(),
        }
        if max_rows:
            kwargs["job_specification"] = {"max_rows": max_rows}
        run = client.datasets.adapt(dataset_id, **kwargs)
        _ = run.run_id

        status = client.datasets.wait_for_completion(dataset_id, timeout=3600)
        if status.status == "failed":
            detail = _error_message(status, api_key)
            suffix = f": {detail}" if detail else "."
            raise HealError(f"Adaptive Data run failed on Adaption's side{suffix}")

        export = client.datasets.download(dataset_id, file_format="jsonl")
        return export.read()
    except HealError:
        raise
    except Exception as exc:
        raise HealError(_sanitize(exc, api_key)) from exc
