"""Tests for the Deal Intelligence Agent.

SQLite tests use a temporary database. Hindsight and Groq are replaced with
fakes or monkeypatched functions, so the suite runs offline and makes no
network calls.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import db  # noqa: E402
import llm  # noqa: E402
import main  # noqa: E402
import memory  # noqa: E402
import seed  # noqa: E402

client = TestClient(main.app)


@pytest.fixture()
def seeded(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    monkeypatch.setenv("DEAL_DB_PATH", str(db_path))
    seed.seed_sqlite(reset=True, db_path=str(db_path))
    return db_path


def _brief(deal_id="D01", company="Meridian Bank", rebuttals=None, objections=None):
    rebuttals = rebuttals or [
        {
            "objection_type": "security",
            "tactic_id": "sandbox_poc",
            "rebuttal": "Run a sandbox POC with the security team.",
            "why_it_matters": "Clears isolation questions.",
            "sample_label": "2 of 3",
            "thin_evidence": False,
        }
    ]
    objections = objections or [
        {
            "objection_type": "security",
            "buyer_phrasing": "Security is the blocker.",
            "confidence": "high",
        }
    ]
    return llm.PreCallBrief(
        deal_id=deal_id,
        company=company,
        deal_stage="negotiation",
        deal_value_usd=85000,
        next_call_focus="Answer the security review.",
        objections=objections,
        transcript_summary="Buyer raised a security objection.",
        rebuttals=rebuttals,
        evidence_used=[],
        memory_mode="off",
    )


# --- deterministic ranking and risk rules ---------------------------------


def test_ranking_counts_only_used_outcomes_and_orders_by_rate(seeded):
    with db.get_conn() as conn:
        ranked = db.get_ranked_tactics(conn)
    by_id = {item["tactic_id"]: item for item in ranked}
    assert [item["tactic_id"] for item in ranked[:3]] == [
        "soc2_case_study",
        "pilot_offer",
        "sandbox_poc",
    ]
    assert by_id["soc2_case_study"]["sample_label"] == "3 of 3"
    assert by_id["pilot_offer"]["sample_label"] == "4 of 5"
    # s-D12-2 used=False must not count for exec_sponsor.
    assert by_id["exec_sponsor"]["total"] == 2
    assert by_id["exec_sponsor"]["wins"] == 1
    assert by_id["exec_sponsor"]["thin_evidence"] is True
    assert by_id["soc2_case_study"]["thin_evidence"] is False


def test_ranking_by_objection_type_filters_rows(seeded):
    with db.get_conn() as conn:
        ranked = db.get_ranked_tactics(conn, "security")
    by_id = {item["tactic_id"]: item for item in ranked}
    assert by_id["soc2_case_study"]["sample_label"] == "3 of 3"
    assert by_id["sandbox_poc"]["sample_label"] == "1 of 1"
    assert by_id["pilot_offer"]["total"] == 0
    with pytest.raises(ValueError):
        with db.get_conn() as conn:
            db.get_ranked_tactics(conn, "budget")


def test_unused_and_invalid_outcome_rules(seeded):
    with db.get_conn() as conn:
        before = {
            t["tactic_id"]: (t["total"], t["wins"]) for t in db.get_ranked_tactics(conn)
        }
        db.add_suggestion(
            conn,
            suggestion_id="s-test",
            deal_id="D01",
            objection_type="security",
            tactic_id="roi_breakdown",
        )
        db.log_outcome(
            conn,
            suggestion_id="s-test",
            deal_id="D01",
            objection_type="security",
            tactic_id="roi_breakdown",
            used=False,
            result="won",
            note="not used",
        )
        after = {
            t["tactic_id"]: (t["total"], t["wins"]) for t in db.get_ranked_tactics(conn)
        }
        assert after == before
        with pytest.raises(ValueError):
            db.log_outcome(
                conn,
                suggestion_id="s-bad",
                deal_id="D01",
                objection_type="security",
                tactic_id="pilot_offer",
                used=True,
                result="maybe",
            )


def test_at_risk_deals_follow_rules(seeded):
    with db.get_conn() as conn:
        import datetime

        risks = db.get_at_risk_deals(
            conn, now=datetime.datetime.now(datetime.timezone.utc)
        )
    by_id = {r["deal_id"]: r for r in risks}
    assert len(risks) == 9
    assert "D06" not in by_id and "D07" not in by_id  # closed stages excluded
    assert any("no contact for" in r for r in by_id["D04"]["reasons"])
    assert any("Clari" in r for r in by_id["D05"]["reasons"])
    assert any("integration" in r for r in by_id["D01"]["reasons"])
    assert any("security" in r for r in by_id["D01"]["reasons"])


def test_open_suggestions_exclude_logged_outcomes(seeded):
    with db.get_conn() as conn:
        open_ids = {s["suggestion_id"] for s in db.list_open_suggestions(conn, "D01")}
        assert open_ids == {"s-D01-open"}
        assert db.next_call_number(conn, "D01") == 3


# --- memory story builders and recall shaping ------------------------------


def test_story_builders_include_context():
    call = {
        "deal_id": "D01",
        "call_number": 2,
        "buyer_role": "CISO",
        "transcript": "Security is the blocker.",
        "objections": ["security"],
    }
    text = memory.build_call_story(call, {"company": "Meridian Bank"})
    assert "CISO" in text and "Meridian Bank" in text and "security" in text

    outcome = {
        "deal_id": "D01",
        "objection_type": "security",
        "tactic_id": "sandbox_poc",
        "used": True,
        "result": "advanced",
        "note": "POC cleared isolation questions",
    }
    text = memory.build_outcome_story(outcome, {"rebuttal": "Run a POC"}, None, "CISO")
    assert "used the sandbox_poc tactic" in text
    assert "Result: advanced" in text
    assert "POC cleared isolation questions" in text


class FakeRecall:
    def __init__(self, results):
        self.results = results


class FakeHindsight:
    def __init__(self, recall_results=None, retain_ok=True):
        self.recall_results = recall_results if recall_results is not None else []
        self.retain_ok = retain_ok
        self.retain_calls = []
        self.recall_calls = []
        self.closed = False

    def recall(self, bank_id, query, max_tokens=1024):
        self.recall_calls.append(bank_id)
        return FakeRecall(self.recall_results)

    def retain(self, **kwargs):
        self.retain_calls.append(kwargs)
        return SimpleNamespace(success=self.retain_ok)

    def close(self):
        self.closed = True


def test_recall_retries_when_empty_and_shapes_results(monkeypatch):
    item = SimpleNamespace(text="soc2 worked for the CISO", document_id="sugg-1")
    fake = FakeHindsight(recall_results=[item])
    monkeypatch.setattr(memory, "_make_client", lambda: (fake, None))
    ok, data = memory.recall("playbook-outcomes", "security", retry_delay=0)
    assert ok is True
    assert data == [{"text": "soc2 worked for the CISO", "document_id": "sugg-1"}]
    assert fake.closed is True


def test_memory_failure_returns_false(monkeypatch):
    monkeypatch.delenv("HINDSIGHT_URL", raising=False)
    monkeypatch.delenv("HINDSIGHT_API_KEY", raising=False)
    ok, data = memory.recall_playbook("anything")
    assert ok is False
    assert "missing HINDSIGHT_URL or HINDSIGHT_API_KEY" in str(data)


def test_sync_pending_retains_calls_and_outcomes_with_fake_client(seeded, monkeypatch):
    fake = FakeHindsight()
    monkeypatch.setattr(memory, "_make_client", lambda: (fake, None))
    summary = memory.sync_pending()
    assert summary["ok"] is True
    assert summary["pending"] == 0
    assert summary["calls_synced"] > 0
    assert summary["outcomes_synced"] > 0
    assert any(c["bank_id"] == "playbook-outcomes" for c in fake.retain_calls)
    assert any(c["bank_id"].startswith("deal-") for c in fake.retain_calls)
    with db.get_conn() as conn:
        assert db.count_unsynced(conn) == 0


# --- POST /brief -----------------------------------------------------------


def test_brief_offline_without_keys_returns_error_not_crash(seeded, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    res = client.post(
        "/brief",
        json={"deal_id": "D01", "transcript": "New call transcript", "memory_on": False},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["brief"] is None
    assert "GROQ_API_KEY" in (body["error"] or "")
    assert body["saved_call"] is None
    with db.get_conn() as conn:
        assert len(db.list_calls(conn, "D01")) == 2  # nothing saved on failure


def test_brief_saves_new_call_suggestions_and_dedupes(seeded, monkeypatch):
    monkeypatch.setattr(
        llm, "build_brief", lambda **kwargs: (True, _brief(company="Meridian Bank"))
    )
    monkeypatch.setattr(memory, "retain_call", lambda call, deal=None, client=None: (True, {}))

    res = client.post(
        "/brief",
        json={
            "deal_id": "D01",
            "transcript": "Daniel (CISO): We need the sandbox POC before approval.",
            "memory_on": False,
            "buyer_role": "CISO",
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["brief"]["deal_id"] == "D01"
    assert body["saved_call"]["call_number"] == 3
    assert body["saved_call"]["synced"] is True
    assert body["saved_call"]["objections"] == ["security"]
    assert body["saved_call"]["suggestions_created"] == 1
    assert any(s["suggestion_id"].startswith("s-D01-call-3-") for s in body["suggestions"])
    assert body["memory_mode"] == "off"
    assert body["deal_recall"] is None

    with db.get_conn() as conn:
        calls = db.list_calls(conn, "D01")
        assert len(calls) == 3
        assert calls[-1]["synced"] is True
        assert calls[-1]["objections"] == ["security"]

    # Same transcript again: no duplicate call or suggestion.
    res2 = client.post(
        "/brief",
        json={
            "deal_id": "D01",
            "transcript": "Daniel (CISO): We need the sandbox POC before approval.",
            "memory_on": False,
        },
    )
    body2 = res2.json()
    assert body2["saved_call"]["duplicate"] is True
    assert body2["saved_call"]["call_number"] == 3
    with db.get_conn() as conn:
        assert len(db.list_calls(conn, "D01")) == 3


def test_brief_retain_failure_leaves_call_pending(seeded, monkeypatch):
    monkeypatch.setattr(llm, "build_brief", lambda **kwargs: (True, _brief()))
    monkeypatch.setattr(
        memory, "retain_call", lambda call, deal=None, client=None: (False, "hindsight down")
    )
    res = client.post(
        "/brief",
        json={"deal_id": "D01", "transcript": "A brand new transcript", "memory_on": False},
    )
    body = res.json()
    assert body["saved_call"]["synced"] is False
    assert "hindsight down" in body["saved_call"]["retain_error"]
    with db.get_conn() as conn:
        assert db.list_calls(conn, "D01")[-1]["synced"] is False


def test_brief_memory_on_uses_transcript_in_recall_and_evidence(seeded, monkeypatch):
    queries = []
    memories = [{"text": "D10 CISO approved after SOC 2 review", "document_id": "D10-call-1"}]

    def fake_deal(deal_id, query, max_tokens=1024):
        queries.append(("deal", query))
        return True, memories

    def fake_playbook(query, max_tokens=1024):
        queries.append(("playbook", query))
        return True, [{"text": "sandbox_poc 2 of 2 on security", "document_id": "sugg-1"}]

    monkeypatch.setattr(memory, "recall_deal_context", fake_deal)
    monkeypatch.setattr(memory, "recall_playbook", fake_playbook)
    monkeypatch.setattr(memory, "retain_call", lambda call, deal=None, client=None: (True, {}))
    monkeypatch.setattr(llm, "build_brief", lambda **kwargs: (True, _brief()))

    transcript = "Daniel (CISO): Show me tenant isolation before the board review."
    res = client.post(
        "/brief",
        json={"deal_id": "D01", "transcript": transcript, "memory_on": True, "buyer_role": "CISO"},
    )
    body = res.json()
    assert body["no_memory"] is False
    assert body["memory_mode"] == "on"
    assert body["deal_recall"] == memories
    assert body["playbook_recall"][0]["document_id"] == "sugg-1"
    assert any("D10 CISO approved" in e for e in body["evidence_used"])
    assert any("sandbox_poc 2 of 2" in e for e in body["evidence_used"])
    assert any("sqlite ranking" in e for e in body["evidence_used"])
    # The recall query is built from the transcript and buyer role.
    deal_q = [q for kind, q in queries if kind == "deal"][0]
    play_q = [q for kind, q in queries if kind == "playbook"][0]
    assert "tenant isolation" in deal_q and "CISO" in deal_q
    assert "tenant isolation" in play_q


def test_brief_memory_failure_sets_no_memory_but_keeps_brief(seeded, monkeypatch):
    monkeypatch.setattr(
        memory, "recall_deal_context", lambda *a, **k: (False, "connection refused")
    )
    monkeypatch.setattr(memory, "recall_playbook", lambda *a, **k: (False, "timeout"))
    monkeypatch.setattr(memory, "retain_call", lambda call, deal=None, client=None: (True, {}))
    monkeypatch.setattr(llm, "build_brief", lambda **kwargs: (True, _brief()))

    res = client.post(
        "/brief",
        json={"deal_id": "D02", "transcript": "New D02 transcript", "memory_on": True},
    )
    body = res.json()
    assert res.status_code == 200
    assert body["no_memory"] is True
    assert body["brief"] is not None
    assert body["deal_recall"] is None
    assert any("failed" in e for e in body["evidence_used"])


def test_brief_validation(seeded):
    assert client.post("/brief", json={"deal_id": "D01", "transcript": " "}).status_code == 422
    assert client.post("/brief", json={"deal_id": "D01", "transcript": ""}).status_code == 422
    assert client.post("/brief", json={"deal_id": "X99", "transcript": "x"}).status_code == 404
    assert client.post("/brief", json={"deal_id": "D01"}).status_code == 422


# --- POST /outcome ---------------------------------------------------------


def test_outcome_success_updates_ranking(seeded, monkeypatch):
    monkeypatch.setattr(
        memory, "retain_outcome", lambda *a, **k: (True, {"document_id": "sugg-s-D01-open"})
    )
    res = client.post(
        "/outcome",
        json={
            "suggestion_id": "s-D01-open",
            "deal_id": "D01",
            "objection_type": "security",
            "tactic_id": "soc2_case_study",
            "used": True,
            "result": "lost",
            "note": "CISO asked for a sandbox POC instead",
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["synced"] is True
    assert body["outcome"]["result"] == "lost"
    assert body["ranking"][0]["tactic_id"] == "pilot_offer"
    soc2 = {t["tactic_id"]: t for t in body["ranking"]}["soc2_case_study"]
    assert soc2["sample_label"] == "3 of 4"
    assert any("CISO asked for a sandbox POC" in f for f in soc2["failure_reasons"])

    with db.get_conn() as conn:
        assert db.get_outcome(conn, "s-D01-open")["synced"] is True
        assert db.get_suggestion(conn, "s-D01-open")["synced"] is True
    # Logged suggestion is no longer open.
    open_ids = {s["suggestion_id"] for s in client.get("/deals/D01/transcript").json()["suggestions"]}
    assert "s-D01-open" not in open_ids


def test_outcome_retain_failure_then_sync_retry(seeded, monkeypatch):
    real_retain_outcome = memory.retain_outcome
    monkeypatch.setattr(
        memory, "retain_outcome", lambda *a, **k: (False, "hindsight unreachable")
    )
    res = client.post(
        "/outcome",
        json={
            "suggestion_id": "s-D01-open",
            "deal_id": "D01",
            "objection_type": "security",
            "tactic_id": "soc2_case_study",
            "used": True,
            "result": "advanced",
        },
    )
    body = res.json()
    assert body["synced"] is False
    assert "hindsight unreachable" in body["error"]
    with db.get_conn() as conn:
        assert db.get_outcome(conn, "s-D01-open")["synced"] is False

    monkeypatch.setattr(memory, "retain_outcome", real_retain_outcome)
    fake = FakeHindsight()
    monkeypatch.setattr(memory, "_make_client", lambda: (fake, None))
    sync = client.post("/sync/retry").json()["summary"]
    assert sync["ok"] is True
    assert sync["pending"] == 0
    assert sync["outcomes_synced"] >= 1
    with db.get_conn() as conn:
        assert db.get_outcome(conn, "s-D01-open")["synced"] is True


def test_outcome_validation(seeded, monkeypatch):
    monkeypatch.setattr(memory, "retain_outcome", lambda *a, **k: (True, {}))
    payload = {
        "suggestion_id": "s-missing",
        "deal_id": "D01",
        "objection_type": "security",
        "tactic_id": "pilot_offer",
        "used": True,
        "result": "advanced",
    }
    assert client.post("/outcome", json=payload).status_code == 404

    payload.update(suggestion_id="s-D02-open", deal_id="D01")
    assert client.post("/outcome", json=payload).status_code == 400

    payload.update(suggestion_id="s-D01-open", deal_id="D01", result="not-a-result")
    assert client.post("/outcome", json=payload).status_code == 422

    payload.update(result="advanced", tactic_id="unknown")
    assert client.post("/outcome", json=payload).status_code == 422

    payload.update(tactic_id="pilot_offer", deal_id="X99")
    assert client.post("/outcome", json=payload).status_code == 404


# --- memory inspector, playbook, ask, stats -------------------------------


def test_memory_endpoint_returns_sqlite_and_recalled_memories(seeded, monkeypatch):
    monkeypatch.setattr(
        memory,
        "recall_deal_context",
        lambda *a, **k: (
            True,
            [{"text": "Call #1 about integration", "document_id": "D01-call-1"}],
        ),
    )
    monkeypatch.setattr(
        memory,
        "recall_playbook",
        lambda *a, **k: (True, [{"text": "sandbox_poc worked", "document_id": "sugg-2"}]),
    )
    res = client.get("/memory/D01")
    assert res.status_code == 200
    body = res.json()
    assert body["deal"]["company"] == "Meridian Bank"
    assert len(body["calls"]) == 2
    assert body["no_memory"] is False
    assert body["deal_recall"][0]["document_id"] == "D01-call-1"
    assert body["playbook_recall"][0]["document_id"] == "sugg-2"
    assert client.get("/memory/X99").status_code == 404


def test_memory_endpoint_without_keys_reports_no_memory(seeded, monkeypatch):
    monkeypatch.delenv("HINDSIGHT_URL", raising=False)
    monkeypatch.delenv("HINDSIGHT_API_KEY", raising=False)
    res = client.get("/memory/D01")
    assert res.status_code == 200
    body = res.json()
    assert body["no_memory"] is True
    assert body["errors"]
    assert len(body["calls"]) == 2  # SQLite data still shown


def test_playbook_and_ask_fallback_without_keys(seeded, monkeypatch):
    monkeypatch.delenv("HINDSIGHT_URL", raising=False)
    monkeypatch.delenv("HINDSIGHT_API_KEY", raising=False)
    res = client.get("/playbook")
    assert res.status_code == 200
    body = res.json()
    assert body["no_memory"] is True
    assert body["ranking"][0]["tactic_id"] == "soc2_case_study"
    assert client.get("/playbook?objection_type=security").status_code == 200
    assert client.get("/playbook?objection_type=budget").status_code == 422

    ask = client.post("/ask", json={"query": "What works on security?"})
    assert ask.status_code == 200
    ask_body = ask.json()
    assert ask_body["no_memory"] is True
    assert ask_body["answer"] is None
    assert "reflect failed" in ask_body["error"]
    assert client.post("/ask", json={"query": "   "}).status_code == 400


def test_stats_and_bad_deal_id(seeded):
    stats = client.get("/stats").json()
    assert stats["deals"] == 18
    assert stats["calls"] == 23
    assert stats["outcomes"] == 23
    assert stats["at_risk"] == 9
    assert stats["top_tactic"] == "soc2_case_study"
    assert client.get("/deals/X99/transcript").status_code == 404
