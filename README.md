# Deal Intelligence Agent

A small sales-assistant app for B2B deals. It gives a rep a pre-call brief,
saves every call and outcome as memory, tracks which rebuttal tactics work,
and flags deals that need attention.

- **SQLite** is the source of truth for deals, calls, suggestions, outcomes,
  tactic rankings, and risk flags.
- **Hindsight** is the memory layer: memories of calls and outcomes, plus
  recall and reflect over them. Memory is recalled on briefs and shown in the
  UI, so the learning loop is visible.
- **Groq** (`openai/gpt-oss-120b`) writes the pre-call brief from SQLite facts
  and Hindsight recall.

The UI has five views: **Overview** (dashboard), **Pre-Call Brief**,
**Playbook**, **Memory**, and **Ask Agent** (chat).

## Requirements

- Python 3.10+
- A Hindsight Cloud API key (`hsk_...`)
- A Groq API key (`gsk_...`)

## Setup

Windows (PowerShell / cmd):

```bash
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env
```

macOS / Linux / Git Bash:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
```

Fill in the real keys in `.env`.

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

Windows paths are shown; on macOS / Linux use `.venv/bin/python` instead.

```bash
# Check the keys work (Hindsight retain/recall + Groq chat)
.venv\Scripts\python.exe smoke_test.py

# Reset everything and reseed 18 demo deals (SQLite + Hindsight)
.venv\Scripts\python.exe reset.py

# Fast SQLite-only reset (skips Hindsight)
.venv\Scripts\python.exe reset.py --db-only

# Seed without deleting existing rows
.venv\Scripts\python.exe seed.py

# Start the API server on http://127.0.0.1:8000
.venv\Scripts\python.exe main.py
```

Open `http://127.0.0.1:8000/` in a browser. The server returns `index.html`
from `GET /`, and the page calls the API on the same origin. Do not open
`index.html` as a file.

`reset.py` runs in this order: clear Hindsight banks (`playbook-outcomes` and
`deal-*` only), delete `deals.db` (plus `-wal` and `-shm` sidecar files),
create tables, seed SQLite, then retain to Hindsight. It prints progress per
deal and per retained item.

`main.py` creates the SQLite tables on startup if they are missing, so the
server starts cleanly on a fresh clone. Run `reset.py` to load the 18 demo
deals.

## Architecture

| File | Role |
| --- | --- |
| `main.py` | FastAPI app and endpoints. Each SQLite connection commits and closes before any Hindsight or Groq call. |
| `db.py` | SQLite schema, CRUD, deterministic ranking, at-risk rules, open suggestions, stats, sync helpers. |
| `memory.py` | Hindsight wrapper: retain stories, recall (with retry), reflect, delete app banks, retry pending sync. |
| `llm.py` | Groq chat calls with Pydantic-validated JSON for briefs. Retries once on failure. |
| `prompts.py` | Fixed tactic labels, objection types, tactic IDs, thresholds. |
| `seed.py` | 18 demo deals (D01–D18). Splits `seed_sqlite()` from `retain_to_hindsight()`. |
| `reset.py` | Full reset with `--db-only`. |
| `smoke_test.py` | Key check for Hindsight and Groq. |
| `index.html` | UI shell: sidebar, views, outcome modal, confirm dialog. |
| `static/css/app.css` | UI styles and responsive layout. |
| `static/js/api.js` | Fetch client for the API. |
| `static/js/ui.js` | Shared UI helpers: icons, toasts, modals, formatting. |
| `static/js/app.js` | View logic: overview, brief, playbook, memory, chat. |
| `tests/test_app.py` | Offline test suite (SQLite, API, mocked Hindsight and Groq). |
| `DEMO.md` | 60-second demo script. |

### Data flow

1. A user picks a deal and pastes a transcript in **Pre-Call Brief**.
2. `POST /brief` reads the deal and its open suggestions from SQLite.
3. With **Memory ON**, it recalls deal memories from bank `deal-<deal_id>` and
   tactic outcomes from `playbook-outcomes`. The recall query includes the
   transcript, buyer role, and company.
4. Groq writes the brief from SQLite facts, ranking, and recalled memories.
5. A new transcript is saved as a call plus suggestions. The call is retained
   to Hindsight (or left `synced = 0` for retry if Hindsight fails). The same
   transcript is not saved twice.
6. The user logs the outcome in **Log an outcome**. `POST /outcome` writes
   SQLite first, then retains the outcome to Hindsight, then returns the new
   ranking.
7. **Memory & Learning** shows what SQLite stores for a deal and what
   Hindsight recalls, so the change in recommendations is observable.
8. `POST /sync/retry` (or **Sync pending memories**) sends rows with
   `synced = 0` to Hindsight.

### Rules

- Objection types: `price`, `security`, `integration`, `timing`, `competitor`.
- Tactic IDs: `pilot_offer`, `soc2_case_study`, `roi_breakdown`,
  `sandbox_poc`, `exec_sponsor`, `competitor_battlecard`.
