# Deal Intelligence Agent

A small sales-assistant app for B2B deals. It gives a rep a pre-call brief,
tracks which rebuttal tactics work, and flags deals that need attention.

- **SQLite** is the source of truth for deals, calls, suggestions, outcomes,
  tactic rankings, and risk flags.
- **Hindsight** is the memory layer: memories of calls and outcomes, plus
  recall and reflect over them.
- **Groq** (`openai/gpt-oss-120b`) writes the pre-call brief from SQLite facts
  and Hindsight recall.

## Requirements

- Python 3.10+
- A Hindsight Cloud API key (`hsk_...`)
- A Groq API key (`gsk_...`)

## Setup

```bash
# 1. Create the virtual environment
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
| `HINDSIGHT_TIMEOUT` | Optional Hindsight request timeout in seconds (default `30`) |
| `GROQ_TIMEOUT` | Optional Groq request timeout in seconds (default `120`) |
| `DEAL_DB_PATH` | Optional SQLite path (default `deals.db`) |

`.env` is git-ignored. Never commit it or paste keys into source files.

## Seed and run

```bash
# Check the keys work (Hindsight retain/recall + Groq chat)
.venv/bin/python smoke_test.py

# Reset everything and reseed 18 demo deals
.venv/bin/python reset.py

# Fast SQLite-only reset (skips Hindsight)
.venv/bin/python reset.py --db-only

# Seed without deleting existing rows
.venv/bin/python seed.py

# Start the API server on http://127.0.0.1:8000
.venv/bin/python main.py
```

`reset.py` runs in this order: clear Hindsight banks (`playbook-outcomes` and
`deal-*` only), delete `deals.db`, create tables, seed SQLite, then retain to
Hindsight. It prints progress per deal and per retained item, so slowness is
easy to tell from a hang.

Open `http://127.0.0.1:8000/` in a browser for the two-tab UI. The server
returns `index.html` from `GET /`, and the page calls the API on the same
origin (`window.location.origin`).

## Architecture

| File | Role |
| --- | --- |
| `main.py` | FastAPI app and endpoints. Each SQLite connection commits and closes before any Hindsight or Groq call. |
| `db.py` | SQLite schema, CRUD, deterministic ranking, at-risk rules, sync helpers. |
| `memory.py` | Hindsight wrapper: retain stories, recall, reflect, delete app banks, retry pending sync. |
| `llm.py` | Groq chat calls with Pydantic-validated JSON for briefs. |
| `prompts.py` | Fixed tactic labels, objection types, tactic IDs, thresholds. |
| `seed.py` | 18 demo deals (D01–D18). Splits `seed_sqlite()` from `retain_to_hindsight()`. |
| `reset.py` | Full reset with `--db-only`. |
| `smoke_test.py` | Key check for Hindsight and Groq. |
| `index.html` | Two-tab UI: pre-call brief + outcome form; tactics, ask, risks. |

### Rules

- Objection types: `price`, `security`, `integration`, `timing`, `competitor`.
- Tactic IDs: `pilot_offer`, `soc2_case_study`, `roi_breakdown`,
  `sandbox_poc`, `exec_sponsor`, `competitor_battlecard`.
- Results: `advanced`, `stalled`, `won`, `lost`. A win is `advanced` or `won`.
- Ranking (`db.get_ranked_tactics`) counts only outcomes with `used = 1`.
  It sorts by success rate, then total, then fixed code order. Tactics with
  fewer than 3 samples get `thin_evidence = true` with a "X of Y" label.
- At-risk rules (`db.get_at_risk_deals`, active deals only): no contact for
  more than 14 days, an unresolved objection type, or a mentioned competitor.
- SQLite is written first. If a Hindsight retain fails, the row stays
  `synced = 0` and `/sync/retry` can send it later.

## API

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/brief` | Pre-call brief. Body: `deal_id`, `transcript`, `memory_on`, `buyer_role`. |
| `POST` | `/outcome` | Log an outcome. Writes SQLite, then retains to Hindsight, then updates ranking. |
| `GET` | `/deals` | List deals. |
| `GET` | `/deals/{deal_id}/transcript` | Latest call transcript, buyer role, and open suggestions for a deal. |
| `GET` | `/playbook` | Tactic ranking plus Hindsight playbook recall. |
| `POST` | `/ask` | Ask the playbook a question (Hindsight reflect). |
| `GET` | `/risks` | At-risk deals with reasons. |
| `POST` | `/sync/retry` | Retain unsynced calls and outcomes to Hindsight. |

## How retain, recall, and reflect are used

- **Retain** (`memory.retain_call`, `memory.retain_outcome`): every seeded
  call is stored in bank `deal-<deal_id>` with document id
  `<deal_id>-call-<n>`. Every outcome is stored in bank `playbook-outcomes`
  with document id `sugg-<suggestion_id>`. Each story states the buyer role,
  company, objection, tactic, whether the rep used it, result, and reason.
  Retain runs after seed SQLite, and on `POST /outcome` after the SQLite write
  commits and closes.
- **Recall** (`memory.recall`, `memory.recall_deal_context`,
  `memory.recall_playbook`): `/brief` with `memory_on = true` recalls similar
  deal memories from `deal-<deal_id>` and tactic outcomes from
  `playbook-outcomes`. Recalled text goes into `evidence_used` and is passed
  to Groq with the SQLite ranking. `/playbook` also recalls the playbook bank.
  If Hindsight fails, the response sets `no_memory = true` and still returns
  the SQLite-only brief.
- **Reflect** (`memory.reflect_playbook`): `POST /ask` runs a low-budget
  reflect over `playbook-outcomes` and returns a short answer with the
  evidence behind it. If Hindsight fails, it returns `no_memory = true`.

## Smoke test

```bash
.venv/bin/python smoke_test.py
```

Expected output:

```
Hindsight: PASS — recalled 1 memory item(s): '...'
Groq:      PASS — openai/gpt-oss-120b replied 'OK'
```

Exit code is `0` only when both pass.
