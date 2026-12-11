"""Dataset health analysis: parse JSONL/CSV SFT data and score it.

Pure stdlib. No network, no disk writes.
"""
from __future__ import annotations

import csv
import io
import json
import statistics
from collections import Counter

PROMPT_COLUMNS = ("instruction", "prompt", "question")
COMPLETION_COLUMNS = ("output", "completion", "response", "answer")
LABEL_COLUMNS = ("label", "category", "class", "tag")
TERMINAL = tuple('.!?。！？:：)）"\'”’》】')


def _pick(columns: list[str], candidates: tuple[str, ...]) -> str | None:
    lower = {c.lower(): c for c in columns}
    for cand in candidates:
        if cand in lower:
            return lower[cand]
    return None


def parse_dataset(raw: bytes, filename: str) -> dict:
    """Return {rows, bad_lines, columns, format}. Rows are dicts of str."""
    text = raw.decode("utf-8", errors="replace")
    name = (filename or "").lower()
    if name.endswith(".csv"):
        return _parse_csv(text)
    return _parse_jsonl(text)


def _parse_jsonl(text: str) -> dict:
    rows, bad = [], 0
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            bad += 1
            continue
        if not isinstance(obj, dict):
            bad += 1
            continue
        rows.append({str(k): ("" if v is None else str(v)) for k, v in obj.items()})
    columns = list(rows[0].keys()) if rows else []
    return {"rows": rows, "bad_lines": bad, "columns": columns, "format": "jsonl"}


def _parse_csv(text: str) -> dict:
    reader = csv.DictReader(io.StringIO(text))
    rows, bad = [], 0
    for rec in reader:
        if rec is None or None in rec.values() and all(v is None for v in rec.values()):
            bad += 1
            continue
        rows.append({str(k): ("" if v is None else str(v)) for k, v in rec.items() if k})
    columns = list(reader.fieldnames or [])
    return {"rows": rows, "bad_lines": bad, "columns": columns, "format": "csv"}


def clean_for_upload(
    raw: bytes, filename: str, completion_col: str | None
) -> tuple[bytes, int, int]:
    """Pre-clean before Adaption upload.

    Drops unparseable lines and rows with an empty completion; every other
    field is kept as-is. Duplicates stay (the deduplication recipe handles
    them). Returns (jsonl_bytes, cleaned_rows, dropped_rows).
    """
    parsed = parse_dataset(raw, filename)
    kept = [
        r for r in parsed["rows"]
        if not completion_col or r.get(completion_col, "").strip()
    ]
    dropped = parsed["bad_lines"] + (len(parsed["rows"]) - len(kept))
    payload = "\n".join(json.dumps(r, ensure_ascii=False) for r in kept)
    if payload:
        payload += "\n"
    return payload.encode("utf-8"), len(kept), dropped


def _length_stats(values: list[int]) -> dict:
    if not values:
        return {"min": 0, "median": 0, "p95": 0, "max": 0}
    ordered = sorted(values)
    p95 = ordered[min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1))))]
    return {
        "min": ordered[0],
        "median": int(statistics.median(ordered)),
        "p95": p95,
        "max": ordered[-1],
    }


def _looks_truncated(text: str) -> bool:
    t = text.strip()
    if len(t) < 120:
        return False
    if t.endswith("...") or t.endswith("…"):
        return True
    return not t.endswith(TERMINAL)


