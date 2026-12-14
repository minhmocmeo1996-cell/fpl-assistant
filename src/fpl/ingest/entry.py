"""entry/{id}, history, picks, transfers → my_* tables."""

from __future__ import annotations

import sqlite3

from ..db import upsert

ENTRY_FIELDS = (
    "summary_overall_points summary_overall_rank summary_event_points summary_event_rank "
    "current_event last_deadline_bank last_deadline_value last_deadline_total_transfers"
).split()


def ingest_entry(conn: sqlite3.Connection, season: str, manager_id: int, entry: dict, snapshot_date: str) -> None:
    upsert(
        conn,
        "my_entry_daily",
        [{
            "season": season,
            "manager_id": manager_id,
            "snapshot_date": snapshot_date,
            "team_name": entry.get("name"),
            **{k: entry.get(k) for k in ENTRY_FIELDS},
        }],
    )


def ingest_history(conn: sqlite3.Connection, season: str, manager_id: int, history: dict) -> None:
    chips_by_gw = {c["event"]: c["name"] for c in history.get("chips") or []}
    # Giữ active_chip đã có từ picks nếu history không nói gì.
    existing = {
        r["gw"]: r["active_chip"]
        for r in conn.execute(
            "SELECT gw, active_chip FROM my_gw WHERE season = ? AND manager_id = ?", (season, manager_id)
        )
    }
    upsert(
        conn,
        "my_gw",
        (
            {
                **h,
                "season": season,
                "manager_id": manager_id,
                "gw": h["event"],
                "active_chip": chips_by_gw.get(h["event"]) or existing.get(h["event"]),
            }
            for h in history.get("current") or []
        ),
    )
    upsert(
        conn,
        "my_chips",
        (
            {"season": season, "manager_id": manager_id, "name": c["name"], "gw": c["event"], "played_at": c.get("time")}
            for c in history.get("chips") or []
        ),
    )
    upsert(
        conn,
        "my_past_seasons",
        ({**p, "manager_id": manager_id} for p in history.get("past") or []),
    )


def ingest_picks(conn: sqlite3.Connection, season: str, manager_id: int, gw: int, picks: dict) -> int:
    conn.execute("DELETE FROM my_picks WHERE season = ? AND manager_id = ? AND gw = ?", (season, manager_id, gw))
    n = upsert(
        conn,
        "my_picks",
        (
            {
                "season": season,
                "manager_id": manager_id,
                "gw": gw,
                "player_id": p["element"],
                "pick_position": p.get("position"),
                "multiplier": p.get("multiplier"),
                "is_captain": p.get("is_captain"),
                "is_vice_captain": p.get("is_vice_captain"),
            }
            for p in picks.get("picks") or []
        ),
    )
    if picks.get("active_chip"):
        conn.execute(
            "UPDATE my_gw SET active_chip = ? WHERE season = ? AND manager_id = ? AND gw = ?",
            (picks["active_chip"], season, manager_id, gw),
        )
    return n


def ingest_transfers(conn: sqlite3.Connection, season: str, manager_id: int, transfers: list[dict]) -> int:
    return upsert(
        conn,
        "my_transfers",
        ({**t, "season": season, "manager_id": manager_id, "gw": t.get("event")} for t in transfers),
    )
