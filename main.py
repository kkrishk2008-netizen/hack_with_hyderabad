"""FastAPI app for the Deal Intelligence Agent.

Endpoints:
- GET  /                       web UI (index.html)
- POST /brief                  pre-call brief (memory on/off); saves new calls and suggestions
- POST /outcome                log outcome to SQLite + Hindsight, update ranking
- GET  /deals                  list deals
- GET  /deals/{id}/transcript  latest call transcript + open suggestions
- GET  /playbook               ranking + playbook-outcomes recall
- POST /ask                    Hindsight reflect on playbook-outcomes
- GET  /risks                  at-risk deals
- GET  /memory/{deal_id}       what SQLite and Hindsight remember about a deal
- GET  /stats                  small dashboard counts
- GET  /activity               recent SQLite calls and outcomes across all deals
- GET  /memory/search          search stored SQLite memories (calls + outcomes)
- POST /sync/retry             retain unsynced calls and outcomes to Hindsight

SQLite is written first. Each SQLite connection commits and closes before any
Hindsight or Groq network call. If Hindsight is unreachable, /brief (memory
on), /ask and /memory are labelled "no memory" and the SQLite parts still work.
"""

from __future__ import annotations

import datetime
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import db
import llm
import memory

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("deal_agent")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Create tables if the database is missing or new, so the server starts
    # cleanly on a fresh clone without running reset.py or seed.py first.
    db.init_db()
    logger.info("SQLite ready")
    yield


app = FastAPI(title="Deal Intelligence Agent", lifespan=lifespan)

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
if STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

ObjectionType = Literal["price", "security", "integration", "timing", "competitor"]
TacticId = Literal[
    "pilot_offer",
    "soc2_case_study",
    "roi_breakdown",
    "sandbox_poc",
    "exec_sponsor",
    "competitor_battlecard",
]
ResultType = Literal["advanced", "stalled", "won", "lost"]


@app.get("/")
def get_index() -> FileResponse:
    return FileResponse(BASE_DIR / "index.html")


# ---------------------------------------------------------------------------
# Request/response models
# ---------------------------------------------------------------------------


class BriefRequest(BaseModel):
    deal_id: str = Field(min_length=1)
    transcript: str = Field(min_length=1)
    memory_on: bool = False
    buyer_role: str = ""


class BriefResponse(BaseModel):
    brief: dict[str, Any] | None
    error: str | None = None
    memory_mode: str
    evidence_used: list[str]
    ranking: list[dict[str, Any]]
    playbook_recall: list[dict[str, Any]] | None
    deal_recall: list[dict[str, Any]] | None = None
    saved_call: dict[str, Any] | None = None
    no_memory: bool = False
    suggestions: list[dict[str, Any]] = Field(default_factory=list)


class OutcomeRequest(BaseModel):
    suggestion_id: str = Field(min_length=1)
    deal_id: str = Field(min_length=1)
    objection_type: ObjectionType
    tactic_id: TacticId
    used: bool
    result: ResultType
    note: str = ""


class OutcomeResponse(BaseModel):
    outcome: dict[str, Any] | None
    synced: bool
    ranking: list[dict[str, Any]]
    error: str | None = None


class AskRequest(BaseModel):
    query: str


class AskResponse(BaseModel):
    answer: str | None
    error: str | None = None
    no_memory: bool = False


class SyncRetryResponse(BaseModel):
    summary: dict[str, Any]


# ---------------------------------------------------------------------------
# Shared SQLite helpers
# ---------------------------------------------------------------------------


def _objection_counts(conn) -> dict[str, dict[str, Any]]:
    ranked = db.get_ranked_tactics(conn)
    return {
        item["tactic_id"]: {
            "wins": item["wins"],
            "total": item["total"],
            "success_rate": item["success_rate"],
            "sample_label": item["sample_label"],
            "thin_evidence": item["thin_evidence"],
            "failure_reasons": item["failure_reasons"],
        }
        for item in ranked
    }


