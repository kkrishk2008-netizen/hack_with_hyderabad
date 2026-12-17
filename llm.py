"""LLM helpers for the Deal Intelligence Agent.

Uses Groq with the openai/gpt-oss-120b model. Both endpoints are pure chat
completions: extraction returns JSON validated by Pydantic, and briefing is an
instruct-style chat completion.
"""

from __future__ import annotations

import json
import os
from typing import Any

from dotenv import load_dotenv
from groq import Groq
from pydantic import BaseModel, Field

load_dotenv()

GROQ_MODEL = "openai/gpt-oss-120b"
TIMEOUT_SECONDS = float(os.getenv("GROQ_TIMEOUT", "120"))

MAX_RETRIES = 1
VALID_OBJECTION_TYPES = (
    "price",
    "security",
    "integration",
    "timing",
    "competitor",
)


# ---------------------------------------------------------------------------
# Extraction schemas
# ---------------------------------------------------------------------------


class ExtractedObjection(BaseModel):
    objection_type: str = Field(
        ...,
        description="One of: price, security, integration, timing, competitor.",
    )
    buyer_phrasing: str = Field(
        ...,
        description="A short quote from the transcript that frames the objection.",
    )
    confidence: str = Field(
        ...,
        description="One of: high, medium, low.",
    )


class ExtractionResult(BaseModel):
    objections: list[ExtractedObjection] = Field(default_factory=list)
    transcript_summary: str = Field(
        "...",
        description="One or two sentences that describe the call and the buyer.",
    )


# ---------------------------------------------------------------------------
# Brief schemas
# ---------------------------------------------------------------------------


class BriefSection(BaseModel):
    objection_type: str
    tactic_id: str
    rebuttal: str
    why_it_matters: str
    sample_label: str
    thin_evidence: bool


class PreCallBrief(BaseModel):
    deal_id: str
    company: str
    deal_stage: str
    deal_value_usd: int
    next_call_focus: str
    objections: list[ExtractedObjection]
    transcript_summary: str
    rebuttals: list[BriefSection]
    evidence_used: list[str]
    memory_mode: str


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------


def _client() -> Groq:
    return Groq(api_key=os.environ["GROQ_API_KEY"], timeout=TIMEOUT_SECONDS)


def _chat_request(
    messages: list[dict[str, str]], *, max_tokens: int = 1024, **kwargs: Any
) -> str:
    client = _client()
    try:
        response = client.chat.completions.create(
            model=GROQ_MODEL,
            messages=messages,
            max_tokens=max_tokens,
            temperature=0.2,
            **kwargs,
        )
        text = (response.choices[0].message.content or "").strip()
        return text
    finally:
        try:
            client.close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Extraction
# ---------------------------------------------------------------------------


EXTRACTION_SYSTEM = (
    "You are a precise sales-intelligence extraction assistant. "
    "Return ONLY the JSON object requested. Do not add explanations, markdown "
    "fences, or prose outside the JSON. Never invent facts that are not in the "
    "transcript. If the transcript contains no objection, return an empty "
    "objections list and a short summary."
)


def extract_objections(transcript: str) -> tuple[bool, Any]:
    """Extract objections from a transcript as JSON, validated by Pydantic.

    Retries once on failure. Returns (True, ExtractionResult) on success, or
    (False, error_message) on failure.
    """
    user_content = (
        "Extract the sales objections from the following call transcript.\n\n"
        f"Transcript:\n\n{transcript}\n\n"
        "Return this JSON schema exactly, with no other text:\n"
        '{"objections": [{"objection_type": "price", "buyer_phrasing": "...", '
        '"confidence": "high"}], "transcript_summary": "..."}'
    )

    text = None
    last_error: str | None = None
    for attempt in range(1, MAX_RETRIES + 2):
        try:
            text = _chat_request(
                [
                    {"role": "system", "content": EXTRACTION_SYSTEM},
                    {"role": "user", "content": user_content},
                ]
            )
            if not text:
                raise ValueError("empty reply from model")
            parsed = json.loads(text)
            result = ExtractionResult.model_validate(parsed)
            return True, result
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            if attempt <= MAX_RETRIES:
                continue
            return False, last_error

    return False, last_error or "extraction failed"


