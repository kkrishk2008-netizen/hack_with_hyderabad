"""Hindsight memory wrapper for the Deal Intelligence Agent.

Every public function returns ``(ok, data_or_error)``. Hindsight is the memory
layer only: counts, rankings and risk flags always come from SQLite.
"""

import asyncio
import os
import time
from typing import Any

from dotenv import load_dotenv
from hindsight_client import Hindsight

import db

load_dotenv()

PLAYBOOK_BANK = "playbook-outcomes"
DEFAULT_TIMEOUT = 30.0


def deal_bank(deal_id: str) -> str:
    return f"deal-{deal_id}"


def _make_client() -> tuple[Hindsight | None, str | None]:
    base_url = os.getenv("HINDSIGHT_URL")
    api_key = os.getenv("HINDSIGHT_API_KEY")
    if not base_url or not api_key:
        return None, "missing HINDSIGHT_URL or HINDSIGHT_API_KEY"
    try:
        timeout = float(os.getenv("HINDSIGHT_TIMEOUT", str(DEFAULT_TIMEOUT)))
        return Hindsight(base_url=base_url, api_key=api_key, timeout=timeout), None
    except Exception as exc:  # pragma: no cover - defensive
        return None, f"{type(exc).__name__}: {exc}"


def _err(exc: Exception) -> str:
    return f"{type(exc).__name__}: {exc}"


def _close(client: Hindsight) -> None:
    try:
        client.close()
    except Exception:
        pass


# --- story builders --------------------------------------------------------


def build_call_story(call: dict[str, Any], deal: dict[str, Any] | None = None) -> str:
    company = (deal or {}).get("company") or call["deal_id"]
    role = call.get("buyer_role") or "Buyer"
    objections = ", ".join(call.get("objections") or []) or "none"
    return (
        f"Call #{call['call_number']} with {role} at {company} ({call['deal_id']}). "
        f"Transcript: {call['transcript'].strip()} "
        f"Objections raised: {objections}."
    )


def build_outcome_story(
    outcome: dict[str, Any],
    suggestion: dict[str, Any] | None = None,
    deal: dict[str, Any] | None = None,
    buyer_role: str = "",
) -> str:
    company = (deal or {}).get("company") or outcome["deal_id"]
    role = buyer_role or "Buyer"
    rebuttal = ((suggestion or {}).get("rebuttal") or "").strip()
    tactic = outcome["tactic_id"]
    if outcome["used"]:
        tactic_text = f"used the {tactic} tactic"
        if rebuttal:
            tactic_text += f" ({rebuttal})"
    else:
        tactic_text = f"did NOT use the {tactic} tactic"
        if rebuttal:
            tactic_text += f" (suggestion was: {rebuttal})"
    reason = (outcome.get("note") or "").strip() or "no reason recorded"
    return (
        f"{role} at {company} raised a {outcome['objection_type']} objection. "
        f"The rep {tactic_text}. Result: {outcome['result']}. Reason: {reason}."
    )


# --- retain ----------------------------------------------------------------


def retain_call(
    call: dict[str, Any],
    deal: dict[str, Any] | None = None,
    client: Hindsight | None = None,
) -> tuple[bool, Any]:
    owns_client = client is None
    if client is None:
        client, error = _make_client()
        if client is None:
            return False, error
    content = build_call_story(call, deal)
    document_id = f"{call['deal_id']}-call-{call['call_number']}"
    try:
        response = client.retain(
            bank_id=deal_bank(call["deal_id"]),
            content=content,
            timestamp=call["timestamp"],
            document_id=document_id,
        )
        if not getattr(response, "success", True):
            return False, f"retain returned success={getattr(response, 'success', None)}"
        return True, {"document_id": document_id, "bank_id": deal_bank(call["deal_id"])}
    except Exception as exc:
        return False, _err(exc)
    finally:
        if owns_client:
            _close(client)


