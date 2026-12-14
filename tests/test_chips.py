"""Kế hoạch chip: lịch tối ưu, chip hết hạn luôn được xếp, chip còn hạn chỉ dùng khi đủ ngưỡng."""

import pandas as pd

from fpl.optimizer import advise
from fpl.squad import Squad

GWS = [16, 17, 18, 19, 20]
W = [1.0, 0.9, 0.8, 0.7, 0.6]
RULES = [
    {"name": "wildcard", "start_event": 2, "stop_event": 19},
    {"name": "freehit", "start_event": 2, "stop_event": 19},
    {"name": "bboost", "start_event": 1, "stop_event": 19},
    {"name": "3xc", "start_event": 1, "stop_event": 19},
    {"name": "wildcard", "start_event": 20, "stop_event": 38},
    {"name": "bboost", "start_event": 20, "stop_event": 38},
]
CFG = {"hit_threshold": 6, "roll_threshold": 1.5, "max_free_transfers": 5, "candidates_per_position": 6,
       "chip_thresholds": {"bboost": 10, "3xc": 9, "freehit": 12, "wildcard": 15}}


def build(blank_gw19_for_squad: bool = False):
    """15 cầu thủ trong đội (xP 2/GW) + 15 cầu thủ ngoài đội tốt hơn (xP 5/GW), cùng giá."""
    rows, pid = [], 1
    for group, base in (("mine", 2.0), ("pool", 5.0)):
        for pos, n in (("GKP", 2), ("DEF", 5), ("MID", 5), ("FWD", 3)):
            for _ in range(n):
                xp = {f"xp_gw{g}": base for g in GWS}
                if group == "mine" and blank_gw19_for_squad:
                    xp["xp_gw19"] = 0.0
                rows.append({"player_id": pid, "position": pos, "team_id": pid, "now_cost": 50, "status": "a",
                             "web_name": f"P{pid}", **xp, "xp_h": sum(xp.values())})
                pid += 1
    t = pd.DataFrame(rows).set_index("player_id")
    mine = list(range(1, 16))
    sq = Squad("2026-27", 1, 15, mine, 1, 2, 0, {p: 50 for p in mine}, {p: 50 for p in mine},
               {p: 50 for p in mine}, free_transfers=1, chips_used=[("3xc", 3), ("bboost", 14)])
    return t, sq


def test_wildcard_now_when_squad_much_worse():
    t, sq = build()
    a = advise(t, sq, GWS, W, CFG, RULES)
    cp = a.chip_plan
    assert cp["best"]["schedule"]["wildcard"] == 16
    wc = next(c for c in cp["chips"] if c["chip"] == "wildcard" and c["expiring"])
    assert wc["use_now"] and wc["verdict"] == "dùng ngay GW16"
    assert wc["by_gw"][16] > wc["by_gw"][17] > wc["by_gw"][18] > wc["by_gw"][19]
    assert set(cp["wildcard_squad"]["in"]) <= set(range(16, 31))
    assert cp["wildcard_squad"]["bank_left"] >= 0


def test_expiring_chips_always_planned_and_one_chip_per_gw():
    t, sq = build()
    cp = advise(t, sq, GWS, W, CFG, RULES).chip_plan
    sched = cp["best"]["schedule"]
    assert {"wildcard", "freehit"} <= set(sched)          # hết hạn sau GW19 → phải dùng
    assert len(set(sched.values())) == len(sched)          # mỗi GW tối đa 1 chip
    assert "bboost" not in sched or sched["bboost"] == 20  # chỉ còn BB nửa sau


def test_second_half_chip_kept_below_threshold():
    t, sq = build()
    cp = advise(t, sq, GWS, W, CFG, RULES).chip_plan
    bb = next(c for c in cp["chips"] if c["chip"] == "bboost")
    assert not bb["expiring"] and bb["planned_gw"] is None and bb["verdict"] == "giữ cho sau"


def test_freehit_goes_to_blank_week():
    t, sq = build(blank_gw19_for_squad=True)
    # Wildcard đã dùng ở nửa đầu → chỉ còn Free Hit: phải chọn GW19 (đội trống)
    sq.chips_used.append(("wildcard", 5))
    cp = advise(t, sq, GWS, W, CFG, RULES).chip_plan
    assert cp["best"]["schedule"]["freehit"] == 19
    assert cp["freehit_squad"]["gw"] == 19
