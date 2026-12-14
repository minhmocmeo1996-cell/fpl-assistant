"""bootstrap-static → teams, players, gameweeks, chip_rules, player_daily."""

from __future__ import annotations

import sqlite3

from ..db import upsert

PLAYER_DAILY_FIELDS = (
    "now_cost cost_change_event cost_change_start selected_by_percent transfers_in_event "
    "transfers_out_event transfers_in transfers_out status chance_of_playing_this_round "
    "chance_of_playing_next_round news news_added form points_per_game ep_this ep_next "
    "total_points event_points minutes starts goals_scored assists clean_sheets goals_conceded "
    "saves bonus bps expected_goals expected_assists expected_goal_involvements "
    "expected_goals_conceded influence creativity threat ict_index defensive_contribution"
).split()


def season_from_bootstrap(boot: dict) -> str:
    """'2026-27' từ deadline GW1."""
    first = min(boot["events"], key=lambda e: e["id"])
    year = int(first["deadline_time"][:4])
    return f"{year}-{(year + 1) % 100:02d}"


def current_gw(boot: dict) -> int | None:
    cur = next((e for e in boot["events"] if e.get("is_current")), None)
    return cur["id"] if cur else None


def next_gw(boot: dict) -> int | None:
    nxt = next((e for e in boot["events"] if e.get("is_next")), None)
    return nxt["id"] if nxt else None


def ingest_bootstrap(conn: sqlite3.Connection, boot: dict, snapshot_date: str, captured_at: str) -> str:
    season = season_from_bootstrap(boot)
    if boot.get("total_players"):
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                     (f"total_players:{season}", str(boot["total_players"])))
    positions = {et["id"]: et["singular_name_short"] for et in boot["element_types"]}
    gw_now = current_gw(boot)

    upsert(conn, "teams", ({"season": season, "team_id": t["id"], **t} for t in boot["teams"]))

    upsert(
        conn,
        "players",
        (
            {
                "season": season,
                "player_id": p["id"],
                "code": p.get("code"),
                "web_name": p.get("web_name"),
                "first_name": p.get("first_name"),
                "second_name": p.get("second_name"),
                "team_id": p.get("team"),
                "element_type": p.get("element_type"),
                "position": positions.get(p.get("element_type")),
                "updated_at": captured_at,
            }
            for p in boot["elements"]
        ),
    )

    upsert(
        conn,
        "gameweeks",
        (
            {
                "season": season,
                "gw": e["id"],
                "name": e.get("name"),
                "deadline_utc": e.get("deadline_time"),
                "finished": e.get("finished"),
                "data_checked": e.get("data_checked"),
                "is_previous": e.get("is_previous"),
                "is_current": e.get("is_current"),
                "is_next": e.get("is_next"),
                "average_entry_score": e.get("average_entry_score"),
                "highest_score": e.get("highest_score"),
                "most_captained": e.get("most_captained"),
                "chip_plays": e.get("chip_plays"),
            }
            for e in boot["events"]
        ),
    )

    upsert(
        conn,
        "chip_rules",
        (
            {"season": season, "chip_id": c["id"], "name": c.get("name"),
             "start_event": c.get("start_event"), "stop_event": c.get("stop_event")}
            for c in boot.get("chips") or []
        ),
    )

    upsert(
        conn,
        "player_daily",
        (
            {
                "season": season,
                "snapshot_date": snapshot_date,
                "player_id": p["id"],
                "captured_at": captured_at,
                "gw_current": gw_now,
                **{k: p.get(k) for k in PLAYER_DAILY_FIELDS},
            }
            for p in boot["elements"]
        ),
    )
    return season