def _ranking(conn, objection_type: str | None = None) -> list[dict[str, Any]]:
    return db.get_ranked_tactics(conn, objection_type)


def _log_recall(label: str, ok: bool, data: Any) -> None:
    if ok:
        logger.info("%s recall returned %d item(s)", label, len(data or []))
    else:
        logger.warning("%s recall failed: %s", label, data)


# ---------------------------------------------------------------------------
# POST /brief
# ---------------------------------------------------------------------------


@app.post("/brief", response_model=BriefResponse)
def post_brief(req: BriefRequest) -> BriefResponse:
    deal_id = req.deal_id.strip()
    transcript = req.transcript.strip()
    buyer_role = req.buyer_role.strip()
    if not deal_id:
        raise HTTPException(status_code=422, detail="deal_id must be non-empty")
    if not transcript:
        raise HTTPException(status_code=422, detail="transcript must be non-empty")

    with db.get_conn() as conn:
        deal = db.get_deal(conn, deal_id)
        if not deal:
            raise HTTPException(status_code=404, detail=f"deal {deal_id!r} not found")

        open_suggestions = db.list_open_suggestions(conn, deal_id)
        calls = db.list_calls(conn, deal_id)
        open_objections = [
            {
                "suggestion_id": s["suggestion_id"],
                "objection_type": s["objection_type"],
                "tactic_id": s["tactic_id"],
                "rebuttal": s.get("rebuttal", ""),
            }
            for s in open_suggestions
        ]

        ranking = _ranking(conn)
        objection_counts = _objection_counts(conn)
    # Connection is committed and closed before any memory/LLM network call.

    latest_call = calls[-1] if calls else None
    role = buyer_role or (latest_call or {}).get("buyer_role", "") or "Buyer"
    evidence_used: list[str] = []
    deal_recall: list[dict[str, Any]] | None = None
    playbook_recall: list[dict[str, Any]] | None = None
    no_memory = False
    memory_mode = "off"

    if req.memory_on:
        memory_mode = "on"
        deal_query = (
            f"{deal['company']} deal {deal_id}. Buyer role: {role}. "
            f"Past objections, outcomes and what the rep should try. "
            f"Latest call: {transcript[:500]}"
        )
        ok, data = memory.recall_deal_context(deal_id, deal_query, max_tokens=1024)
        _log_recall(f"deal-{deal_id}", ok, data)
        if not ok:
            no_memory = True
            evidence_used.append(f"hindsight deal recall failed: {data}")
        else:
            deal_recall = data
            for item in data:
                text = item.get("text", "").strip()
                if text:
                    evidence_used.append(text)
            evidence_used.append(
                f"recall: {len(data)} similar deal memory item(s) from Hindsight bank deal-{deal_id}"
            )

        playbook_query = (
            f"Tactics that worked or failed for objections like this call. "
            f"Buyer role: {role}. Call: {transcript[:500]}"
        )
        ok, data = memory.recall_playbook(playbook_query, max_tokens=1024)
        _log_recall("playbook-outcomes", ok, data)
        if not ok:
            no_memory = True
            evidence_used.append(f"hindsight playbook recall failed: {data}")
        else:
            playbook_recall = data
            evidence_used.append(
                f"recall: {len(data)} playbook outcome memory item(s) from Hindsight"
            )
            for item in data[:5]:
                text = item.get("text", "").strip()
                if text:
                    evidence_used.append(text)

        for item in ranking:
            rate = item.get("success_rate")
            evidence_used.append(
                f"sqlite ranking: {item['tactic_id']} {item['sample_label']}"
                + (f" ({round(rate * 100)}%)" if rate is not None else "")
            )

    brief: dict[str, Any] | None = None
    error: str | None = None

    success, brief_or_err = llm.build_brief(
        deal=deal,
        transcript=transcript,
        open_objections=open_objections,
        playbook=ranking,
        objection_counts=objection_counts,
        memory_mode=memory_mode,
        evidence_used=evidence_used,
    )
    if success:
        brief = brief_or_err.model_dump()
    else:
        error = brief_or_err
        brief = None
        logger.warning("brief failed for %s: %s", deal_id, error)

    saved_call: dict[str, Any] | None = None
    suggestions_out = open_objections
    if success and brief_or_err is not None:
        saved_call = _save_brief_call(
            deal=deal,
            transcript=transcript,
            buyer_role=buyer_role,
            latest_call=latest_call,
            brief=brief_or_err,
        )
        with db.get_conn() as conn:
            open_suggestions = db.list_open_suggestions(conn, deal_id)
        suggestions_out = [
            {
                "suggestion_id": s["suggestion_id"],
                "objection_type": s["objection_type"],
                "tactic_id": s["tactic_id"],
                "rebuttal": s.get("rebuttal", ""),
            }
            for s in open_suggestions
        ]

    return BriefResponse(
        brief=brief,
        error=error,
        memory_mode=memory_mode,
        evidence_used=evidence_used,
        ranking=ranking,
        playbook_recall=playbook_recall,
        deal_recall=deal_recall,
        saved_call=saved_call,
        no_memory=no_memory,
        suggestions=suggestions_out,
    )


