# 60-Second Demo Script

Deal: **D01 — Meridian Bank** (negotiation, $85,000). CISO raises a `security`
objection. Open suggestion: `soc2_case_study` (currently #1 with 3 of 3).

## Before the demo (not timed)

```bash
# Windows (Git Bash)
.venv/Scripts/python.exe reset.py      # full reset: SQLite + Hindsight
.venv/Scripts/python.exe main.py       # server on http://127.0.0.1:8000

# macOS / Linux
.venv/bin/python reset.py
.venv/bin/python main.py
```

Open `http://127.0.0.1:8000/` in the browser. Keep the **Playbook** and
**Memory** tabs closed until the script calls for them.

## 0:00–0:10 — The problem

Open **Pre-Call Brief**. Say:

"A sales rep walks into a renewal call and forgets why the last security
objection failed. A normal chatbot answers from general training data. It
does not know this deal's history. This agent does."

## 0:10–0:25 — Interaction 1: the agent remembers

D01 is already selected and its latest transcript is filled in. Add one new
line to the transcript, for example:

> Please also share your SOC 2 Type II report and a sandbox POC plan.

This makes it a new call (the same transcript is not saved twice). Turn
**Memory ON**, then press **Generate brief**.

Point at the result:

- **Call #3 saved to SQLite and remembered in Hindsight.**
- **Evidence used** lists recalled memories from `deal-D01` and
  `playbook-outcomes`, plus the live SQLite ranking.
- The brief recommends a tactic and shows its sample size.

## 0:25–0:45 — Log the outcome, ranking changes

In the brief, press **Log outcome** on the **SOC 2 case study** rebuttal, set
**Result = lost** and **Used = yes**, note:

> CISO rejected the SOC 2 summary and asked for a sandbox POC before approving

Press **Log outcome**. Say:

"SQLite is the source of truth. One logged loss changes the ranking."

Open **Playbook**:

- `pilot_offer` is now #1: **4 of 5 (80%)**.
- `soc2_case_study` dropped to #2: **3 of 4 (75%)**, with the failure reason
  shown under **Known issues**.
- **Recalled from Hindsight** shows the playbook memories.

## 0:45–0:55 — Interaction 2: the agent learns

Open **Memory**. Show:

- The sync line: calls and outcomes in SQLite, and pending sync.
- **Deal memory in SQLite**: Call #3 with an **in Hindsight** badge, open and
  logged suggestions, the new outcome.
- **Recalled from Hindsight**: fresh memory text from `deal-D01` and
  `playbook-outcomes` that includes the new failure reason.

Switch back to **Pre-Call Brief**, pick **D02 — Cedar Health**, **Memory ON**,
and generate. The evidence now includes the updated ranking (`pilot_offer`
4 of 5 above `soc2_case_study` 3 of 4) and the new D01 failure memory, so the
brief steers away from repeating the failed `soc2_case_study` move for a
similar security objection.

## 0:55–1:00 — Close

"Chatbots forget. This agent retains every call and outcome to Hindsight,
recalls memory on each brief, and reflects on the playbook when asked. You
can watch it learn in the Memory tab."

## Backup: Ask the Agent

Open **Ask Agent** and ask:

> What works when the CISO raises a security objection?

Press the **Send** button. The answer cites `soc2_case_study`, `sandbox_poc`,
real deals (D06, D10, D15), and the new D01 failure.

## At-risk deals (optional)

Scroll to **At-risk deals**. The seed starts with 9 flagged deals: D01, D02,
D04 (no contact 18 days), D05 (Clari), D08, D09 (no contact 20 days, Gong),
D14, D16, D17.
