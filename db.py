"""SQLite persistence and deterministic ranking for the Deal Intelligence Agent.

SQLite is the single source of truth for all counts, rankings and risk flags.
Hindsight is the memory layer; this module never counts memories from it.
"""

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Iterator

# Locked enums — never split free text into these categories.
OBJECTION_TYPES = ("price", "security", "integration", "timing", "competitor")
TACTIC_IDS = (
    "pilot_offer",
    "soc2_case_study",
    "roi_breakdown",
    "sandbox_poc",
    "exec_sponsor",
    "competitor_battlecard",
)
RESULTS = ("advanced", "stalled", "won", "lost")

SUCCESS_RESULTS = ("advanced", "won")
FAILURE_RESULTS = ("stalled", "lost")
THIN_EVIDENCE_THRESHOLD = 3
AT_RISK_DAYS = 14
CLOSED_STAGES = ("won", "lost", "closed_won", "closed_lost")

DEFAULT_DB_PATH = os.getenv("DEAL_DB_PATH", "deals.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS deals (
    deal_id TEXT PRIMARY KEY,
    company TEXT NOT NULL,
    stage TEXT NOT NULL,
    value_usd INTEGER NOT NULL DEFAULT 0,
    last_contact_at TEXT,
    competitor_mentioned TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS calls (
    call_id TEXT PRIMARY KEY,
    deal_id TEXT NOT NULL REFERENCES deals(deal_id) ON DELETE CASCADE,
    call_number INTEGER NOT NULL,
    transcript TEXT NOT NULL,
    buyer_role TEXT NOT NULL DEFAULT '',
    objections_json TEXT NOT NULL DEFAULT '[]',
    timestamp TEXT NOT NULL,
    synced INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS suggestions (
    suggestion_id TEXT PRIMARY KEY,
    deal_id TEXT NOT NULL REFERENCES deals(deal_id) ON DELETE CASCADE,
    call_id TEXT REFERENCES calls(call_id) ON DELETE SET NULL,
    objection_type TEXT NOT NULL,
    tactic_id TEXT NOT NULL,
    rebuttal TEXT NOT NULL DEFAULT '',
    timestamp TEXT NOT NULL,
    synced INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS outcomes (
    suggestion_id TEXT PRIMARY KEY,
    deal_id TEXT NOT NULL REFERENCES deals(deal_id) ON DELETE CASCADE,
    objection_type TEXT NOT NULL,
    tactic_id TEXT NOT NULL,
    used INTEGER NOT NULL DEFAULT 0 CHECK (used IN (0, 1)),
    result TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    timestamp TEXT NOT NULL,
    synced INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_calls_deal ON calls(deal_id);
CREATE INDEX IF NOT EXISTS idx_suggestions_deal ON suggestions(deal_id);
CREATE INDEX IF NOT EXISTS idx_outcomes_deal ON outcomes(deal_id);
CREATE INDEX IF NOT EXISTS idx_outcomes_tactic ON outcomes(tactic_id);
"""

SYNC_TABLES = ("calls", "outcomes")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_ts(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def connect(db_path: str | None = None) -> sqlite3.Connection:
    path = db_path or os.getenv("DEAL_DB_PATH", DEFAULT_DB_PATH)
    conn = sqlite3.connect(path, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def get_conn(db_path: str | None = None) -> Iterator[sqlite3.Connection]:
    conn = connect(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: str | None = None) -> None:
    with get_conn(db_path) as conn:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.executescript(SCHEMA)


def clear_all(conn: sqlite3.Connection) -> None:
    for table in ("outcomes", "suggestions", "calls", "deals"):
        conn.execute(f"DELETE FROM {table}")


def _validate_objection(objection_type: str) -> None:
    if objection_type not in OBJECTION_TYPES:
        raise ValueError(
            f"Invalid objection_type {objection_type!r}; expected one of {OBJECTION_TYPES}"
        )


def _validate_tactic(tactic_id: str) -> None:
    if tactic_id not in TACTIC_IDS:
        raise ValueError(f"Invalid tactic_id {tactic_id!r}; expected one of {TACTIC_IDS}")


def _validate_result(result: str) -> None:
    if result not in RESULTS:
        raise ValueError(f"Invalid result {result!r}; expected one of {RESULTS}")


# --- deals -----------------------------------------------------------------


def upsert_deal(
    conn: sqlite3.Connection,
    deal_id: str,
    company: str,
    stage: str,
    value_usd: int,
    last_contact_at: str | None = None,
    competitor_mentioned: str | None = None,
    created_at: str | None = None,
) -> None:
    now = created_at or utc_now_iso()
    conn.execute(
        """
        INSERT INTO deals (deal_id, company, stage, value_usd, last_contact_at,
                           competitor_mentioned, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(deal_id) DO UPDATE SET
            company = excluded.company,
            stage = excluded.stage,
            value_usd = excluded.value_usd,
            last_contact_at = excluded.last_contact_at,
            competitor_mentioned = excluded.competitor_mentioned
        """,
        (deal_id, company, stage, value_usd, last_contact_at, competitor_mentioned, now),
    )


def get_deal(conn: sqlite3.Connection, deal_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM deals WHERE deal_id = ?", (deal_id,)).fetchone()
    return dict(row) if row else None


def list_deals(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM deals ORDER BY created_at DESC, deal_id ASC"
    ).fetchall()
    return [dict(row) for row in rows]


def update_deal_contact(
    conn: sqlite3.Connection, deal_id: str, last_contact_at: str | None = None
) -> None:
    conn.execute(
        "UPDATE deals SET last_contact_at = ? WHERE deal_id = ?",
        (last_contact_at or utc_now_iso(), deal_id),
    )


def set_deal_stage(conn: sqlite3.Connection, deal_id: str, stage: str) -> None:
    conn.execute("UPDATE deals SET stage = ? WHERE deal_id = ?", (stage, deal_id))


def set_deal_competitor(
    conn: sqlite3.Connection, deal_id: str, competitor: str | None
) -> None:
    conn.execute(
        "UPDATE deals SET competitor_mentioned = ? WHERE deal_id = ?",
        (competitor, deal_id),
    )


# --- calls -----------------------------------------------------------------


def add_call(
    conn: sqlite3.Connection,
    call_id: str,
    deal_id: str,
    call_number: int,
    transcript: str,
    objections: list[str] | None = None,
    timestamp: str | None = None,
    synced: bool = False,
    buyer_role: str = "",
) -> str:
    objections = list(objections or [])
    for objection in objections:
        _validate_objection(objection)
    ts = timestamp or utc_now_iso()
    conn.execute(
        """
        INSERT INTO calls (call_id, deal_id, call_number, transcript, buyer_role,
                           objections_json, timestamp, synced)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(call_id) DO UPDATE SET
            deal_id = excluded.deal_id,
            call_number = excluded.call_number,
            transcript = excluded.transcript,
            buyer_role = excluded.buyer_role,
            objections_json = excluded.objections_json,
            timestamp = excluded.timestamp
        """,
        (call_id, deal_id, call_number, transcript, buyer_role,
         json.dumps(objections), ts, int(synced)),
    )
    update_deal_contact(conn, deal_id, ts)
    return call_id


def _call_dict(row: sqlite3.Row) -> dict:
    data = dict(row)
    data["objections"] = json.loads(data.pop("objections_json") or "[]")
    data["synced"] = bool(data["synced"])
    return data


def get_call(conn: sqlite3.Connection, call_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM calls WHERE call_id = ?", (call_id,)).fetchone()
    return _call_dict(row) if row else None


def next_call_number(conn: sqlite3.Connection, deal_id: str) -> int:
    row = conn.execute(
        "SELECT COALESCE(MAX(call_number), 0) FROM calls WHERE deal_id = ?",
        (deal_id,),
    ).fetchone()
    return int(row[0]) + 1


def list_calls(conn: sqlite3.Connection, deal_id: str | None = None) -> list[dict]:
    if deal_id is None:
        rows = conn.execute(
            "SELECT * FROM calls ORDER BY timestamp ASC, call_number ASC"
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM calls WHERE deal_id = ? ORDER BY call_number ASC, timestamp ASC",
            (deal_id,),
        ).fetchall()
    return [_call_dict(row) for row in rows]


# --- suggestions -----------------------------------------------------------


def add_suggestion(
    conn: sqlite3.Connection,
    suggestion_id: str,
    deal_id: str,
    objection_type: str,
    tactic_id: str,
    rebuttal: str = "",
    call_id: str | None = None,
    timestamp: str | None = None,
    synced: bool = False,
) -> str:
    _validate_objection(objection_type)
    _validate_tactic(tactic_id)
    conn.execute(
        """
        INSERT INTO suggestions (suggestion_id, deal_id, call_id, objection_type,
                                 tactic_id, rebuttal, timestamp, synced)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(suggestion_id) DO UPDATE SET
            deal_id = excluded.deal_id,
            call_id = excluded.call_id,
            objection_type = excluded.objection_type,
            tactic_id = excluded.tactic_id,
            rebuttal = excluded.rebuttal,
            timestamp = excluded.timestamp
        """,
        (suggestion_id, deal_id, call_id, objection_type, tactic_id, rebuttal,
         timestamp or utc_now_iso(), int(synced)),
    )
    return suggestion_id


def _suggestion_dict(row: sqlite3.Row) -> dict:
    data = dict(row)
    data["synced"] = bool(data["synced"])
    return data


def get_suggestion(conn: sqlite3.Connection, suggestion_id: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM suggestions WHERE suggestion_id = ?", (suggestion_id,)
    ).fetchone()
    return _suggestion_dict(row) if row else None


def list_suggestions(
    conn: sqlite3.Connection, deal_id: str | None = None
) -> list[dict]:
    if deal_id is None:
        rows = conn.execute(
            "SELECT * FROM suggestions ORDER BY timestamp ASC, suggestion_id ASC"
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM suggestions WHERE deal_id = ? ORDER BY timestamp ASC, suggestion_id ASC",
            (deal_id,),
        ).fetchall()
    return [_suggestion_dict(row) for row in rows]


def list_open_suggestions(
    conn: sqlite3.Connection, deal_id: str
) -> list[dict]:
    """Suggestions for a deal that do not have a logged outcome yet."""
    rows = conn.execute(
        """
        SELECT s.* FROM suggestions s
        LEFT JOIN outcomes o ON o.suggestion_id = s.suggestion_id
        WHERE s.deal_id = ? AND o.suggestion_id IS NULL
        ORDER BY s.timestamp ASC, s.suggestion_id ASC
        """,
        (deal_id,),
    ).fetchall()
    return [_suggestion_dict(row) for row in rows]


# --- outcomes --------------------------------------------------------------


def log_outcome(
    conn: sqlite3.Connection,
    suggestion_id: str,
    deal_id: str,
    objection_type: str,
    tactic_id: str,
    used: bool,
    result: str,
    note: str = "",
    timestamp: str | None = None,
    synced: bool = False,
) -> dict:
    """Insert or replace an outcome. Attribution is always gated by used."""
    _validate_objection(objection_type)
    _validate_tactic(tactic_id)
    _validate_result(result)
    if not isinstance(used, bool):
        raise ValueError("used must be a boolean")
    ts = timestamp or utc_now_iso()
    conn.execute(
        """
        INSERT INTO outcomes (suggestion_id, deal_id, objection_type, tactic_id,
                              used, result, note, timestamp, synced)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(suggestion_id) DO UPDATE SET
            deal_id = excluded.deal_id,
            objection_type = excluded.objection_type,
            tactic_id = excluded.tactic_id,
            used = excluded.used,
            result = excluded.result,
            note = excluded.note,
            timestamp = excluded.timestamp
        """,
        (suggestion_id, deal_id, objection_type, tactic_id, int(used), result,
         note, ts, int(synced)),
    )
    return get_outcome(conn, suggestion_id)  # type: ignore[return-value]


def _outcome_dict(row: sqlite3.Row) -> dict:
    data = dict(row)
    data["used"] = bool(data["used"])
    data["synced"] = bool(data["synced"])
    return data


def get_outcome(conn: sqlite3.Connection, suggestion_id: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM outcomes WHERE suggestion_id = ?", (suggestion_id,)
    ).fetchone()
    return _outcome_dict(row) if row else None


def list_outcomes(
    conn: sqlite3.Connection, deal_id: str | None = None
) -> list[dict]:
    if deal_id is None:
        rows = conn.execute(
            "SELECT * FROM outcomes ORDER BY timestamp ASC, suggestion_id ASC"
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM outcomes WHERE deal_id = ? ORDER BY timestamp ASC, suggestion_id ASC",
            (deal_id,),
        ).fetchall()
    return [_outcome_dict(row) for row in rows]


# --- deterministic ranking --------------------------------------------------


def get_ranked_tactics(
    conn: sqlite3.Connection, objection_type: str | None = None
) -> list[dict]:
    """Rank tactics from SQLite outcomes.

    Only outcomes with used = 1 are counted. A success is advanced or won.
    Every tactic is returned with "X of Y" sample label and a thin badge when
    Y < THIN_EVIDENCE_THRESHOLD.
    """
    if objection_type is not None:
        _validate_objection(objection_type)

    where = "WHERE used = 1"
    params: list[str] = []
    if objection_type is not None:
        where += " AND objection_type = ?"
        params.append(objection_type)

    rows = conn.execute(
        f"""
        SELECT tactic_id,
               SUM(CASE WHEN result IN ('advanced', 'won') THEN 1 ELSE 0 END) AS wins,
               COUNT(*) AS total
        FROM outcomes
        {where}
        GROUP BY tactic_id
        """,
        params,
    ).fetchall()
    stats = {row["tactic_id"]: (int(row["wins"]), int(row["total"])) for row in rows}

    failure_rows = conn.execute(
        f"""
        SELECT tactic_id, result, note
        FROM outcomes
        {where} AND result IN ('stalled', 'lost')
        ORDER BY timestamp ASC, suggestion_id ASC
        """,
        params,
    ).fetchall()
    failures: dict[str, list[str]] = {tid: [] for tid in TACTIC_IDS}
    for row in failure_rows:
        note = row["note"].strip()
        failures[row["tactic_id"]].append(
            f"{row['result']}: {note}" if note else row["result"]
        )

    ranked = []
    for index, tactic_id in enumerate(TACTIC_IDS):
        wins, total = stats.get(tactic_id, (0, 0))
        rate = round(wins / total, 4) if total else None
        ranked.append(
            {
                "tactic_id": tactic_id,
                "wins": wins,
                "total": total,
                "success_rate": rate,
                "sample_label": f"{wins} of {total}",
                "thin_evidence": total < THIN_EVIDENCE_THRESHOLD,
                "failure_reasons": failures[tactic_id],
                "_order": index,
            }
        )

    ranked.sort(
        key=lambda item: (
            item["success_rate"] is None,
            -(item["success_rate"] or 0.0),
            -item["total"],
            item["_order"],
        )
    )
    for item in ranked:
        item.pop("_order")
    return ranked


# --- deterministic at-risk rules -------------------------------------------

def _is_closed(stage: str) -> bool:
    return stage.strip().lower().replace(" ", "_") in CLOSED_STAGES


def get_at_risk_deals(
    conn: sqlite3.Connection, now: datetime | None = None
) -> list[dict]:
    """Flag active deals that need attention, with the reason(s) why."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)

    alerts: list[dict] = []
    for deal in list_deals(conn):
        if _is_closed(deal["stage"]):
            continue
        reasons: list[str] = []

        last_contact = deal["last_contact_at"] or deal["created_at"]
        try:
            days_since = (now - parse_ts(last_contact)).days
        except (TypeError, ValueError):
            days_since = None
        if days_since is not None and days_since > AT_RISK_DAYS:
            reasons.append(f"no contact for {days_since} days")

        objection_types: list[str] = []
        for call in list_calls(conn, deal["deal_id"]):
            for objection in call["objections"]:
                if objection not in objection_types:
                    objection_types.append(objection)
        for objection in objection_types:
            resolved = conn.execute(
                """
                SELECT 1 FROM outcomes
                WHERE deal_id = ? AND objection_type = ? AND used = 1
                  AND result IN ('advanced', 'won')
                LIMIT 1
                """,
                (deal["deal_id"], objection),
            ).fetchone()
            if not resolved:
                reasons.append(f"unresolved {objection} objection")

        competitor = (deal["competitor_mentioned"] or "").strip()
        if competitor:
            reasons.append(f"competitor mentioned: {competitor}")

        if reasons:
            alert = dict(deal)
            alert["reasons"] = reasons
            alerts.append(alert)

    alerts.sort(key=lambda item: item["deal_id"])
    return alerts


# --- sync helpers (SQLite-first, Hindsight retry) ---------------------------

def list_unsynced(conn: sqlite3.Connection, table: str) -> list[dict]:
    if table not in SYNC_TABLES:
        raise ValueError(f"table must be one of {SYNC_TABLES}")
    if table == "calls":
        rows = conn.execute(
            "SELECT * FROM calls WHERE synced = 0 ORDER BY timestamp ASC, call_id ASC"
        ).fetchall()
        return [_call_dict(row) for row in rows]
    rows = conn.execute(
        "SELECT * FROM outcomes WHERE synced = 0 ORDER BY timestamp ASC, suggestion_id ASC"
    ).fetchall()
    return [_outcome_dict(row) for row in rows]


def mark_synced(conn: sqlite3.Connection, table: str, row_id: str) -> None:
    if table not in SYNC_TABLES:
        raise ValueError(f"table must be one of {SYNC_TABLES}")
    key = "call_id" if table == "calls" else "suggestion_id"
    conn.execute(f"UPDATE {table} SET synced = 1 WHERE {key} = ?", (row_id,))
    if table == "outcomes":
        conn.execute(
            "UPDATE suggestions SET synced = 1 WHERE suggestion_id = ?", (row_id,)
        )


def count_unsynced(conn: sqlite3.Connection) -> int:
    return sum(
        conn.execute(f"SELECT COUNT(*) FROM {table} WHERE synced = 0").fetchone()[0]
        for table in SYNC_TABLES
    )


def get_stats(conn: sqlite3.Connection) -> dict[str, int]:
    """Small counts used by the dashboard and the memory inspector."""
    return {
        "deals": conn.execute("SELECT COUNT(*) FROM deals").fetchone()[0],
        "calls": conn.execute("SELECT COUNT(*) FROM calls").fetchone()[0],
        "suggestions": conn.execute("SELECT COUNT(*) FROM suggestions").fetchone()[0],
        "outcomes": conn.execute("SELECT COUNT(*) FROM outcomes").fetchone()[0],
        "synced_calls": conn.execute(
            "SELECT COUNT(*) FROM calls WHERE synced = 1"
        ).fetchone()[0],
        "synced_outcomes": conn.execute(
            "SELECT COUNT(*) FROM outcomes WHERE synced = 1"
        ).fetchone()[0],
        "pending_sync": count_unsynced(conn),
    }
