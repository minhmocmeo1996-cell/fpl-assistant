import math
from datetime import datetime, timezone

import pandas as pd
import pytest

from fpl import db
from fpl.config import Settings
from fpl.models.xp import _poisson_floor_div, availability
from fpl.optimizer import Evaluator, Plan, choose_plan
from fpl.pipeline import enqueue, flush_outbox, worsened
from fpl.squad import compute_free_transfers, selling_price
from fpl.telegram import split_message
from fpl.timeutil import is_quiet


# ---------- squad ----------
def test_selling_price_half_profit_rounded_down():
    assert selling_price(55, 57) == 56
    assert selling_price(55, 58) == 56
    assert selling_price(61, 69) == 65
    assert selling_price(72, 71) == 71


def test_free_transfers_real_history_gives_one():
    # Lịch sử thật của đội: (gw, số transfer, phí, chip)
    hist = [(1, 0, 0, None), (2, 1, 0, None), (3, 1, 0, "3xc"), (4, 1, 0, None), (5, 1, 0, None), (6, 0, 0, None),
            (7, 2, 0, None), (8, 0, 0, None), (9, 0, 0, None), (10, 0, 0, None), (11, 2, 0, None),
            (12, 0, 0, None), (13, 0, 0, None), (14, 5, 0, "bboost"), (15, 1, 0, None)]
    rows = [{"gw": g, "event_transfers": t, "event_transfers_cost": c, "active_chip": ch} for g, t, c, ch in hist]
    assert compute_free_transfers(rows) == 1
    assert compute_free_transfers(rows[:13]) == 5  # tích đủ 5 FT trước GW14


def test_free_transfers_hits_and_wildcard():
    rows = [{"gw": 1}, {"gw": 2, "event_transfers": 3, "event_transfers_cost": 8},
            {"gw": 3, "event_transfers": 0}, {"gw": 4, "event_transfers": 9, "active_chip": "wildcard"}]
    assert compute_free_transfers(rows) == 3