def analyze(parsed: dict) -> dict:
    rows = parsed["rows"]
    columns = parsed["columns"]
    prompt_col = _pick(columns, PROMPT_COLUMNS)
    completion_col = _pick(columns, COMPLETION_COLUMNS)
    label_col = _pick(columns, LABEL_COLUMNS)
    total = len(rows)
    bad = parsed["bad_lines"]

    issues: list[dict] = []

    def issue(kind: str, count: int, detail: str) -> None:
        if count:
            issues.append({"kind": kind, "count": count, "detail": detail})

    # Duplicates: exact prompt+completion pairs, and duplicate prompts.
    pair_keys = [
        ((r.get(prompt_col, "") if prompt_col else ""), (r.get(completion_col, "") if completion_col else ""))
        for r in rows
    ]
    dup_rows = total - len(set(pair_keys)) if total else 0
    prompt_counts = Counter(k[0] for k in pair_keys if k[0].strip())
    dup_prompts = sum(c - 1 for c in prompt_counts.values() if c > 1)

    empty_prompt = sum(1 for r in rows if prompt_col and not r.get(prompt_col, "").strip())
    empty_completion = sum(
        1 for r in rows if completion_col and not r.get(completion_col, "").strip()
    )
    short_completion = sum(
        1
        for r in rows
        if completion_col and 0 < len(r.get(completion_col, "").strip()) < 10
    )
    truncated = sum(
        1 for r in rows if completion_col and _looks_truncated(r.get(completion_col, ""))
    )

    prompt_lens = [len(r.get(prompt_col, "")) for r in rows] if prompt_col else []
    completion_lens = (
        [len(r.get(completion_col, "")) for r in rows] if completion_col else []
    )

    labels: dict[str, int] = {}
    if label_col:
        labels = dict(Counter(r.get(label_col, "").strip() or "(empty)" for r in rows).most_common(20))

    issue("bad_lines", bad, "Lines that failed to parse and were skipped.")
    issue("duplicate_rows", dup_rows, "Exact prompt+completion duplicates.")
    issue("duplicate_prompts", dup_prompts, "Repeated prompts beyond the first occurrence.")
    issue("empty_prompt", empty_prompt, "Rows with an empty prompt field.")
    issue("empty_completion", empty_completion, "Rows with an empty completion field.")
    issue("short_completion", short_completion, "Completions under 10 characters.")
    issue("suspected_truncation", truncated, "Long completions ending mid-sentence.")
    if not prompt_col:
        issues.append({"kind": "missing_prompt_column", "count": 1,
                       "detail": "No instruction/prompt/question column found."})
    if not completion_col:
        issues.append({"kind": "missing_completion_column", "count": 1,
                       "detail": "No output/completion/response/answer column found."})
    if label_col and labels and total:
        top_share = max(labels.values()) / total
        if top_share > 0.8 and len(labels) > 1:
            issues.append({"kind": "label_imbalance", "count": 1,
                           "detail": f"Top label covers {top_share:.0%} of rows."})

    # Presence of a flaw class costs a base amount, scaled further by its
    # rate, so a dataset with several flaw classes scores visibly lower
    # than a clean one even when each class affects few rows.
    def deduct(count: int, base: float, per_rate: float, cap: float) -> float:
        if not count or not total:
            return 0.0
        return min(cap, base + per_rate * count / total)

    score = 100.0
    score -= deduct(dup_rows, 8, 40, 20)
    score -= deduct(empty_prompt + empty_completion, 6, 40, 18)
    score -= deduct(bad, 5, 30, 15)
    score -= deduct(truncated, 4, 20, 12)
    score -= deduct(short_completion, 3, 15, 8)
    if not prompt_col or not completion_col:
        score -= 15
    if label_col and labels and total and len(labels) > 1 and max(labels.values()) / total > 0.8:
        score -= 5
    score = max(0, min(100, round(score)))

    return {
        "format": parsed["format"],
        "columns": columns,
        "prompt_column": prompt_col,
        "completion_column": completion_col,
        "label_column": label_col,
        "total_rows": total,
        "bad_lines": bad,
        "duplicate_rows": dup_rows,
        "duplicate_prompts": dup_prompts,
        "empty_prompt": empty_prompt,
        "empty_completion": empty_completion,
        "short_completion": short_completion,
        "suspected_truncation": truncated,
        "prompt_length": _length_stats(prompt_lens),
        "completion_length": _length_stats(completion_lens),
        "labels": labels,
        "health_score": score,
        "issues": issues,
        "sample_rows": rows[:3],
    }