def retain_outcome(
    outcome: dict[str, Any],
    suggestion: dict[str, Any] | None = None,
    deal: dict[str, Any] | None = None,
    buyer_role: str = "",
    client: Hindsight | None = None,
) -> tuple[bool, Any]:
    owns_client = client is None
    if client is None:
        client, error = _make_client()
        if client is None:
            return False, error
    content = build_outcome_story(outcome, suggestion, deal, buyer_role)
    document_id = f"sugg-{outcome['suggestion_id']}"
    try:
        response = client.retain(
            bank_id=PLAYBOOK_BANK,
            content=content,
            timestamp=outcome["timestamp"],
            document_id=document_id,
        )
        if not getattr(response, "success", True):
            return False, f"retain returned success={getattr(response, 'success', None)}"
        return True, {"document_id": document_id, "bank_id": PLAYBOOK_BANK}
    except Exception as exc:
        return False, _err(exc)
    finally:
        if owns_client:
            _close(client)


# --- recall / reflect ------------------------------------------------------


def _shape_results(response: Any) -> list[dict[str, str]]:
    shaped: list[dict[str, str]] = []
    for result in response.results or []:
        item = {"text": getattr(result, "text", "") or ""}
        document_id = getattr(result, "document_id", None)
        if document_id:
            item["document_id"] = str(document_id)
        shaped.append(item)
    return shaped


def recall(
    bank_id: str,
    query: str,
    max_tokens: int = 1024,
    attempts: int = 2,
    retry_delay: float = 0.8,
) -> tuple[bool, Any]:
    """Recall from a bank. Retries once when the result set is empty.

    Hindsight can return no results right after a fresh retain while the
    memory is still being indexed. One short retry hides that lag.
    """
    client, error = _make_client()
    if client is None:
        return False, error
    try:
        results: list[dict[str, str]] = []
        for attempt in range(1, max(1, attempts) + 1):
            response = client.recall(
                bank_id=bank_id, query=query, max_tokens=max_tokens
            )
            results = _shape_results(response)
            if results or attempt == attempts:
                break
            time.sleep(retry_delay)
        return True, results
    except Exception as exc:
        return False, _err(exc)
    finally:
        _close(client)


def recall_deal_context(
    deal_id: str, query: str, max_tokens: int = 1024
) -> tuple[bool, Any]:
    return recall(deal_bank(deal_id), query, max_tokens=max_tokens)


def recall_playbook(query: str, max_tokens: int = 1024) -> tuple[bool, Any]:
    return recall(PLAYBOOK_BANK, query, max_tokens=max_tokens)


def reflect_playbook(query: str, budget: str = "low") -> tuple[bool, Any]:
    client, error = _make_client()
    if client is None:
        return False, error
    try:
        response = client.reflect(bank_id=PLAYBOOK_BANK, query=query, budget=budget)
        return True, {"text": getattr(response, "text", "") or ""}
    except Exception as exc:
        return False, _err(exc)
    finally:
        _close(client)


# --- bank management (reset.py) --------------------------------------------


def _run_coroutine(coro):
    """Run a coroutine on the client's current loop without closing that loop.

    The SDK's sync wrappers reuse the current event loop; calling asyncio.run()
    here would close it and break subsequent sync calls on the same client.
    """
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    if loop.is_closed():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    return loop.run_until_complete(coro)


def _fetch_bank_ids(client: Hindsight) -> list[str]:
    """BanksApi.list_banks is async in hindsight-client 1.3.2."""
    bank_ids: list[str] = []
    offset = 0
    limit = 1000
    while True:
        response = _run_coroutine(client.banks.list_banks(limit=limit, offset=offset))
        items = list(response.banks or [])
        bank_ids.extend(item.bank_id for item in items)
        offset += len(items)
        total = response.total if response.total is not None else offset
        if not items or offset >= total:
            break
    return bank_ids


def list_banks() -> tuple[bool, Any]:
    client, error = _make_client()
    if client is None:
        return False, error
    try:
        return True, _fetch_bank_ids(client)
    except Exception as exc:
        return False, _err(exc)
    finally:
        _close(client)


def is_app_bank(bank_id: str) -> bool:
    return bank_id == PLAYBOOK_BANK or bank_id.startswith("deal-")