def _save_brief_call(
    deal: dict[str, Any],
    transcript: str,
    buyer_role: str,
    latest_call: dict[str, Any] | None,
    brief: Any,
) -> dict[str, Any]:
    """Persist a new call (and its suggested rebuttals), then retain it.

    A call is saved only when the transcript differs from the latest saved
    call, so repeated demo clicks do not create duplicates. The call is always
    stored in SQLite first; Hindsight retain failure leaves synced = 0 for
    POST /sync/retry.
    """
    deal_id = deal["deal_id"]

    if latest_call and (latest_call.get("transcript") or "").strip() == transcript:
        return {
            "call_id": latest_call["call_id"],
            "call_number": latest_call["call_number"],
            "duplicate": True,
            "synced": bool(latest_call.get("synced")),
            "objections": latest_call.get("objections", []),
            "suggestions_created": 0,
        }

    objections: list[str] = []
    for item in getattr(brief, "objections", []) or []:
        value = getattr(item, "objection_type", "")
        if value in db.OBJECTION_TYPES and value not in objections:
            objections.append(value)

    created_ids: list[str] = []
    with db.get_conn() as conn:
        number = db.next_call_number(conn, deal_id)
        call_id = f"{deal_id}-call-{number}"
        db.add_call(
            conn,
            call_id=call_id,
            deal_id=deal_id,
            call_number=number,
            transcript=transcript,
            objections=objections,
            synced=False,
            buyer_role=buyer_role or (latest_call or {}).get("buyer_role", "") or "",
        )
        for index, section in enumerate(getattr(brief, "rebuttals", []) or [], start=1):
            objection_type = getattr(section, "objection_type", "")
            tactic_id = getattr(section, "tactic_id", "")
            if objection_type not in db.OBJECTION_TYPES:
                logger.warning("skip suggestion with bad objection %r", objection_type)
                continue
            if tactic_id not in db.TACTIC_IDS:
                logger.warning("skip suggestion with bad tactic %r", tactic_id)
                continue
            suggestion_id = f"s-{call_id}-{index}"
            db.add_suggestion(
                conn,
                suggestion_id=suggestion_id,
                deal_id=deal_id,
                objection_type=objection_type,
                tactic_id=tactic_id,
                rebuttal=getattr(section, "rebuttal", "") or "",
                call_id=call_id,
                synced=False,
            )
            created_ids.append(suggestion_id)
        call = db.get_call(conn, call_id)

    retained = False
    retain_error: str | None = None
    if call is not None:
        try:
            ok, data = memory.retain_call(call, deal)
        except Exception as exc:  # noqa: BLE001 - memory must never break brief
            ok, data = False, f"{type(exc).__name__}: {exc}"
        if ok:
            retained = True
            with db.get_conn() as conn:
                db.mark_synced(conn, "calls", call_id)
            logger.info("call %s saved and retained to Hindsight", call_id)
        else:
            retain_error = str(data)
            logger.warning("call %s saved; Hindsight retain failed: %s", call_id, data)

    saved: dict[str, Any] = {
        "call_id": call_id,
        "call_number": number,
        "duplicate": False,
        "synced": retained,
        "objections": objections,
        "suggestions_created": len(created_ids),
    }
    if retain_error:
        saved["retain_error"] = retain_error
    return saved


