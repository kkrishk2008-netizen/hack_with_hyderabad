# Deal Intelligence Agent — Phase 1 Setup

## Requirements

- Python 3.10+
- A Hindsight Cloud API key and a Groq API key

## Setup

```bash
# 1. Create the virtual environment (Python 3.10+)
python3 -m venv .venv

# 2. Install pinned dependencies
.venv/bin/pip install -r requirements.txt

# 3. Create your local env file and fill in real keys
cp .env.example .env
```

Variables in `.env`:

| Variable | Purpose |
| --- | --- |
| `HINDSIGHT_URL` | Hindsight Cloud base URL (default `https://api.hindsight.vectorize.io`) |
| `HINDSIGHT_API_KEY` | Hindsight API key (`hsk_...`) |
| `GROQ_API_KEY` | Groq API key (`gsk_...`) |

`.env` is git-ignored; never commit it or paste keys into source files.

## Run the smoke test

```bash
.venv/bin/python smoke_test.py
```

Expected output on success:

```
Hindsight: PASS — recalled 1 memory item(s): '...'
Groq:      PASS — openai/gpt-oss-120b replied 'OK'
```

Exit code is `0` only when both Hindsight and Groq pass. On failure, the output
names the variable to check (`HINDSIGHT_URL`, `HINDSIGHT_API_KEY`, or `GROQ_API_KEY`).
# hack_with_hyderabad
