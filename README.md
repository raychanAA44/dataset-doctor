---
title: Dataset Doctor
sdk: docker
app_port: 7860
---

# Dataset Doctor

A health check for SFT datasets, with one-click healing via
[Adaption](https://adaptionlabs.ai) Adaptive Data.

Upload a JSONL or CSV instruction dataset and get an instant report:
row count, exact duplicates, empty fields, unparseable lines, length
distribution, suspected truncations, label balance, and a 0–100 health
score with a concrete issue list. Then heal it: Dataset Doctor sends the
data through Adaption's Adaptive Data pipeline (deduplication + prompt
rephrasing + regenerated completions), shows a before/after comparison,
and gives you the cleaned JSONL to download.

Built for Rack It Up 2026 (Developer Tools theme).

## How it works

1. **Analyze** — pure-stdlib parsing and scoring on the server
   (`app/health.py`). No data leaves the server in this step.
2. **Estimate** — with your own Adaption API key (bring your own key),
   the dataset is uploaded via the official SDK
   (`client.datasets.upload_file`), ingestion is polled to completion,
   and `client.datasets.adapt(..., estimate=True)` returns a credit
   quote before anything is spent.
3. **Heal** — on confirmation, `client.datasets.adapt` runs with the
   documented `deduplication` and `prompt_rephrase` recipes,
   `wait_for_completion` polls the run, and the result is downloaded
   as JSONL (`client.datasets.download(..., file_format="jsonl")`).
   The healed data is re-scored with the same health check so the
   before/after numbers are directly comparable.

Column mapping is detected automatically: `instruction`/`prompt`/
`question` → prompt, `output`/`completion`/`response`/`answer` →
completion, `input` → context (Alpaca style), `label`/`category` →
label distribution.

## Privacy and safety

- Bring your own Adaption API key. It is used only for your estimate/run
  calls, held in memory for the duration of the request, and never
  stored, logged, or echoed in error messages.
- Uploads are capped at 10 MB and kept in server memory only; sessions
  expire after one hour.
- A built-in demo dataset (60 lines with typical flaws) lets you try
  the health check without any key.

## Run locally

```bash
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 7860
```

Open http://localhost:7860, click **Try demo dataset**, then paste an
Adaption API key (Settings → API keys at adaptionlabs.ai) to estimate
and heal.

## Deploy

The included `Dockerfile` targets Hugging Face Spaces (Docker SDK,
port 7860) and works on any container host:

```bash
docker build -t dataset-doctor .
docker run -p 7860:7860 dataset-doctor
```

## Project layout

```
app/main.py             FastAPI app: analyze / estimate / heal / download
app/health.py           Dataset parsing + health scoring (stdlib only)
app/adaption_client.py  Adaption SDK integration (BYOK, sanitized errors)
static/index.html       Single-page UI, no build step
demo/demo_dataset.jsonl Built-in flawed demo dataset
tools/make_demo.py      Demo dataset generator
```