# ---------------------------------------------------------------------------
# POST /outcome
# ---------------------------------------------------------------------------


@app.post("/outcome", response_model=OutcomeResponse)
def post_outcome(req: OutcomeRequest) -> OutcomeResponse:
    with db.get_conn() as conn:
        deal = db.get_deal(conn, req.deal_id)
        if not deal:
            raise HTTPException(status_code=404, detail=f"deal {req.deal_id!r} not found")

        suggestion = db.get_suggestion(conn, req.suggestion_id)
        if not suggestion:
            raise HTTPException(
                status_code=404, detail=f"suggestion {req.suggestion_id!r} not found"
            )
        if suggestion["deal_id"] != req.deal_id:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"suggestion {req.suggestion_id!r} belongs to deal "
                    f"{suggestion['deal_id']!r}, not {req.deal_id!r}"
                ),
            )

        db.log_outcome(
            conn,
            suggestion_id=req.suggestion_id,
            deal_id=req.deal_id,
            objection_type=req.objection_type,
            tactic_id=req.tactic_id,
            used=req.used,
            result=req.result,
            note=req.note,
            synced=False,
        )

        outcome = db.get_outcome(conn, req.suggestion_id)
        if not outcome:
            raise HTTPException(status_code=500, detail="outcome not written to SQLite")

        call = (
            db.get_call(conn, suggestion["call_id"])
            if suggestion.get("call_id")
            else None
        )
        buyer_role = (call or {}).get("buyer_role", "") or ""
    # Write is committed and the connection is closed before the network call.

    synced = True
    error: str | None = None
    try:
        ok, data = memory.retain_outcome(
            outcome,
            suggestion=suggestion,
            deal=deal,
            buyer_role=buyer_role,
        )
        if not ok:
            synced = False
            error = f"hindsight retain failed: {data}"
            logger.warning("outcome %s saved; retain failed: %s", req.suggestion_id, data)
        else:
            with db.get_conn() as conn:
                db.mark_synced(conn, "outcomes", outcome["suggestion_id"])
            logger.info("outcome %s retained to Hindsight", req.suggestion_id)
    except Exception as exc:  # noqa: BLE001 - top level handler
        synced = False
        error = f"hindsight retain error: {exc}"
        logger.warning("outcome %s saved; retain error: %s", req.suggestion_id, exc)

    outcome["synced"] = synced
    with db.get_conn() as conn:
        ranking = _ranking(conn)
    return OutcomeResponse(
        outcome=outcome,
        synced=synced,
        ranking=ranking,
        error=error,
    )


# ---------------------------------------------------------------------------
# GET /deals
# ---------------------------------------------------------------------------


@app.get("/deals")
def get_deals() -> list[dict[str, Any]]:
    with db.get_conn() as conn:
        return db.list_deals(conn)


@app.get("/deals/{deal_id}/transcript")
def get_deal_transcript(deal_id: str) -> dict[str, Any]:
    with db.get_conn() as conn:
        deal = db.get_deal(conn, deal_id)
        if not deal:
            raise HTTPException(status_code=404, detail=f"deal {deal_id!r} not found")
        calls = db.list_calls(conn, deal_id)
        suggestions = db.list_open_suggestions(conn, deal_id)
    latest = calls[-1] if calls else None
    return {
        "deal_id": deal_id,
        "call_id": latest["call_id"] if latest else "",
        "call_number": latest["call_number"] if latest else 0,
        "transcript": latest["transcript"] if latest else "",
        "buyer_role": latest["buyer_role"] if latest else "",
        "suggestions": [
            {
                "suggestion_id": s["suggestion_id"],
                "deal_id": s["deal_id"],
                "objection_type": s["objection_type"],
                "tactic_id": s["tactic_id"],
                "rebuttal": s.get("rebuttal", ""),
            }
            for s in suggestions
        ],
    }


