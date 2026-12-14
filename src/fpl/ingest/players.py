"""element-summary/{id} → player_fixture, player_past_season; event/{gw}/live → player_gw_live."""

from __future__ import annotations

import sqlite3

from ..db import upsert


def ingest_element_summary(conn: sqlite3.Connection, season: str, player_id: int, summary: dict) -> int:
    n = upsert(
        conn,
        "player_fixture",
        (
            {
                **h,
                "season": season,
                "player_id": player_id,
                "fixture_id": h["fixture"],
                "gw": h.get("round"),
                "kickoff_utc": h.get("kickoff_time"),
            }
            for h in summary.get("history") or []
        ),
    )
    upsert(
        conn,
        "player_past_season",
        ({**h, "player_code": h["element_code"]} for h in summary.get("history_past") or []),
    )
    return n


def ingest_live(conn: sqlite3.Connection, season: str, gw: int, live: dict) -> int:
    return upsert(
        conn,
        "player_gw_live",
        (
            {
                **(el.get("stats") or {}),
                "season": season,
                "gw": gw,
                "player_id": el["id"],
                "explain": el.get("explain"),
            }
            for el in live.get("elements") or []
        ),
    )
