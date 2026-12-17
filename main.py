"""FastAPI app for the Deal Intelligence Agent.

Endpoints:
- GET  /                web UI (index.html)
- POST /brief            pre-call brief (memory on/off)
- POST /outcome          log outcome to SQLite + Hindsight, update ranking
- GET  /deals            list deals
- GET  /deals/{id}/transcript  latest call transcript + suggestions
- GET  /playbook         ranking + playbook-outcomes context
- POST /ask              Hindsight reflect on playbook-outcomes
- GET  /risks            at-risk deals

If Hindsight is unreachable, /brief (memory on) and /ask are labelled
"no memory" and still return the SQLite-only parts of the answer.
"""

from __future__ import annotations

import datetime
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

import db
import llm
import memory
import prompts

load_dotenv()

app = FastAPI(title="Deal Intelligence Agent")

BASE_DIR = Path(__file__).resolve().parent


@app.get("/")
def get_index() -> FileResponse:
    return FileResponse(BASE_DIR / "index.html")


# ---------------------------------------------------------------------------
# Request/response models
# ---------------------------------------------------------------------------


class BriefRequest(BaseModel):
    deal_id: str
    transcript: str
    memory_on: bool = False
    buyer_role: str = ""


class BriefResponse(BaseModel):
    brief: dict[str, Any] | None
    error: str | None = None
    memory_mode: str
    evidence_used: list[str]
    ranking: list[dict[str, Any]]
    playbook_recall: list[dict[str, Any]] | None
    no_memory: bool = False
    suggestions: list[dict[str, Any]] = Field(default_factory=list)


class OutcomeRequest(BaseModel):
    suggestion_id: str
    deal_id: str
    objection_type: str
    tactic_id: str
    used: bool
    result: str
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


def _closed(stage: str) -> bool:
    return stage.strip().lower().replace(" ", "_") in db.CLOSED_STAGES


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


# ---------------------------------------------------------------------------
# POST /brief
# ---------------------------------------------------------------------------


@app.post("/brief", response_model=BriefResponse)
def post_brief(req: BriefRequest) -> BriefResponse:
    with db.get_conn() as conn:
        deal = db.get_deal(conn, req.deal_id)
        if not deal:
            raise HTTPException(status_code=404, detail=f"deal {req.deal_id!r} not found")

        open_suggestions = db.list_suggestions(conn, req.deal_id)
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

    evidence_used: list[str] = []
    playbook_recall: list[dict[str, Any]] | None = None
    no_memory = False
    memory_mode = "off"

    if req.memory_on:
        memory_mode = "on"
        ok, data = memory.recall_deal_context(
            req.deal_id,
            "similar security objections and how they were resolved or not",
            max_tokens=1024,
        )
        if not ok:
            no_memory = True
            evidence_used.append(f"hindsight recall failed: {data}")
        else:
            deal_context = data
            for item in deal_context:
                evidence_used.append(item.get("text", "").strip())
            evidence_used.append("recall: similar deal memories from SQLite + Hindsight")
            playbook_recall = deal_context

        ok, data = memory.recall_playbook(
            "what tactics worked or failed on similar objections",
            max_tokens=1024,
        )
        if not ok:
            no_memory = True
            evidence_used.append(f"hindsight playbook recall failed: {data}")
        else:
            playbook_items = data
            evidence_used.append("recall: playbook-outcomes from Hindsight")
            for item in playbook_items[:5]:
                text = item.get("text", "").strip()
                if text:
                    evidence_used.append(text)
            if not playbook_recall:
                playbook_recall = playbook_items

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
        transcript=req.transcript,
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

    return BriefResponse(
        brief=brief,
        error=error,
        memory_mode=memory_mode,
        evidence_used=evidence_used,
        ranking=ranking,
        playbook_recall=playbook_recall,
        no_memory=no_memory,
        suggestions=open_objections,
    )


# ---------------------------------------------------------------------------
# POST /outcome
# ---------------------------------------------------------------------------


@app.post("/outcome", response_model=OutcomeResponse)
def post_outcome(req: OutcomeRequest) -> OutcomeResponse:
    with db.get_conn() as conn:
        deal = db.get_deal(conn, req.deal_id)
        if not deal:
            raise HTTPException(status_code=404, detail=f"deal {req.deal_id!r} not found")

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

        suggestion = db.get_suggestion(conn, req.suggestion_id)
        call = (
            db.get_call(conn, suggestion["call_id"])
            if suggestion and suggestion.get("call_id")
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
        else:
            with db.get_conn() as conn:
                db.mark_synced(conn, "outcomes", outcome["suggestion_id"])
    except Exception as exc:  # noqa: BLE001 - top level handler
        synced = False
        error = f"hindsight retain error: {exc}"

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
        suggestions = db.list_suggestions(conn, deal_id)
    latest = calls[-1] if calls else None
    return {
        "deal_id": deal_id,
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
def get_playbook() -> dict[str, Any]:
    with db.get_conn() as conn:
        ranking = _ranking(conn)
    playbook_recall: list[dict[str, Any]] | None = None
    no_memory = False

    try:
        ok, data = memory.recall_playbook(
            "summary of which tactics worked or failed by objection type",
            max_tokens=1024,
        )
        if not ok:
            no_memory = True
            playbook_recall = None
        else:
            playbook_recall = data
    except Exception as exc:  # noqa: BLE001
        no_memory = True
        playbook_recall = None

    return {
        "ranking": ranking,
        "playbook_recall": playbook_recall,
        "no_memory": no_memory,
    }


# ---------------------------------------------------------------------------
# POST /ask
# ---------------------------------------------------------------------------


@app.post("/ask", response_model=AskResponse)
def post_ask(req: AskRequest) -> AskResponse:
    if not req.query.strip():
        raise HTTPException(status_code=400, detail="query must be non-empty")

    answer: str | None = None
    error: str | None = None
    no_memory = False

    try:
        ok, data = memory.reflect_playbook(req.query, budget="low")
        if not ok:
            no_memory = True
            error = f"hindsight reflect failed: {data}"
        else:
            answer = data.get("text", "")
    except Exception as exc:  # noqa: BLE001
        no_memory = True
        error = f"hindsight reflect error: {exc}"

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
# POST /sync/retry
# ---------------------------------------------------------------------------


@app.post("/sync/retry", response_model=SyncRetryResponse)
def post_sync_retry() -> SyncRetryResponse:
    return SyncRetryResponse(summary=memory.sync_pending(progress=print))


# ---------------------------------------------------------------------------
# run
# ---------------------------------------------------------------------------


def main() -> None:
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="info")


if __name__ == "__main__":
    main()
