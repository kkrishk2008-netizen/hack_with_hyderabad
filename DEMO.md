# 3-Minute Demo Script

Demo deals used:

- **D01 — Meridian Bank** (negotiation, $85,000): CISO Daniel raises a
  `security` objection. Open suggestion: `soc2_case_study`.
- **D02 — Cedar Health** (negotiation, $78,000): CISO Owen raises a `security`
  objection. Open suggestion: `sandbox_poc`.

## Before the demo (not timed)

```bash
.venv/bin/python reset.py            # full reset: SQLite + Hindsight
.venv/bin/python main.py             # server on http://127.0.0.1:8000
```

Open `index.html` (or use `curl` on the API).

## 0:00–0:30 — Show the starting ranking

Open the **Tactics & Playbook** tab.

- `soc2_case_study` is #1: **3 of 3** (100%).
- `pilot_offer` is #2: **4 of 5** (80%).
- `sandbox_poc` is #3: **2 of 3** (67%).
- `exec_sponsor` and `competitor_battlecard` carry the **thin evidence** badge
  (1 of 2 each).

Say: "SQLite counts every outcome. Hindsight holds the stories behind them."

## 0:30–1:10 — Brief for D01, memory off and on

In **Pre-Call Brief**:

1. Pick **D01 — Meridian Bank (negotiation)**.
2. Buyer role: `CISO`.
3. Paste the transcript:

   > Daniel (CISO): Before we go further I need evidence on encryption,
   > access controls and incident response. Price is fine, but security is the
   > blocker for our board.

4. Generate with **Memory: OFF**. Point out: the brief recommends
   `soc2_case_study` for the `security` objection, and Evidence used is empty.
5. Turn **Memory: ON** and generate again. Point out the new section:
   recalled memories from `deal-D01` and from `playbook-outcomes`, listed in
   **Evidence used** and sent to the brief.

## 1:10–1:40 — Log a failed outcome for D01

In **2. Log an outcome**:

- Suggestion ID: `s-D01-open`
- Deal ID: `D01`
- Objection type: `security`
- Tactic ID: `soc2_case_study`
- Used?: `Yes`
- Result: `lost`
- Note: `CISO rejected the SOC 2 summary and asked for a sandbox POC before approving`

Press **Log outcome**. The message confirms it is saved to SQLite and synced
to Hindsight.

## 1:40–2:20 — Ranking changes, then brief for D02

Switch to **Tactics & Playbook**:

- `pilot_offer` is now #1: **4 of 5** (80%).
- `soc2_case_study` dropped to #2: **3 of 4** (75%), with the failure reason
  shown as a known issue.

Say: "One logged loss changed the ranking. The count is from SQLite; the
memory of why it failed is in Hindsight."

Back in **Pre-Call Brief**:

1. Pick **D02 — Cedar Health (negotiation)**.
2. Buyer role: `CISO`.
3. Paste the transcript:

   > Owen (CISO): We cannot send patient data to a vendor without a security
   > review. Show me how your platform isolates tenant data and handles audit
   > logging.

4. Keep **Memory: ON** and generate. Point out that the evidence lists the
   updated SQLite ranking: `pilot_offer` 4 of 5 is now ahead of
   `soc2_case_study` 3 of 4. The brief focuses on `sandbox_poc` for D02.

## 2:20–2:50 — Ask the playbook and show at-risk deals

In **Ask the Playbook**:

> What works when the CISO raises a security objection?

Press **Ask**. Point out the answer: it cites `soc2_case_study`, `sandbox_poc`,
and real deals such as Harbor Freight Co (D06) and Copperfield Insurance (D15),
and mentions the new D01 failure.

Scroll to **At-risk deals** (or `GET /risks`):

- **D01 — Meridian Bank**: unresolved integration objection; unresolved
  security objection.
- **D02 — Cedar Health**: unresolved integration objection; unresolved
  security objection.
- **D04 — Bluewave Retail**: no contact for 18 days.
- **D05 — Nimbus Analytics**: competitor mentioned: Clari.
- **D09 — Lumen Telecom**: no contact for 20 days; competitor mentioned: Gong.
- 9 deals total.

## 2:50–3:00 — Close

"SQLite gives deterministic counts and rules. Hindsight gives the memory:
retain on every call and outcome, recall on every brief, and reflect on every
question. The brief changes when the evidence changes."