# ---------------------------------------------------------------------------
# GET /playbook
# ---------------------------------------------------------------------------


@app.get("/playbook")
def get_playbook(objection_type: str | None = None) -> dict[str, Any]:
    if objection_type is not None and objection_type not in db.OBJECTION_TYPES:
        raise HTTPException(
            status_code=422,
            detail=f"objection_type must be one of {db.OBJECTION_TYPES}",
        )

    with db.get_conn() as conn:
        ranking = _ranking(conn, objection_type)
    playbook_recall: list[dict[str, Any]] | None = None
    no_memory = False
    query = "summary of which tactics worked or failed by objection type"
    if objection_type:
        query = f"which tactics worked or failed on {objection_type} objections"

    try:
        ok, data = memory.recall_playbook(query, max_tokens=1024)
        if not ok:
            no_memory = True
            logger.warning("playbook recall failed: %s", data)
        else:
            playbook_recall = data
    except Exception as exc:  # noqa: BLE001
        no_memory = True
        logger.warning("playbook recall error: %s", exc)
        playbook_recall = None

    return {
        "ranking": ranking,
        "playbook_recall": playbook_recall,
        "no_memory": no_memory,
        "objection_type": objection_type,
    }


# ---------------------------------------------------------------------------
# POST /ask
# ---------------------------------------------------------------------------


@app.post("/ask", response_model=AskResponse)
def post_ask(req: AskRequest) -> AskResponse:
    query = req.query.strip()
    if not query:
        raise HTTPException(status_code=400, detail="query must be non-empty")

    answer: str | None = None
    error: str | None = None
    no_memory = False

    try:
        ok, data = memory.reflect_playbook(query, budget="low")
        if not ok:
            no_memory = True
            error = f"hindsight reflect failed: {data}"
            logger.warning("ask reflect failed: %s", data)
        else:
            answer = data.get("text", "")
    except Exception as exc:  # noqa: BLE001
        no_memory = True
        error = f"hindsight reflect error: {exc}"
        logger.warning("ask reflect error: %s", exc)

    return AskResponse(answer=answer, error=error, no_memory=no_memory)


# ---------------------------------------------------------------------------
# GET /risks
# ---------------------------------------------------------------------------


@app.get("/risks")
def get_risks() -> list[dict[str, Any]]:
    with db.get_conn() as conn:
        now = datetime.datetime.now(datetime.timezone.utc)
        return db.get_at_risk_deals(conn, now=now)


# ---------------------------------------------------------------------------
# GET /memory/search
# ---------------------------------------------------------------------------


