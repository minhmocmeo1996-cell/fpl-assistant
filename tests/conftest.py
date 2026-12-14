"""Dữ liệu giả lập theo đúng cấu trúc FPL API (rút gọn) và FakeClient."""

from __future__ import annotations

import copy

import pytest

from fpl import db
from fpl.client import FplNotFoundError

MANAGER_ID = 999


def make_bootstrap(current: int = 2, finished_upto: int = 1) -> dict:
    events = []
    for gw in range(1, 4):
        events.append({
            "id": gw, "name": f"Gameweek {gw}", "deadline_time": f"2026-08-{14 + 7 * (gw - 1):02d}T17:30:00Z",
            "finished": gw <= finished_upto, "data_checked": gw <= finished_upto,
            "is_previous": gw == current - 1, "is_current": gw == current, "is_next": gw == current + 1,
            "average_entry_score": 50, "highest_score": 120, "most_captained": 1,
            "chip_plays": [{"chip_name": "bboost", "num_played": 1000}],
        })
    teams = [
        {"id": 1, "code": 3, "name": "Arsenal", "short_name": "ARS", "strength": 5,
         "strength_overall_home": 1300, "strength_overall_away": 1300, "strength_attack_home": 1300,
         "strength_attack_away": 1300, "strength_defence_home": 1300, "strength_defence_away": 1300, "pulse_id": 1},
        {"id": 2, "code": 7, "name": "Aston Villa", "short_name": "AVL", "strength": 3,
         "strength_overall_home": 1150, "strength_overall_away": 1150, "strength_attack_home": 1150,
         "strength_attack_away": 1150, "strength_defence_home": 1150, "strength_defence_away": 1150, "pulse_id": 2},
    ]
    def player(pid, team, et, name, cost):
        return {
            "id": pid, "code": 1000 + pid, "web_name": name, "first_name": "F", "second_name": name,
            "team": team, "element_type": et, "now_cost": cost, "cost_change_event": 0, "cost_change_start": 1,
            "selected_by_percent": "12.5", "transfers_in_event": 100, "transfers_out_event": 50,
            "transfers_in": 1000, "transfers_out": 500, "status": "a", "chance_of_playing_this_round": None,
            "chance_of_playing_next_round": None, "news": "", "news_added": None, "form": "5.0",
            "points_per_game": "4.5", "ep_this": "4.0", "ep_next": "5.1", "total_points": 30, "event_points": 6,
            "minutes": 180, "starts": 2, "goals_scored": 1, "assists": 1, "clean_sheets": 1, "goals_conceded": 1,
            "saves": 0, "bonus": 2, "bps": 40, "expected_goals": "0.85", "expected_assists": "0.40",
            "expected_goal_involvements": "1.25", "expected_goals_conceded": "1.10", "influence": "50.2",
            "creativity": "30.1", "threat": "40.0", "ict_index": "12.0", "defensive_contribution": 8,
            "some_new_field_fpl_added": "ignored",
        }
    return {
        "events": events,
        "teams": teams,
        "element_types": [
            {"id": 1, "singular_name_short": "GKP"}, {"id": 2, "singular_name_short": "DEF"},
            {"id": 3, "singular_name_short": "MID"}, {"id": 4, "singular_name_short": "FWD"},
        ],
        "elements": [player(1, 1, 3, "Saka", 100), player(2, 2, 4, "Watkins", 90), player(3, 1, 2, "Saliba", 60)],
        "chips": [
            {"id": 1, "name": "wildcard", "start_event": 2, "stop_event": 19},
            {"id": 2, "name": "wildcard", "start_event": 20, "stop_event": 38},
        ],
    }


FIXTURES = [
    {"id": 10, "event": 1, "kickoff_time": "2026-08-15T14:00:00Z", "team_h": 1, "team_a": 2,
     "team_h_difficulty": 3, "team_a_difficulty": 4, "team_h_score": 2, "team_a_score": 1,
     "started": True, "finished": True, "finished_provisional": True},
    {"id": 11, "event": 2, "kickoff_time": "2026-08-22T14:00:00Z", "team_h": 2, "team_a": 1,
     "team_h_difficulty": 4, "team_a_difficulty": 3, "team_h_score": None, "team_a_score": None,
     "started": False, "finished": False, "finished_provisional": False},
]


