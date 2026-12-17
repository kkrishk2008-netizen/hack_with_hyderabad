"""Seed 18 realistic B2B deals into SQLite, then sync to Hindsight.

If Hindsight is unreachable, rows stay synced=0 and can be retried later with
memory.sync_pending(conn) (or the /sync/retry endpoint in Stage 4).
"""

from datetime import datetime, timedelta, timezone

import db
import memory

REBUTTALS = {
    "pilot_offer": "Offer a tightly scoped 30-day pilot with a written success checklist and a decision date.",
    "soc2_case_study": "Share the SOC 2 Type II summary plus a reference customer in the same regulated industry.",
    "roi_breakdown": "Build a 3-year ROI model using the buyer's own numbers and show the payback month.",
    "sandbox_poc": "Run a time-boxed sandbox proof-of-concept with the buyer's security and IT team in the loop.",
    "exec_sponsor": "Ask the champion to co-present the business case with an executive sponsor before the next review.",
    "competitor_battlecard": "Use the battlecard to contrast onboarding speed, security posture and total cost of ownership.",
}

# Demo deals: D01 logs a failure that drops soc2_case_study below pilot_offer;
# D02 is the similar security-objection deal used to show the changed ranking.
DEALS = [
    {
        "deal_id": "D01",
        "company": "Meridian Bank",
        "stage": "negotiation",
        "value_usd": 85000,
        "competitor": None,
        "calls": [
            {
                "role": "CTO",
                "days_ago": 6,
                "objections": ["integration"],
                "transcript": "Maya (CTO): Our core banking stack is old; any new tool has to plug into our loan-origination system without becoming a six-month IT project.",
            },
            {
                "role": "CISO",
                "days_ago": 2,
                "objections": ["security"],
                "transcript": "Daniel (CISO): Before we go further I need evidence on encryption, access controls and incident response. Price is fine, but security is the blocker for our board.",
            },
        ],
        "outcomes": [],
        "open_suggestions": [
            {"suggestion_id": "s-D01-open", "objection_type": "security", "tactic_id": "soc2_case_study"},
        ],
    },
    {
        "deal_id": "D02",
        "company": "Cedar Health",
        "stage": "negotiation",
        "value_usd": 78000,
        "competitor": None,
        "calls": [
            {
                "role": "VP Engineering",
                "days_ago": 7,
                "objections": ["integration"],
                "transcript": "Priya (VP Engineering): Our EHR vendor only exposes a narrow HL7 interface, so integration effort is my main worry.",
            },
            {
                "role": "CISO",
                "days_ago": 3,
                "objections": ["security"],
                "transcript": "Owen (CISO): We cannot send patient data to a vendor without a security review. Show me how your platform isolates tenant data and handles audit logging.",
            },
        ],
        "outcomes": [],
        "open_suggestions": [
            {"suggestion_id": "s-D02-open", "objection_type": "security", "tactic_id": "sandbox_poc"},
        ],
    },
    {
        "deal_id": "D03",
        "company": "Atlas Manufacturing",
        "stage": "proposal",
        "value_usd": 42000,
        "competitor": None,
        "calls": [
            {
                "role": "CFO",
                "days_ago": 5,
                "objections": ["price"],
                "transcript": "Janet (CFO): The quote is 30% above what we budgeted, and I cannot take that to the board as-is.",
            },
        ],
        "outcomes": [
            {"suggestion_id": "s-D03-1", "objection_type": "price", "tactic_id": "pilot_offer",
             "used": True, "result": "stalled",
             "note": "Buyer wanted a 12-month pilot; legal review stalled the 30-day offer"},
            {"suggestion_id": "s-D03-2", "objection_type": "price", "tactic_id": "roi_breakdown",
             "used": True, "result": "advanced",
             "note": "ROI model reframed cost against manual processing hours and moved the deal forward"},
        ],
    },
    {
        "deal_id": "D04",
        "company": "Bluewave Retail",
        "stage": "discovery",
        "value_usd": 28000,
        "competitor": None,
        "calls": [
            {
                "role": "COO",
                "days_ago": 18,
                "objections": ["timing"],
                "transcript": "Luis (COO): We are frozen until after the holiday season; revisit in Q1 when the new budget lands.",
            },
        ],
        "outcomes": [
            {"suggestion_id": "s-D04-1", "objection_type": "timing", "tactic_id": "pilot_offer",
             "used": True, "result": "advanced",
             "note": "Pilot scheduled to start right after Q1 budget approval"},
        ],
    },
    {
        "deal_id": "D05",
        "company": "Nimbus Analytics",
        "stage": "negotiation",
        "value_usd": 65000,
        "competitor": "Clari",
        "calls": [
            {
                "role": "VP Revenue Operations",
                "days_ago": 4,
                "objections": ["competitor"],
                "transcript": "Tara (VP RevOps): We already have a Clari pilot running, so your team needs a clear reason to switch.",
            },
            {
                "role": "Head of Sales Ops",
                "days_ago": 1,
                "objections": ["competitor"],
                "transcript": "Sam (Head of Sales Ops): Clari's forecasting is good enough. Tell me why your onboarding is worth switching mid-quarter.",
            },
        ],
        "outcomes": [
            {"suggestion_id": "s-D05-1", "objection_type": "competitor", "tactic_id": "pilot_offer",
             "used": True, "result": "advanced",
             "note": "Pilot offer shifted the evaluation from feature parity to time-to-value"},
        ],
    },
    {
        "deal_id": "D06",
        "company": "Harbor Freight Co",
        "stage": "closed_won",
        "value_usd": 54000,
        "competitor": None,
        "calls": [
            {
                "role": "VP Engineering",
                "days_ago": 30,
                "objections": ["integration"],
                "transcript": "Kevin (VP Engineering): Your API has to sync with our SAP inventory system and keep up with nightly batch loads.",
            },
            {
                "role": "CISO",
                "days_ago": 25,
                "objections": ["security"],
                "transcript": "Aisha (CISO): Once the integration held up in the POC, I signed off on the security package.",
            },
        ],
        "outcomes": [
            {"suggestion_id": "s-D06-1", "objection_type": "integration", "tactic_id": "sandbox_poc",
             "used": True, "result": "won",
             "note": "SAP sync passed the nightly batch test inside the sandbox POC"},
            {"suggestion_id": "s-D06-2", "objection_type": "security", "tactic_id": "soc2_case_study",
             "used": True, "result": "advanced",
             "note": "Security review closed faster after sharing the SOC 2 summary"},
        ],
    },
    {
        "deal_id": "D07",
        "company": "Sunstone Energy",
        "stage": "closed_lost",
        "value_usd": 90000,
        "competitor": None,
        "calls": [
            {
                "role": "CFO",
                "days_ago": 30,
                "objections": ["price"],
                "transcript": "Margaret (CFO): Procurement will not approve this unless the ROI is undeniable and security clears an on-prem audit.",
            },
        ],
        "outcomes": [
            {"suggestion_id": "s-D07-1", "objection_type": "price", "tactic_id": "roi_breakdown",
             "used": True, "result": "lost",
             "note": "CFO required an on-prem audit before approving; the ROI model alone didn't clear it"},
        ],
    },
    {
        "deal_id": "D08",
        "company": "Vertex Robotics",
        "stage": "proposal",
        "value_usd": 36000,
        "competitor": None,
        "calls": [
            {
                "role": "Director of IT Security",
                "days_ago": 4,
                "objections": ["integration"],
                "transcript": "Grace (IT Security): We need to see the product run on our own infrastructure before we expose production data.",
            },
        ],
        "outcomes": [
            {"suggestion_id": "s-D08-1", "objection_type": "integration", "tactic_id": "sandbox_poc",
             "used": True, "result": "lost",
             "note": "Infosec blocked the cloud sandbox and demanded an on-prem POC"},
        ],
    },
    {
        "deal_id": "D09",
        "company": "Lumen Telecom",
        "stage": "negotiation",
        "value_usd": 120000,
        "competitor": "Gong",
        "calls": [
            {
                "role": "COO",
                "days_ago": 20,
                "objections": ["timing"],
                "transcript": "Nadia (COO): Our rollout is paused until the merger integration finishes; I need an executive champion to keep this alive.",
            },
        ],
        "outcomes": [
            {"suggestion_id": "s-D09-1", "objection_type": "timing", "tactic_id": "exec_sponsor",
             "used": True, "result": "advanced",
             "note": "Executive sponsor joined the steering committee and kept the timeline alive"},
        ],
    },
    {
        "deal_id": "D10",
        "company": "Ironwood Capital",
        "stage": "closed_won",
        "value_usd": 72000,
        "competitor": None,
        "calls": [
            {
                "role": "CISO",
                "days_ago": 22,
                "objections": ["security"],
                "transcript": "Brian (CISO): I need the SOC 2 report and a reference from a regulated customer before I approve.",
            },
        ],
        "outcomes": [
            {"suggestion_id": "s-D10-1", "objection_type": "security", "tactic_id": "soc2_case_study",
             "used": True, "result": "won",
             "note": "CISO approved after the SOC 2 Type II report and a peer reference call"},
        ],
    },
    {
        "deal_id": "D11",
        "company": "Kestrel Airlines",
        "stage": "proposal",
        "value_usd": 58000,
        "competitor": None,
        "calls": [
            {
                "role": "VP Customer Operations",
                "days_ago": 6,
                "objections": ["timing"],
                "transcript": "Hannah (VP Customer Ops): We cannot start a big rollout this quarter, but I could justify a small pilot if it showed results before the summer peak.",
            },
        ],
        "outcomes": [
            {"suggestion_id": "s-D11-1", "objection_type": "timing", "tactic_id": "pilot_offer",
             "used": True, "result": "advanced",
             "note": "Buyer agreed to a small pilot timed to finish before the summer peak"},
        ],
    },
    {
        "deal_id": "D12",
        "company": "Pinecrest Software",
        "stage": "discovery",
        "value_usd": 22000,
        "competitor": None,
        "calls": [
            {
                "role": "CFO",
                "days_ago": 2,
                "objections": ["price"],
                "transcript": "Alex (CFO): Your pricing is high for a 40-person team, and I need a clear payback story.",
            },
        ],
        "outcomes": [
            {"suggestion_id": "s-D12-1", "objection_type": "price", "tactic_id": "roi_breakdown",
             "used": True, "result": "advanced",
             "note": "CFO liked the 14-month payback case and moved the deal to procurement"},
            {"suggestion_id": "s-D12-2", "objection_type": "price", "tactic_id": "exec_sponsor",
             "used": False, "result": "won",
             "note": "Champion escalated internally without the rep ever using an exec sponsor"},
        ],
    },
    {
        "deal_id": "D13",
        "company": "Redwood Logistics",
        "stage": "closed_lost",
        "value_usd": 48000,
        "competitor": None,
        "calls": [
            {
                "role": "New CIO",
                "days_ago": 28,
                "objections": ["timing"],
                "transcript": "Victor (New CIO): I am freezing all new software spend for two quarters while we finish our ERP migration.",
            },
        ],
        "outcomes": [
            {"suggestion_id": "s-D13-1", "objection_type": "timing", "tactic_id": "roi_breakdown",
             "used": True, "result": "lost",
             "note": "New CIO paused all software spend for two quarters despite the ROI case"},
        ],
    },
    {
        "deal_id": "D14",
        "company": "Silverline Media",
        "stage": "negotiation",
        "value_usd": 44000,
        "competitor": "Gong",
        "calls": [
            {
                "role": "VP Sales",
                "days_ago": 9,
                "objections": ["competitor"],
                "transcript": "Elena (VP Sales): We are comparing you with Gong; their rep says your onboarding takes longer.",
            },
        ],
        "outcomes": [
            {"suggestion_id": "s-D14-1", "objection_type": "competitor", "tactic_id": "competitor_battlecard",
             "used": True, "result": "advanced",
             "note": "Battlecard shifted the discussion to onboarding speed and security posture"},
            {"suggestion_id": "s-D14-2", "objection_type": "competitor", "tactic_id": "roi_breakdown",
             "used": True, "result": "advanced",
             "note": "ROI comparison showed lower total cost over three years"},
        ],
    },
    {
        "deal_id": "D15",
        "company": "Copperfield Insurance",
        "stage": "closed_won",
        "value_usd": 96000,
        "competitor": None,
        "calls": [
            {
                "role": "CISO",
                "days_ago": 42,
                "objections": ["security"],
                "transcript": "Rita (CISO): Our regulator requires encryption at rest, audit logs and tenant isolation.",
            },
            {
                "role": "Head of Underwriting Ops",
                "days_ago": 40,
                "objections": ["security"],
                "transcript": "Tom (Underwriting Ops): The sandbox POC cleared our data-isolation questions.",
            },
        ],
        "outcomes": [
            {"suggestion_id": "s-D15-1", "objection_type": "security", "tactic_id": "soc2_case_study",
             "used": True, "result": "won",
             "note": "Security team signed off after the SOC 2 case study review"},
            {"suggestion_id": "s-D15-2", "objection_type": "security", "tactic_id": "sandbox_poc",
             "used": True, "result": "advanced",
             "note": "Sandbox POC cleared tenant-isolation questions"},
        ],
    },
    {
        "deal_id": "D16",
        "company": "Orion Pharma",
        "stage": "proposal",
        "value_usd": 110000,
        "competitor": None,
        "calls": [
            {
                "role": "VP Security",
                "days_ago": 12,
                "objections": ["security"],
                "transcript": "Diane (VP Security): A pharma vendor needs validated security controls; I will not sponsor this without a completed pen-test review.",
            },
        ],
        "outcomes": [
            {"suggestion_id": "s-D16-1", "objection_type": "security", "tactic_id": "exec_sponsor",
             "used": True, "result": "stalled",
             "note": "VP Security would not sponsor until a pen-test review was completed"},
            {"suggestion_id": "s-D16-2", "objection_type": "security", "tactic_id": "sandbox_poc",
             "used": False, "result": "lost",
             "note": "Rep never ran the POC; the security review stalled"},
        ],
    },
    {
        "deal_id": "D17",
        "company": "Beacon Education",
        "stage": "discovery",
        "value_usd": 19000,
        "competitor": None,
        "calls": [
            {
                "role": "Director of Admissions",
                "days_ago": 3,
                "objections": ["price", "integration"],
                "transcript": "Priya (Admissions): Price is tight for our budget, and our student portal needs a custom integration before we can use it.",
            },
        ],
        "outcomes": [
            {"suggestion_id": "s-D17-1", "objection_type": "price", "tactic_id": "pilot_offer",
             "used": True, "result": "advanced",
             "note": "Buyer accepted a 30-day pilot to prove value within the budget cycle"},
        ],
    },
    {
        "deal_id": "D18",
        "company": "Summit Foods",
        "stage": "closed_lost",
        "value_usd": 40000,
        "competitor": "Gong",
        "calls": [
            {
                "role": "VP Sales Operations",
                "days_ago": 35,
                "objections": ["competitor"],
                "transcript": "Marcus (VP Sales Ops): We picked Gong; it already integrates with our stack and came in cheaper.",
            },
        ],
        "outcomes": [
            {"suggestion_id": "s-D18-1", "objection_type": "competitor", "tactic_id": "competitor_battlecard",
             "used": True, "result": "lost",
             "note": "Buyer chose Gong for its existing CRM integration and lower price"},
            {"suggestion_id": "s-D18-2", "objection_type": "competitor", "tactic_id": "pilot_offer",
             "used": False, "result": "lost",
             "note": "Pilot was never proposed; competitor was selected first"},
        ],
    },
]