def delete_app_banks() -> tuple[bool, Any]:
    """Delete only this app's banks: playbook-outcomes and deal-*."""
    client, error = _make_client()
    if client is None:
        return False, {"error": error, "deleted": [], "failed": []}
    deleted: list[str] = []
    failed: list[dict[str, str]] = []
    try:
        for bank_id in _fetch_bank_ids(client):
            if not is_app_bank(bank_id):
                continue
            try:
                client.delete_bank(bank_id=bank_id)
                deleted.append(bank_id)
            except Exception as exc:
                failed.append({"bank_id": bank_id, "error": _err(exc)})
        return not failed, {"deleted": deleted, "failed": failed}
    except Exception as exc:
        return False, {"error": _err(exc), "deleted": deleted, "failed": failed}
    finally:
        _close(client)


# --- SQLite-first sync retry ----------------------------------------------


def _say(progress, message: str) -> None:
    if progress is not None:
        progress(message)


def sync_pending(progress=None) -> dict[str, Any]:
    """Retain unsynced calls and outcomes, flipping synced=1 only on success.

    Every SQLite read/write uses a short connection that commits and closes
    before any Hindsight call runs. Stops on the first Hindsight failure so
    rows stay synced=0 for a later retry instead of hammering an unreachable
    service.
    """
    with db.get_conn() as conn:
        calls = db.list_unsynced(conn, "calls")
        outcomes = db.list_unsynced(conn, "outcomes")
        deals = {d["deal_id"]: d for d in db.list_deals(conn)}
        suggestions = {s["suggestion_id"]: s for s in db.list_suggestions(conn)}
        calls_by_id = {c["call_id"]: c for c in db.list_calls(conn)}

    roles_by_deal: dict[str, str] = {}
    for call in calls_by_id.values():
        if call.get("buyer_role"):
            roles_by_deal[call["deal_id"]] = call["buyer_role"]

    summary: dict[str, Any] = {
        "ok": True,
        "calls_synced": 0,
        "outcomes_synced": 0,
        "failed": 0,
        "error": None,
        "pending": len(calls) + len(outcomes),
    }
    if not calls and not outcomes:
        return summary

    client, error = _make_client()
    if client is None:
        summary.update(ok=False, failed=len(calls) + len(outcomes), error=error)
        return summary

    try:
        for call in calls:
            _say(progress, f"[hindsight] retaining call {call['deal_id']} #{call['call_number']} ...")
            ok, data = retain_call(call, deals.get(call["deal_id"]), client=client)
            if not ok:
                summary.update(ok=False, failed=summary["failed"] + 1, error=data)
                break
            with db.get_conn() as conn:
                db.mark_synced(conn, "calls", call["call_id"])
            summary["calls_synced"] += 1
            _say(progress, f"[hindsight] retained call {call['deal_id']} #{call['call_number']}")

        if summary["ok"]:
            for outcome in outcomes:
                suggestion = suggestions.get(outcome["suggestion_id"])
                role = ""
                if suggestion and suggestion.get("call_id"):
                    role = (calls_by_id.get(suggestion["call_id"]) or {}).get("buyer_role", "")
                if not role:
                    role = roles_by_deal.get(outcome["deal_id"], "")
                _say(
                    progress,
                    f"[hindsight] retaining outcome {outcome['deal_id']} "
                    f"{outcome['tactic_id']} ({outcome['result']}) ...",
                )
                ok, data = retain_outcome(
                    outcome,
                    suggestion,
                    deals.get(outcome["deal_id"]),
                    role,
                    client=client,
                )
                if not ok:
                    summary.update(ok=False, failed=summary["failed"] + 1, error=data)
                    break
                with db.get_conn() as conn:
                    db.mark_synced(conn, "outcomes", outcome["suggestion_id"])
                summary["outcomes_synced"] += 1
                _say(
                    progress,
                    f"[hindsight] retained outcome {outcome['deal_id']} {outcome['tactic_id']}",
                )
    finally:
        _close(client)

    with db.get_conn() as conn:
        summary["pending"] = db.count_unsynced(conn)
    return summary
