"""Prompt fragments and playbook metadata for the Deal Intelligence Agent.

These constants are shared by llm.py so the brief and extraction messages stay
in one place. The ranking itself stays deterministic in db.py; this module only
describes the tactic text used in briefs and outcomes.
"""

# Fixed tactic text shown in briefs and on the UI.
TACTIC_LABELS = {
    "pilot_offer": "Offer a tightly scoped 30-day pilot with a written success checklist and a decision date.",
    "soc2_case_study": "Share the SOC 2 Type II summary plus a reference customer in the same regulated industry.",
    "roi_breakdown": "Build a 3-year ROI model using the buyer's own numbers and show the payback month.",
    "sandbox_poc": "Run a time-boxed sandbox proof-of-concept with the buyer's security and IT team in the loop.",
    "exec_sponsor": "Ask the champion to co-present the business case with an executive sponsor before the next review.",
    "competitor_battlecard": "Use the battlecard to contrast onboarding speed, security posture and total cost of ownership.",
}

# One-line why-it-matters text for each tactic.
TACTIC_WHY = {
    "pilot_offer": "A short pilot makes the buyer ask for a decision by a fixed date, not a forever evaluation.",
    "soc2_case_study": "A SOC 2 summary plus a peer reference clears the security review faster than promises alone.",
    "roi_breakdown": "Cost objections usually disappear when the buyer sees payback in their own numbers.",
    "sandbox_poc": "A sandbox POC lets the buyer validate integration and security without committing to production.",
    "exec_sponsor": "Executive sponsorship keeps timing objections alive when budgets and priorities shift.",
    "competitor_battlecard": "A battlecard turns competitor noise into concrete, factual contrast on onboarding, security and cost.",
}

# Fixed objection types.
OBJECTION_TYPES = (
    "price",
    "security",
    "integration",
    "timing",
    "competitor",
)

# Fixed tactic IDs, in the code order used for ties.
TACTIC_IDS = (
    "pilot_offer",
    "soc2_case_study",
    "roi_breakdown",
    "sandbox_poc",
    "exec_sponsor",
    "competitor_battlecard",
)

# Success/failure outcomes for ranking and risk rules.
SUCCESS_RESULTS = ("advanced", "won")
FAILURE_RESULTS = ("stalled", "lost")

# Thresholds used by ranking and risk rules.
THIN_EVIDENCE_THRESHOLD = 3
AT_RISK_DAYS = 14

# Memory bank names.
PLAYBOOK_BANK = "playbook-outcomes"