def _ts(now: datetime, days_ago: float) -> str:
    return (now - timedelta(days=days_ago)).isoformat(timespec="seconds")


def _seed_deal(conn, deal: dict, now: datetime) -> dict[str, int]:
    deal_id = deal["deal_id"]
    calls = deal["calls"]
    call_times = [_ts(now, call["days_ago"]) for call in calls]
    newest_call_time = call_times[-1]
    oldest_days = max(call["days_ago"] for call in calls)
    created_at = _ts(now, oldest_days + 14)

    db.upsert_deal(
        conn,
        deal_id=deal_id,
        company=deal["company"],
        stage=deal["stage"],
        value_usd=deal["value_usd"],
        last_contact_at=newest_call_time,
        competitor_mentioned=deal.get("competitor"),
        created_at=created_at,
    )

    call_ids: list[str] = []
    for number, (call, timestamp) in enumerate(zip(calls, call_times), start=1):
        call_id = f"{deal_id}-call-{number}"
        db.add_call(
            conn,
            call_id=call_id,
            deal_id=deal_id,
            call_number=number,
            transcript=call["transcript"],
            objections=call["objections"],
            timestamp=timestamp,
            synced=False,
            buyer_role=call["role"],
        )
        call_ids.append(call_id)

    latest_call_id = call_ids[-1]
    outcome_time = _ts(now, max(0.0, min(call["days_ago"] for call in calls) - 0.05))
    counts = {"suggestions": 0, "outcomes": 0}

    for item in deal.get("outcomes", []):
        tactic_id = item["tactic_id"]
        db.add_suggestion(
            conn,
            suggestion_id=item["suggestion_id"],
            deal_id=deal_id,
            objection_type=item["objection_type"],
            tactic_id=tactic_id,
            rebuttal=REBUTTALS[tactic_id],
            call_id=latest_call_id,
            timestamp=outcome_time,
            synced=False,
        )
        db.log_outcome(
            conn,
            suggestion_id=item["suggestion_id"],
            deal_id=deal_id,
            objection_type=item["objection_type"],
            tactic_id=tactic_id,
            used=item["used"],
            result=item["result"],
            note=item.get("note", ""),
            timestamp=outcome_time,
            synced=False,
        )
        counts["suggestions"] += 1
        counts["outcomes"] += 1

    for suggestion in deal.get("open_suggestions", []):
        tactic_id = suggestion["tactic_id"]
        db.add_suggestion(
            conn,
            suggestion_id=suggestion["suggestion_id"],
            deal_id=deal_id,
            objection_type=suggestion["objection_type"],
            tactic_id=tactic_id,
            rebuttal=REBUTTALS[tactic_id],
            call_id=latest_call_id,
            timestamp=newest_call_time,
            synced=False,
        )
        counts["suggestions"] += 1

    return counts