def hist(pid, fixture, gw, home, opp, xg, goals):
    return {"element": pid, "fixture": fixture, "round": gw, "opponent_team": opp, "was_home": home,
            "kickoff_time": "2026-08-15T14:00:00Z", "team_h_score": 2, "team_a_score": 1, "minutes": 90,
            "starts": 1, "total_points": 8, "goals_scored": goals, "assists": 0, "clean_sheets": 0,
            "goals_conceded": 1, "own_goals": 0, "penalties_saved": 0, "penalties_missed": 0, "yellow_cards": 0,
            "red_cards": 0, "saves": 0, "bonus": 2, "bps": 30, "influence": "30.0", "creativity": "10.0",
            "threat": "40.0", "ict_index": "8.0", "clearances_blocks_interceptions": 2, "recoveries": 3,
            "tackles": 1, "defensive_contribution": 6, "expected_goals": xg, "expected_assists": "0.10",
            "expected_goal_involvements": "0.5", "expected_goals_conceded": "1.0", "value": 100,
            "transfers_balance": 0, "selected": 1000, "transfers_in": 10, "transfers_out": 5}


SUMMARIES = {
    1: {"history": [hist(1, 10, 1, True, 2, "0.90", 1)],
        "history_past": [{"season_name": "2025/26", "element_code": 1001, "start_cost": 100, "end_cost": 101,
                          "total_points": 200, "minutes": 3000, "expected_goals": "10.5"}],
        "fixtures": []},
    2: {"history": [hist(2, 10, 1, False, 1, "0.70", 1)], "history_past": [], "fixtures": []},
    3: {"history": [hist(3, 10, 1, True, 2, "0.30", 1)], "history_past": [], "fixtures": []},
}


class FakeClient:
    def __init__(self, boot: dict | None = None):
        self.boot = boot or make_bootstrap()
        self.calls: list[str] = []
        self.request_count = 0

    def _hit(self, name):
        self.calls.append(name)
        self.request_count += 1

    def bootstrap(self):
        self._hit("bootstrap")
        return copy.deepcopy(self.boot)

    def fixtures(self):
        self._hit("fixtures")
        return copy.deepcopy(FIXTURES)

    def element_summary(self, pid):
        self._hit(f"summary:{pid}")
        if pid not in SUMMARIES:
            raise FplNotFoundError(str(pid))
        return copy.deepcopy(SUMMARIES[pid])

    def event_live(self, gw):
        self._hit(f"live:{gw}")
        return {"elements": [
            {"id": 1, "stats": {"total_points": 8, "minutes": 90, "bonus": 2, "bps": 30, "expected_goals": "0.90",
                                "expected_assists": "0.10", "defensive_contribution": 6, "in_dreamteam": True},
             "explain": [{"fixture": 10, "stats": [{"identifier": "goals_scored", "points": 5, "value": 1}]}]},
        ]}

    def entry(self, mid):
        self._hit("entry")
        return {"id": mid, "name": "Minhmy", "summary_overall_points": 802, "summary_overall_rank": 12345,
                "summary_event_points": 60, "summary_event_rank": 1000, "current_event": 2,
                "last_deadline_bank": 5, "last_deadline_value": 1012, "last_deadline_total_transfers": 7}

    def entry_history(self, mid):
        self._hit("history")
        return {"current": [
                    {"event": 1, "points": 70, "total_points": 70, "rank": 100, "overall_rank": 100, "bank": 5,
                     "value": 1000, "event_transfers": 0, "event_transfers_cost": 0, "points_on_bench": 4},
                    {"event": 2, "points": 60, "total_points": 130, "rank": 200, "overall_rank": 150, "bank": 5,
                     "value": 1012, "event_transfers": 1, "event_transfers_cost": 0, "points_on_bench": 2}],
                "past": [{"season_name": "2025/26", "total_points": 2300, "rank": 50000}],
                "chips": [{"name": "wildcard", "time": "2026-08-20T10:00:00Z", "event": 2}]}

    def entry_picks(self, mid, gw):
        self._hit(f"picks:{gw}")
        return {"active_chip": "wildcard" if gw == 2 else None,
                "picks": [{"element": 1, "position": 1, "multiplier": 2, "is_captain": True, "is_vice_captain": False},
                          {"element": 2, "position": 2, "multiplier": 1, "is_captain": False, "is_vice_captain": True}]}

    def entry_transfers(self, mid):
        self._hit("transfers")
        return [{"element_in": 2, "element_in_cost": 90, "element_out": 3, "element_out_cost": 60,
                 "entry": mid, "event": 2, "time": "2026-08-21T09:00:00Z"}]


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    yield c
    c.close()