- Results: `advanced`, `stalled`, `won`, `lost`. A win is `advanced` or `won`.
- Ranking (`db.get_ranked_tactics`) counts only outcomes with `used = 1`.
  It sorts by success rate, then total, then fixed code order. Tactics with
  fewer than 3 samples get `thin_evidence = true` with an "X of Y" label.
- At-risk rules (`db.get_at_risk_deals`, active deals only): no contact for
  more than 14 days, an unresolved objection type, or a mentioned competitor.
- SQLite is written first. If a Hindsight retain fails, the row stays
  `synced = 0` and `/sync/retry` can send it later.

## API

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/brief` | Pre-call brief. Body: `deal_id`, `transcript`, `memory_on`, `buyer_role`. Returns brief, evidence, recalls, saved call, and open suggestions. |
| `POST` | `/outcome` | Log an outcome. Writes SQLite, then retains to Hindsight, then updates ranking. Requires an existing suggestion for the deal. |
| `GET` | `/deals` | List deals. |
| `GET` | `/deals/{deal_id}/transcript` | Latest call transcript, buyer role, and open suggestions for a deal. |
| `GET` | `/playbook` | Tactic ranking plus Hindsight playbook recall. Optional `?objection_type=security`. |
| `POST` | `/ask` | Ask the playbook a question (Hindsight reflect). |
| `GET` | `/risks` | At-risk deals with reasons. |
| `GET` | `/memory/{deal_id}` | SQLite calls, suggestions, outcomes, plus Hindsight recall for the deal and playbook. |
| `GET` | `/stats` | Dashboard counts, top tactic, at-risk count, pending sync. |
| `GET` | `/activity` | Recent SQLite calls and outcomes across all deals. |
| `GET` | `/memory/search?q=` | Search stored SQLite memories (calls and outcomes). |
| `POST` | `/sync/retry` | Retain unsynced calls and outcomes to Hindsight. |

Validation errors return `422`. Missing deals or suggestions return `404`.
Logging uses the `deal_agent` logger (INFO for saves and syncs, WARNING for
Hindsight or Groq failures). Secrets are never logged.

## How retain, recall, and reflect are used

- **Retain** (`memory.retain_call`, `memory.retain_outcome`): every seeded
  call is stored in bank `deal-<deal_id>` with document id
  `<deal_id>-call-<n>`. Every outcome is stored in bank `playbook-outcomes`
  with document id `sugg-<suggestion_id>`. Each story states the buyer role,
  company, objection, tactic, whether the rep used it, result, and reason.
  Retain runs after each SQLite write commits and closes.
- **Recall** (`memory.recall`, `memory.recall_deal_context`,
  `memory.recall_playbook`): `/brief` with `memory_on = true` recalls similar
  deal memories and playbook outcomes. Recalled text goes into `evidence_used`
  and is passed to Groq with the SQLite ranking. `/playbook` also recalls the
  playbook bank. If Hindsight fails, the response sets `no_memory = true` and
  still returns the SQLite-only brief. One short retry hides indexing lag.
- **Reflect** (`memory.reflect_playbook`): `POST /ask` runs a low-budget
  reflect over `playbook-outcomes` and returns a short answer with the
  evidence behind it. If Hindsight fails, it returns `no_memory = true`.

## Learning loop

1. **Interaction 1:** Generate a brief for D01. The call is saved and retained
   to Hindsight. With no prior outcomes for that call, the brief relies on the
   seeded ranking and existing memories.
2. **Log outcome:** Record that `soc2_case_study` failed. The ranking changes:
   `soc2_case_study` drops from 3 of 3 to 3 of 4, and `pilot_offer` (4 of 5)
   becomes #1. The failure reason is retained to `playbook-outcomes`.
3. **Interaction 2:** Generate a brief for a similar security deal (D02). The
   evidence now includes the updated ranking and the recalled D01 failure, so
   the brief can avoid repeating the failed tactic.
4. **Repeated interactions:** Each new call, outcome, and failure reason is
   remembered and recalled. The **Memory & Learning** tab lets judges see the
   stored calls, sync status, and recalled Hindsight memories at each step.

## Tests

Install the dev dependencies once, then run the suite:

```bash
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m pytest tests -q
```

The 22 tests run offline. They cover ranking rules, at-risk rules, open
suggestions, memory story builders, recall shaping, sync retry with a fake
Hindsight client, brief save/dedupe/no-memory/retain-failure paths, outcome
validation and failure retry, the memory inspector, playbook and ask fallbacks,
and stats.

## Smoke test

```bash
.venv\Scripts\python.exe smoke_test.py
```

Expected output:

```
Hindsight: PASS — recalled 1 memory item(s): '...'
Groq:      PASS — openai/gpt-oss-120b replied 'OK'
```

Exit code is `0` only when both pass.

## Known limitations

- No user login or access control. Run it locally only.
- Suggestions can only be logged after they exist in SQLite. The UI creates
  them from briefs, seed data, or you can insert them with `db.add_suggestion`.
- Ranking is deterministic from SQLite. Hindsight memories change the brief
  text and evidence, not the SQLite counts.
- Hindsight recall depends on indexing time. The app retries once, but a
  fresh retain may still take a few seconds to appear.
- The app has no Band AI desktop integration.