# ---------------------------------------------------------------------------
# Brief
# ---------------------------------------------------------------------------

BRIEF_SYSTEM = (
    "You are a sales coach building a pre-call brief for a rep. "
    "Use only the facts provided. If a field is missing, say so plainly rather "
    "than inventing details. Keep the whole answer concise, factual, and ready "
    "for a rep to use on the next call."
)


def build_brief(
    deal: dict[str, Any],
    transcript: str,
    open_objections: list[dict[str, Any]],
    playbook: list[dict[str, Any]],
    objection_counts: dict[str, dict[str, Any]],
    memory_mode: str,
    evidence_used: list[str],
) -> tuple[bool, Any]:
    """Build a pre-call brief and return (True, PreCallBrief) or (False, error)."""
    objecting_types = [o["objection_type"] for o in open_objections]
    objection_lines: list[str] = []
    for obj in open_objections:
        obj_type = obj["objection_type"]
        tactic_id = obj["tactic_id"]
        rebuttal = obj.get("rebuttal", "")
        stats = objection_counts.get(tactic_id, {})
        sample_label = stats.get("sample_label", "0 of 0")
        thin = bool(stats.get("thin_evidence", False))
        objection_lines.append(
            f'- {obj_type} -> {tactic_id}: {rebuttal} (sample: {sample_label}, '
            f'thin evidence: {str(thin).lower()})'
        )

    deal_summary = (
        f"deal {deal['deal_id']} with {deal['company']}, "
        f"stage {deal['stage']}, value ${deal['value_usd']:,}."
    )

    user_content = (
        "Build a pre-call brief for the next call on this deal.\n\n"
        f"Deal: {deal_summary}\n\n"
        f"Latest transcript:\n\n{transcript}\n\n"
        "Open objections (from SQLite suggestions and playbook):\n"
        + "\n".join(objection_lines)
        + "\n\n"
        "Playbook outcomes (from Hindsight playbook-outcomes and SQLite ranking):\n"
    )

    for pb in playbook:
        user_content += (
            f"\n- {pb['tactic_id']}: {pb['sample_label']} "
            f"success rate {pb.get('success_rate') or 'unknown'}"
            + (f" - thin evidence" if pb.get("thin_evidence") else "")
        )

    user_content += (
        "\n\n"
        "Evidence used:\n"
        + ("\n".join(f"- {e}" for e in evidence_used) if evidence_used else "- none (memory off)")
        + "\n\n"
        "Memory mode: "
        + memory_mode
        + "\n\n"
        "Return this JSON exactly, with no other text:\n"
        '{'
        '"deal_id": "...", '
        '"company": "...", '
        '"deal_stage": "...", '
        '"deal_value_usd": 0, '
        '"next_call_focus": "...", '
        '"objections": [{"objection_type": "...", "buyer_phrasing": "...", "confidence": "high"}], '
        '"transcript_summary": "...", '
        '"rebuttals": [{"objection_type": "...", "tactic_id": "...", "rebuttal": "...", '
        '"why_it_matters": "...", "sample_label": "...", "thin_evidence": false}], '
        '"evidence_used": ["..."], '
        '"memory_mode": "..."'
        '}'
    )

    text: str | None = None
    last_error: str | None = None
    for attempt in range(1, MAX_RETRIES + 2):
        try:
            text = _chat_request(
                [
                    {"role": "system", "content": BRIEF_SYSTEM},
                    {"role": "user", "content": user_content},
                ],
                max_tokens=2048,
            )
            if not text:
                raise ValueError("empty reply from model")
            parsed = json.loads(text)
            brief = PreCallBrief.model_validate(parsed)
            for section in brief.rebuttals:
                stats = objection_counts.get(section.tactic_id, {})
                if stats:
                    section.sample_label = stats.get("sample_label", section.sample_label)
                    section.thin_evidence = bool(
                        stats.get("thin_evidence", section.thin_evidence)
                    )
            return True, brief
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            if attempt <= MAX_RETRIES:
                continue
            return False, last_error

    return False, last_error or "briefing failed"