# ---------- xP helpers ----------
def test_poisson_floor_div():
    assert _poisson_floor_div(0, 2) == 0
    lam = 1.5
    exact = sum((k // 2) * math.exp(-lam) * lam ** k / math.factorial(k) for k in range(30))
    assert _poisson_floor_div(lam, 2) == pytest.approx(exact, rel=1e-6)


@pytest.mark.parametrize("status,chance,step,expected", [
    ("a", None, 0, 1.0), ("u", None, 0, 0.0), ("i", None, 0, 0.0), ("i", None, 2, 0.3),
    ("d", 75, 0, 0.75), ("d", 50, 1, 0.65),
])
def test_availability(status, chance, step, expected):
    assert availability(status, chance, step) == pytest.approx(expected)


# ---------- optimizer ----------
def make_table():
    rows = []
    pid = 1
    for pos, n in (("GKP", 2), ("DEF", 5), ("MID", 5), ("FWD", 3)):
        for i in range(n):
            rows.append({"player_id": pid, "position": pos, "team_id": pid, "now_cost": 50,
                         "xp_gw1": 10 - i, "xp_gw2": 1.0, "status": "a", "xp_h": 10 - i})
            pid += 1
    return pd.DataFrame(rows).set_index("player_id")


def test_lineup_respects_formation_and_picks_captain():
    t = make_table()
    ev = Evaluator(t, [1, 2], [1.0, 0.5])
    lu = ev.lineup(list(t.index), 0)
    pos = t.loc[lu.xi, "position"].value_counts().to_dict()
    assert len(lu.xi) == 11 and len(lu.bench) == 4
    assert pos["GKP"] == 1 and pos["DEF"] >= 3 and pos["MID"] >= 2 and pos["FWD"] >= 1
    assert t.at[lu.bench[0], "position"] == "GKP"  # GK dự bị đứng đầu ghế
    assert lu.captain in lu.xi and lu.vice in lu.xi
    assert lu.xi_xp == pytest.approx(sum(t.loc[lu.xi, "xp_gw1"]) + t.loc[lu.captain, "xp_gw1"])


def test_team_limit():
    t = make_table()
    t.loc[[1, 3, 4, 5], "team_id"] = 99
    ev = Evaluator(t, [1], [1.0])
    assert not ev.valid(list(t.index))


def _plan(n, gain):
    return Plan(list(range(n)), list(range(100, 100 + n)), [], 0, gain, 0, 0)


def test_choose_plan_hit_needs_more_than_threshold():
    cfg = {"hit_threshold": 6, "roll_threshold": 1.5, "max_free_transfers": 5}
    best, _, roll = choose_plan([_plan(0, 0), _plan(1, 5.0), _plan(2, 10.9)], ft=1, cfg=cfg)
    assert len(best.transfers_in) == 1 and not roll          # 10.9 − 6 < 5.0
    best, _, _ = choose_plan([_plan(0, 0), _plan(1, 5.0), _plan(2, 11.5)], ft=1, cfg=cfg)
    assert len(best.transfers_in) == 2 and best.hits == 1    # 11.5 − 6 > 5.0


def test_choose_plan_rolls_small_gain():
    cfg = {"hit_threshold": 6, "roll_threshold": 1.5, "max_free_transfers": 5}
    best, _, roll = choose_plan([_plan(0, 0), _plan(1, 1.0)], ft=1, cfg=cfg)
    assert roll and not best.transfers_in
    best, _, roll = choose_plan([_plan(0, 0), _plan(1, 1.0)], ft=5, cfg=cfg)  # đủ 5 FT thì không giữ nữa
    assert not roll and len(best.transfers_in) == 1


# ---------- cảnh báo ----------
def test_quiet_hours_vietnam_time():
    q = [23, 7]
    assert is_quiet(datetime(2026, 12, 14, 17, 0, tzinfo=timezone.utc), q)       # 00:00 VN
    assert not is_quiet(datetime(2026, 12, 14, 2, 15, tzinfo=timezone.utc), q)   # 09:15 VN
    assert is_quiet(datetime(2026, 12, 14, 16, 0, tzinfo=timezone.utc), q)       # 23:00 VN
    assert not is_quiet(datetime(2026, 12, 14, 0, 0, tzinfo=timezone.utc), q)    # 07:00 VN


def test_worsened():
    assert worsened(("a", None, ""), ("d", 75, "Knock"))
    assert worsened(("d", 75, ""), ("i", None, "Out"))
    assert not worsened(("d", 50, ""), ("a", 100, ""))


def test_split_message():
    text = "\n".join("x" * 100 for _ in range(100))
    parts = split_message(text, limit=1000)
    assert all(len(p) <= 1000 for p in parts)
    assert "\n".join(parts).replace("\n", "") == text.replace("\n", "")


class FakeTg:
    enabled = True

    def __init__(self):
        self.sent = []

    def send(self, text):
        self.sent.append(text)
        return True


def test_outbox_respects_quiet_hours_but_not_for_deadline():
    conn = db.connect(":memory:")
    s = Settings(alerts={"quiet_hours": [23, 7]})
    enqueue(conn, "digest:1", "tin thường")
    enqueue(conn, "deadline:1", "deadline!", priority=1)
    assert not enqueue(conn, "digest:1", "trùng")  # không tạo trùng
    tg = FakeTg()
    night = datetime(2026, 12, 14, 17, 0, tzinfo=timezone.utc)
    assert flush_outbox(conn, tg, night, s) == 1 and tg.sent == ["deadline!"]
    morning = datetime(2026, 12, 15, 1, 0, tzinfo=timezone.utc)
    assert flush_outbox(conn, tg, morning, s) == 1 and tg.sent[-1] == "tin thường"
    assert flush_outbox(conn, tg, morning, s) == 0


# ---------- hàng đợi Claude ----------
def test_claude_queue_add_pending_deliver(tmp_path):
    from fpl import claude_queue as cq

    conn = db.connect(":memory:")
    now = datetime(2026, 12, 18, 2, 20, tzinfo=timezone.utc)
    later = datetime(2026, 12, 19, 11, 0, tzinfo=timezone.utc)
    assert cq.add_task(conn, "2026-27", "pre_deadline", 16, now, later)
    assert not cq.add_task(conn, "2026-27", "pre_deadline", 16, now, later)
    assert [t["task_id"] for t in cq.pending(conn, now)] == ["2026-27-gw16-pre_deadline"]
    assert cq.pending(conn, later) == []  # hết hạn ở deadline

    (tmp_path / "2026-27-gw16-pre_deadline.md").write_text("🤖 <b>Claude</b>", encoding="utf-8")
    (tmp_path / "la.md").write_text("không thuộc việc nào", encoding="utf-8")
    assert cq.deliver_outbox(conn, tmp_path) == ["2026-27-gw16-pre_deadline"]
    assert cq.deliver_outbox(conn, tmp_path) == []
    assert cq.pending(conn, now) == []
    assert conn.execute("SELECT COUNT(*) FROM alert_outbox WHERE key LIKE 'claude:%'").fetchone()[0] == 1