def seed_sqlite(
    reset: bool = True,
    progress=None,
    db_path: str | None = None,
) -> dict:
    """Populate SQLite only. The connection commits and closes on exit."""
    now = datetime.now(timezone.utc)
    db.init_db(db_path=db_path)
    counts = {"deals": 0, "calls": 0, "suggestions": 0, "outcomes": 0}
    with db.get_conn(db_path) as conn:
        if reset:
            db.clear_all(conn)

        for index, deal in enumerate(DEALS, start=1):
            item_counts = _seed_deal(conn, deal, now)
            counts["deals"] += 1
            counts["calls"] += len(deal["calls"])
            counts["suggestions"] += item_counts["suggestions"]
            counts["outcomes"] += item_counts["outcomes"]
            if progress:
                progress(
                    f"[sqlite] {index}/{len(DEALS)} {deal['deal_id']} "
                    f"{deal['company']}: {len(deal['calls'])} calls, "
                    f"{item_counts['outcomes']} outcomes"
                )
    return counts


def retain_to_hindsight(progress=None) -> dict:
    """Sync unsynced SQLite rows to Hindsight with progress printed per row."""
    return memory.sync_pending(progress=progress)


def seed(reset: bool = True, sync: bool = True, progress=None) -> dict:
    """Populate SQLite, then sync calls/outcomes to Hindsight."""
    seed_sqlite(reset=reset, progress=progress)
    sync_summary = retain_to_hindsight(progress=progress) if sync else {"skipped": True}

    now = datetime.now(timezone.utc)
    with db.get_conn() as conn:
        ranked = db.get_ranked_tactics(conn)
        risks = db.get_at_risk_deals(conn, now=now)
        summary = {
            "deals": len(db.list_deals(conn)),
            "calls": len(db.list_calls(conn)),
            "suggestions": len(db.list_suggestions(conn)),
            "outcomes": len(db.list_outcomes(conn)),
            "hindsight": sync_summary,
            "pending": db.count_unsynced(conn),
            "top_tactics": [
                {k: item[k] for k in ("tactic_id", "sample_label", "thin_evidence")}
                for item in ranked[:3]
            ],
            "at_risk_deals": len(risks),
        }
    return summary


if __name__ == "__main__":
    import json

    print(json.dumps(seed(progress=lambda m: print(m, flush=True)), indent=2))
