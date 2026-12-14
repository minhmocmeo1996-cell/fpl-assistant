"""fixtures → fixtures."""

from __future__ import annotations

import sqlite3

from ..db import upsert


def ingest_fixtures(conn: sqlite3.Connection, season: str, fixtures: list[dict], captured_at: str) -> int:
    return upsert(
        conn,
        "fixtures",
        (
            {
                "season": season,
                "fixture_id": f["id"],
                "gw": f.get("event"),
                "kickoff_utc": f.get("kickoff_time"),
                "team_h": f.get("team_h"),
                "team_a": f.get("team_a"),
                "team_h_difficulty": f.get("team_h_difficulty"),
                "team_a_difficulty": f.get("team_a_difficulty"),
                "team_h_score": f.get("team_h_score"),
                "team_a_score": f.get("team_a_score"),
                "started": f.get("started"),
                "finished": f.get("finished"),
                "finished_provisional": f.get("finished_provisional"),
                "updated_at": captured_at,
            }
            for f in fixtures
        ),
    )
