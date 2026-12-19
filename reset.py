"""Reset the app: clear Hindsight banks, delete deals.db, create tables, seed SQLite.

Order:
1. Clear this app's Hindsight banks (only ``playbook-outcomes`` and ``deal-*``).
2. Delete the SQLite database file.
3. Create the tables.
4. Seed SQLite.
5. Retain the seeded rows to Hindsight.

Use ``--db-only`` to skip both Hindsight steps (fast SQLite-only test).
"""

from __future__ import annotations

import argparse
import json
import os
import time
from typing import Any

import db
import memory
import seed

DB_PATH = os.getenv("DEAL_DB_PATH", db.DEFAULT_DB_PATH)


def _log(message: str) -> None:
    print(message, flush=True)


def _delete_db(path: str) -> None:
    # Also remove SQLite WAL sidecar files left by journal_mode=WAL.
    for target in (path, path + "-wal", path + "-shm"):
        try:
            os.remove(target)
        except FileNotFoundError:
            pass
        except PermissionError:
            raise SystemExit(
                f"Cannot delete {target!r}: permission denied. "
                "Stop uvicorn first, then run reset again."
            ) from None


def reset(db_only: bool = False) -> dict[str, Any]:
    started = time.monotonic()

    # 1. Clear Hindsight banks (skipped with --db-only).
    if db_only:
        _log("[reset] --db-only: skipping Hindsight banks")
        banks_ok: bool = True
        bank_data: Any = {"skipped": True}
    else:
        _log("[reset] clearing Hindsight banks (playbook-outcomes, deal-*) ...")
        banks_ok, bank_data = memory.delete_app_banks()
        deleted = bank_data.get("deleted", []) if isinstance(bank_data, dict) else []
        _log(f"[reset] Hindsight banks cleared: ok={banks_ok} deleted={len(deleted)}")

    # 2. Delete the SQLite database file.
    _log(f"[reset] deleting {DB_PATH} ...")
    _delete_db(DB_PATH)

    # 3. Create the tables.
    _log("[reset] creating tables ...")
    db.init_db(db_path=DB_PATH)

    # 4. Seed SQLite (connection is committed and closed inside seed_sqlite).
    _log("[reset] seeding SQLite ...")
    seed.seed_sqlite(reset=True, progress=_log, db_path=DB_PATH)

    # 5. Retain to Hindsight (each item uses short SQLite connections).
    if db_only:
        sync_summary: dict[str, Any] = {"skipped": True, "reason": "--db-only"}
    else:
        _log("[reset] retaining to Hindsight ...")
        sync_summary = seed.retain_to_hindsight(progress=_log)

    with db.get_conn(DB_PATH) as conn:
        summary = {
            "deals": len(db.list_deals(conn)),
            "calls": len(db.list_calls(conn)),
            "suggestions": len(db.list_suggestions(conn)),
            "outcomes": len(db.list_outcomes(conn)),
            "hindsight": sync_summary,
            "pending": db.count_unsynced(conn),
            "top_tactics": [
                {k: item[k] for k in ("tactic_id", "sample_label", "thin_evidence")}
                for item in db.get_ranked_tactics(conn)[:3]
            ],
            "at_risk_deals": len(db.get_at_risk_deals(conn)),
        }

    elapsed = round(time.monotonic() - started, 2)
    _log(f"[reset] done in {elapsed}s")
    return {
        "sqlite_cleared": True,
        "banks_ok": banks_ok,
        "banks": bank_data,
        "seed": summary,
        "elapsed_seconds": elapsed,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Reset SQLite and Hindsight, then reseed.")
    parser.add_argument(
        "--db-only",
        action="store_true",
        help="Skip Hindsight: clear and seed SQLite only.",
    )
    args = parser.parse_args()
    print(json.dumps(reset(db_only=args.db_only), indent=2))


if __name__ == "__main__":
    main()