@app.get("/memory/search")
def search_memory(q: str = "", limit: int = 20) -> list[dict[str, Any]]:
    """Search real stored memory rows (SQLite calls and outcomes)."""
    query = q.strip().lower()
    if not query:
        return []
    limit = max(1, min(limit, 100))
    with db.get_conn() as conn:
        deals = {d["deal_id"]: d for d in db.list_deals(conn)}
        calls = db.list_calls(conn)
        outcomes = db.list_outcomes(conn)

    results: list[dict[str, Any]] = []
    for c in calls:
        deal = deals.get(c["deal_id"], {})
        company = deal.get("company", c["deal_id"])
        objections = c.get("objections") or []
        haystack = " ".join(
            [
                c.get("transcript") or "",
                c.get("buyer_role") or "",
                " ".join(objections),
                company,
                c["deal_id"],
            ]
        ).lower()
        if query not in haystack:
            continue
        transcript = (c.get("transcript") or "").strip()
        pos = transcript.lower().find(query)
        start = max(0, pos - 60) if pos >= 0 else 0
        snippet = transcript[start : start + 220]
        if start > 0:
            snippet = "…" + snippet
        if start + 220 < len(transcript):
            snippet += "…"
        results.append(
            {
                "kind": "call",
                "deal_id": c["deal_id"],
                "company": company,
                "timestamp": c["timestamp"],
                "title": f"Call #{c['call_number']} · {c.get('buyer_role') or 'Buyer'}",
                "snippet": snippet or c.get("transcript", ""),
                "meta": "objections: " + (", ".join(objections) or "none"),
                "synced": c["synced"],
            }
        )
    for o in outcomes:
        deal = deals.get(o["deal_id"], {})
        company = deal.get("company", o["deal_id"])
        haystack = " ".join(
            [
                o.get("note") or "",
                o["objection_type"],
                o["tactic_id"],
                o["result"],
                company,
                o["deal_id"],
            ]
        ).lower()
        if query not in haystack:
            continue
        results.append(
            {
                "kind": "outcome",
                "deal_id": o["deal_id"],
                "company": company,
                "timestamp": o["timestamp"],
                "title": f"{o['tactic_id']} on {o['objection_type']} — {o['result']}",
                "snippet": (o.get("note") or "No note recorded."),
                "meta": f"used: {'yes' if o['used'] else 'no'} · suggestion {o['suggestion_id']}",
                "synced": o["synced"],
            }
        )
    results.sort(key=lambda r: (r["timestamp"], r["kind"]), reverse=True)
    return results[:limit]


# ---------------------------------------------------------------------------
# GET /memory/{deal_id}
# ---------------------------------------------------------------------------


@app.get("/memory/{deal_id}")
def get_deal_memory(deal_id: str) -> dict[str, Any]:
    """Show what the app remembers about a deal: SQLite rows + Hindsight recall."""
    with db.get_conn() as conn:
        deal = db.get_deal(conn, deal_id)
        if not deal:
            raise HTTPException(status_code=404, detail=f"deal {deal_id!r} not found")
        calls = db.list_calls(conn, deal_id)
        suggestions = db.list_suggestions(conn, deal_id)
        outcomes = db.list_outcomes(conn, deal_id)
        pending = sum(1 for c in calls if not c["synced"]) + sum(
            1 for o in outcomes if not o["synced"]
        )

    outcome_by_suggestion = {o["suggestion_id"]: o for o in outcomes}
    suggestions_out = []
    for s in suggestions:
        outcome = outcome_by_suggestion.get(s["suggestion_id"])
        suggestions_out.append(
            {
                "suggestion_id": s["suggestion_id"],
                "objection_type": s["objection_type"],
                "tactic_id": s["tactic_id"],
                "rebuttal": s.get("rebuttal", ""),
                "timestamp": s.get("timestamp", ""),
                "has_outcome": outcome is not None,
                "used": outcome["used"] if outcome else None,
                "result": outcome["result"] if outcome else None,
                "note": outcome["note"] if outcome else "",
                "synced": outcome["synced"] if outcome else False,
            }
        )

    objection_types: list[str] = []
    for s in suggestions:
        if s["objection_type"] not in objection_types:
            objection_types.append(s["objection_type"])

    deal_query = (
        f"Everything remembered about {deal['company']} deal {deal_id}: "
        "buyer roles, objections, suggested tactics, outcomes and reasons."
    )
    playbook_query = (
        f"Outcomes of tactics used on {', '.join(objection_types) or 'any'} objections"
    )
    deal_recall: list[dict[str, Any]] | None = None
    playbook_recall: list[dict[str, Any]] | None = None
    errors: list[str] = []
    try:
        ok, data = memory.recall_deal_context(deal_id, deal_query, max_tokens=1024)
        if ok:
            deal_recall = data
        else:
            errors.append(f"deal recall failed: {data}")
    except Exception as exc:  # noqa: BLE001
        errors.append(f"deal recall error: {exc}")

    try:
        ok, data = memory.recall_playbook(playbook_query, max_tokens=1024)
        if ok:
            playbook_recall = data
        else:
            errors.append(f"playbook recall failed: {data}")
    except Exception as exc:  # noqa: BLE001
        errors.append(f"playbook recall error: {exc}")

    return {
        "deal": deal,
        "calls": [
            {
                "call_id": c["call_id"],
                "call_number": c["call_number"],
                "buyer_role": c["buyer_role"],
                "timestamp": c["timestamp"],
                "transcript": c["transcript"],
                "objections": c["objections"],
                "synced": c["synced"],
            }
            for c in calls
        ],
        "suggestions": suggestions_out,
        "outcomes": outcomes,
        "pending_sync": pending,
        "deal_recall": deal_recall,
        "playbook_recall": playbook_recall,
        "no_memory": bool(errors),
        "errors": errors,
    }


# ---------------------------------------------------------------------------
# GET /stats
# ---------------------------------------------------------------------------


@app.get("/stats")
def get_stats() -> dict[str, Any]:
    with db.get_conn() as conn:
        stats = db.get_stats(conn)
        ranking = db.get_ranked_tactics(conn)
        now = datetime.datetime.now(datetime.timezone.utc)
        stats["at_risk"] = len(db.get_at_risk_deals(conn, now=now))
    top = ranking[0] if ranking else None
    stats["top_tactic"] = top["tactic_id"] if top else None
    stats["top_tactic_label"] = top["sample_label"] if top else None
    return stats


# ---------------------------------------------------------------------------
# GET /activity
# ---------------------------------------------------------------------------


@app.get("/activity")
def get_activity(limit: int = 20) -> list[dict[str, Any]]:
    """Recent calls and outcomes across all deals, from SQLite only."""
    limit = max(1, min(limit, 100))
    with db.get_conn() as conn:
        deals = {d["deal_id"]: d for d in db.list_deals(conn)}
        calls = db.list_calls(conn)
        outcomes = db.list_outcomes(conn)

    events: list[dict[str, Any]] = []
    for c in calls:
        deal = deals.get(c["deal_id"], {})
        company = deal.get("company", c["deal_id"])
        objections = c.get("objections") or []
        detail = f"{c.get('buyer_role') or 'Buyer'} call"
        if objections:
            detail += f" · objections: {', '.join(objections)}"
        events.append(
            {
                "kind": "call",
                "timestamp": c["timestamp"],
                "deal_id": c["deal_id"],
                "company": company,
                "title": f"Call #{c['call_number']} saved",
                "detail": detail,
                "synced": c["synced"],
            }
        )
    for o in outcomes:
        deal = deals.get(o["deal_id"], {})
        company = deal.get("company", o["deal_id"])
        detail = f"{o['objection_type']} objection · used: {'yes' if o['used'] else 'no'}"
        if o.get("note"):
            detail += f" · {o['note']}"
        events.append(
            {
                "kind": "outcome",
                "timestamp": o["timestamp"],
                "deal_id": o["deal_id"],
                "company": company,
                "tactic_id": o["tactic_id"],
                "result": o["result"],
                "title": f"Outcome logged: {o['tactic_id']} — {o['result']}",
                "detail": detail,
                "synced": o["synced"],
            }
        )
    events.sort(key=lambda e: (e["timestamp"], e["kind"]), reverse=True)
    return events[:limit]


# ---------------------------------------------------------------------------
# POST /sync/retry
# ---------------------------------------------------------------------------


@app.post("/sync/retry", response_model=SyncRetryResponse)
def post_sync_retry() -> SyncRetryResponse:
    summary = memory.sync_pending(progress=logger.info)
    if summary.get("ok"):
        logger.info("sync retry complete: %s", summary)
    else:
        logger.warning("sync retry incomplete: %s", summary)
    return SyncRetryResponse(summary=summary)


# ---------------------------------------------------------------------------
# run
# ---------------------------------------------------------------------------


def main() -> None:
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="info")


if __name__ == "__main__":
    main()
