"""Mô hình điểm kỳ vọng (xP) cho từng cầu thủ, từng GW.

Cho mỗi trận của đội cầu thủ trong GW:
    E_min = p60 × 88 + p_sub × 30
    xP = 2·p60 + 1·p_sub
       + E_min/90 × (điểm_bàn[vt] × xG90 + 3 × xA90) × hệ_số_đối_thủ
       + p60 × (điểm_CS[vt] × P(CS) + E[phạt thủng lưới] + 2 × P(DefCon) + bonus + E[điểm cứu thua])
       − E_min/90 × thẻ_vàng90
- xG90, xA90, bonus, DefCon, cứu thua: tính có trọng số theo độ gần, co về mức trung bình theo vị trí
  (và theo giá với xG/xA) khi cầu thủ có ít phút.
- p60, p_sub: từ N trận gần nhất của đội, nhân với khả năng ra sân (status, chance_of_playing).
- P(CS), thủng lưới, cứu thua: Poisson với λ thủng lưới của trận (strength.py).
- Double GW cộng các trận, Blank GW = 0.
"""

from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .strength import TeamStrength, team_fixture_table

POSITIONS = ("GKP", "DEF", "MID", "FWD")


@dataclass
class XpResult:
    per_fixture: pd.DataFrame   # mỗi dòng: player × fixture
    per_gw: pd.DataFrame        # mỗi dòng: player × gw (đã cộng DGW, có cả BGW = 0)
    players: pd.DataFrame       # thông tin + chỉ số per-90 đã co
    gws: list[int]


def _poisson_floor_div(lam: float, k: int, cap: int = 15) -> float:
    """E[floor(X/k)] với X ~ Poisson(lam)."""
    if lam <= 0:
        return 0.0
    p = math.exp(-lam)
    total = 0.0
    for x in range(1, cap + 1):
        p *= lam / x
        total += (x // k) * p
    return total


def availability(status: str | None, chance: float | None, step: int) -> float:
    """Khả năng ra sân ở GW thứ `step` của tầm nhìn (0 = GW tới). Chấn thương hồi phục dần."""
    if status == "u" or status == "n":
        return 0.0
    if chance is None or (isinstance(chance, float) and math.isnan(chance)):
        base = 0.0 if status in ("i", "s") else 1.0
    else:
        base = float(chance) / 100.0
    if status in ("i", "s") and chance in (None, 0) and step > 0:
        # Không rõ ngày trở lại: hồi phục chậm.
        return min(1.0, 0.15 * step)
    return min(1.0, base + (1 - base) * 0.3 * step)


def load_player_history(conn: sqlite3.Connection, season: str, asof_gw: int) -> pd.DataFrame:
    return pd.read_sql_query(
        # Chỉ trận đã đá: element-summary có cả trận trong GW đang diễn ra nhưng chưa đá (0 phút).
        "SELECT pf.player_id, pf.fixture_id, pf.gw, pf.kickoff_utc, pf.minutes, pf.starts, "
        "pf.expected_goals AS xg, pf.expected_assists AS xa, pf.bonus, pf.defensive_contribution AS dc, "
        "pf.saves, pf.yellow_cards, pf.value "
        "FROM player_fixture pf JOIN fixtures f ON f.season = pf.season AND f.fixture_id = pf.fixture_id "
        "WHERE pf.season = ? AND pf.gw < ? AND (f.finished = 1 OR f.finished_provisional = 1) "
        "ORDER BY pf.kickoff_utc DESC",
        conn, params=(season, asof_gw),
    )


def load_players(conn: sqlite3.Connection, season: str, use_status: bool) -> pd.DataFrame:
    df = pd.read_sql_query(
        """SELECT p.player_id, p.web_name, p.team_id, p.position, t.short_name AS team,
                  d.now_cost, d.status, d.chance_of_playing_next_round AS chance, d.news,
                  d.selected_by_percent
           FROM players p
           JOIN teams t ON t.season = p.season AND t.team_id = p.team_id
           LEFT JOIN player_daily d ON d.season = p.season AND d.player_id = p.player_id
                AND d.snapshot_date = (SELECT MAX(snapshot_date) FROM player_daily WHERE season = p.season)
           WHERE p.season = ?""",
        conn, params=(season,),
    )
    if not use_status:
        df["status"] = "a"
        df["chance"] = np.nan
        return df
    # Tin mới hơn snapshot hằng ngày (ghi bởi tick mỗi 2 giờ) thì ưu tiên tin mới.
    log = pd.read_sql_query(
        """SELECT l.player_id, l.status, l.chance_of_playing_next_round AS chance, l.news, l.captured_at
           FROM player_status_log l
           JOIN (SELECT player_id, MAX(captured_at) m FROM player_status_log WHERE season = ? GROUP BY player_id) x
             ON x.player_id = l.player_id AND x.m = l.captured_at
           WHERE l.season = ? AND l.captured_at > COALESCE(
             (SELECT MAX(captured_at) FROM player_daily WHERE season = ?), '')""",
        conn, params=(season, season, season),
    ).set_index("player_id")
    if len(log):
        df = df.set_index("player_id")
        df.loc[log.index, ["status", "chance", "news"]] = log[["status", "chance", "news"]]
        df = df.reset_index()
    return df


def player_rates(hist: pd.DataFrame, players: pd.DataFrame, cfg: dict, scoring: dict) -> pd.DataFrame:
    """Chỉ số per-90 đã co, xác suất đá ≥60 / vào sân dự bị, theo từng cầu thủ."""
    m0 = float(cfg.get("player_prior_minutes", 450))
    half_life = float(cfg.get("player_half_life_matches", 6))
    window = int(cfg.get("minutes_window", 5))

    h = hist.copy()
    h["rank"] = h.groupby("player_id").cumcount()
    h["w"] = 0.5 ** (h["rank"] / half_life)
    pos = players.set_index("player_id")["position"]
    h["position"] = h["player_id"].map(pos)
    thr = (scoring.get("defensive_contribution") or {}).get("threshold") or {}
    h["dc_hit"] = (h["dc"] >= h["position"].map(thr).fillna(999)).astype(float)
    h["is60"] = (h["minutes"] >= 60).astype(float)

    # Giá theo thời điểm (cho backtest): giá trận gần nhất, nếu không có thì giá hiện tại.
    last_value = h.groupby("player_id")["value"].first()
    cost = players.set_index("player_id")["now_cost"].astype(float)
    cost = last_value.reindex(cost.index).fillna(cost)

    # --- Prior theo vị trí: cầu thủ có ≥ m0 phút ---
    tot = h.groupby("player_id").agg(min=("minutes", "sum"), xg=("xg", "sum"), xa=("xa", "sum"),
                                     yc=("yellow_cards", "sum"), sv=("saves", "sum"))
    tot["position"] = pos
    tot["cost"] = cost
    regular = tot[tot["min"] >= m0]
    prior = {}
    for p in POSITIONS:
        r = regular[regular["position"] == p]
        mins = r["min"].sum() or 1
        prior[p] = {"xg": r["xg"].sum() / mins * 90, "xa": r["xa"].sum() / mins * 90,
                    "yc": r["yc"].sum() / mins * 90, "sv": r["sv"].sum() / mins * 90,
                    "cost": r["cost"].median() if len(r) else cost[pos == p].median()}
    h60 = h[h["is60"] == 1]
    for p in POSITIONS:
        r = h60[h60["position"] == p]
        prior[p]["bonus"] = r["bonus"].mean() if len(r) else 0.3
        prior[p]["dc"] = r["dc_hit"].mean() if len(r) else 0.0

    # --- Tổng có trọng số ---
    hp = h[h["minutes"] > 0].copy()
    hp["rank_app"] = hp.groupby("player_id").cumcount()
    hp["wa"] = 0.5 ** (hp["rank_app"] / half_life)
    for col in ("xg", "xa", "yellow_cards", "saves"):
        hp[f"w_{col}"] = hp[col] * hp["wa"]
    hp["w_min"] = hp["minutes"] * hp["wa"]
    agg = hp.groupby("player_id")[["w_xg", "w_xa", "w_yellow_cards", "w_saves", "w_min"]].sum()

    h60w = h60.assign(w_b=h60["bonus"] * h60["w"], w_dc=h60["dc_hit"] * h60["w"])
    agg60 = h60w.groupby("player_id")[["w", "w_b", "w_dc"]].sum()

    recent = h[h["rank"] < window].copy()
    recent["wr"] = 1.0 - 0.1 * recent["rank"]
    recent["sub"] = ((recent["minutes"] > 0) & (recent["minutes"] < 60)).astype(float)
    mins_agg = recent.groupby("player_id").apply(
        lambda g: pd.Series({"p60": np.average(g["is60"], weights=g["wr"]),
                             "psub": np.average(g["sub"], weights=g["wr"]),
                             "n_recent": len(g)}),
        include_groups=False,
    )

    out = players.set_index("player_id").copy()
    out["cost_t"] = cost
    out = out.join(agg, how="left").join(agg60, how="left").join(mins_agg, how="left")
    out = out.fillna({"w_xg": 0, "w_xa": 0, "w_yellow_cards": 0, "w_saves": 0, "w_min": 0,
                      "w": 0, "w_b": 0, "w_dc": 0, "p60": 0.05, "psub": 0.1, "n_recent": 0})

    rows = []
    for pid, r in out.iterrows():
        pr = prior[r["position"]]
        scale = float(np.clip((r["cost_t"] / pr["cost"]) if pr["cost"] else 1.0, 0.5, 2.5))
        denom = (r["w_min"] + m0) / 90
        rows.append({
            "player_id": pid,
            "xg90": (r["w_xg"] + pr["xg"] * scale * m0 / 90) / denom,
            "xa90": (r["w_xa"] + pr["xa"] * scale * m0 / 90) / denom,
            "yc90": (r["w_yellow_cards"] + pr["yc"] * m0 / 90) / denom,
            "sv90": (r["w_saves"] + pr["sv"] * m0 / 90) / denom,
            "bonus60": (r["w_b"] + pr["bonus"] * 3) / (r["w"] + 3),
            "dc60": (r["w_dc"] + pr["dc"] * 4) / (r["w"] + 4),
        })
    rates = pd.DataFrame(rows).set_index("player_id")
    return out.join(rates)


def compute_xp(
    conn: sqlite3.Connection,
    season: str,
    ts: TeamStrength,
    gws: list[int],
    w: float,
    cfg: dict,
    scoring: dict,
    asof_gw: int | None = None,
    use_status: bool = True,
) -> XpResult:
    asof_gw = asof_gw or min(gws)
    hist = load_player_history(conn, season, asof_gw)
    players = load_players(conn, season, use_status)
    pl = player_rates(hist, players, cfg, scoring)

    europe = set(cfg.get("europe_teams") or [])
    rot = float(cfg.get("europe_rotation_factor", 1.0))
    tf = team_fixture_table(conn, season, ts, gws, w)

    goal = scoring["goal"]
    cs_pts = scoring["clean_sheet"]
    gc_pts = scoring.get("goals_conceded_per_2") or {}
    dc_pts = (scoring.get("defensive_contribution") or {}).get("points", 2)
    app = scoring["appearance"]

    rows = []
    step_of = {g: i for i, g in enumerate(sorted(gws))}
    for pid, p in pl.iterrows():
        team_fx = tf[tf["team_id"] == p["team_id"]]
        for f in team_fx.itertuples():
            step = step_of[f.gw]
            av = availability(p["status"], p["chance"], step)
            p60 = p["p60"] * av
            psub = p["psub"] * av
            if p["team"] in europe:
                moved = p60 * (1 - rot)
                p60 -= moved
                psub += moved * 0.6
            e_min = p60 * 88 + psub * 30
            # λ của đội / λ trung bình của đội đó (=attack × venue trung bình) → hệ số theo đối thủ & sân
            team_base = ts.league_avg * ts.attack[p["team_id"]]
            opp_mult = f.lambda_for / team_base if team_base else 1.0
            pos = p["position"]
            xg = p["xg90"] * opp_mult * e_min / 90
            xa = p["xa90"] * opp_mult * e_min / 90
            lam_ag = f.lambda_against
            pcs = math.exp(-lam_ag)
            gc = gc_pts.get(pos, 0) * _poisson_floor_div(lam_ag, 2)
            saves = (_poisson_floor_div(p["sv90"] * lam_ag / ts.league_avg, 3) * scoring.get("saves_per_3", 1)
                     if pos == "GKP" else 0.0)
            pts_app = app["over_60"] * p60 + app["under_60"] * psub
            pts_att = goal[pos] * xg + scoring["assist"] * xa
            pts_def = p60 * (cs_pts.get(pos, 0) * pcs + gc + dc_pts * p["dc60"] + saves)
            pts_bonus = p60 * p["bonus60"]
            pts_card = scoring.get("yellow_card", -1) * p["yc90"] * e_min / 90
            xp = pts_app + pts_att + pts_def + pts_bonus + pts_card
            rows.append({
                "player_id": pid, "gw": f.gw, "fixture_id": f.fixture_id, "opponent_id": f.opponent_id,
                "was_home": f.was_home, "p60": p60, "psub": psub, "xg": xg, "xa": xa, "pcs": pcs,
                "fdr_attack": f.fdr_attack, "fdr_defence": f.fdr_defence,
                "pts_app": pts_app, "pts_att": pts_att, "pts_def": pts_def, "pts_bonus": pts_bonus,
                "xp": xp,
            })

    per_fixture = pd.DataFrame(rows)
    grid = pd.MultiIndex.from_product([pl.index, sorted(gws)], names=["player_id", "gw"])
    agg_cols = {"xp": "sum", "xg": "sum", "xa": "sum", "pts_att": "sum", "pts_def": "sum", "p60": "max",
                "fixture_id": "count"}
    per_gw = (per_fixture.groupby(["player_id", "gw"]).agg(agg_cols).rename(columns={"fixture_id": "n_fixtures"})
              .reindex(grid).fillna(0).reset_index()) if len(per_fixture) else pd.DataFrame()
    return XpResult(per_fixture, per_gw, pl.reset_index(), sorted(gws))


def horizon_table(res: XpResult, weights: list[float]) -> pd.DataFrame:
    """Bảng cầu thủ với xP từng GW, xP tổng có trọng số (xp_h) và xP GW tới."""
    piv = res.per_gw.pivot(index="player_id", columns="gw", values="xp")
    piv.columns = [f"xp_gw{g}" for g in piv.columns]
    wts = np.array(weights[: len(res.gws)] + [weights[-1]] * max(0, len(res.gws) - len(weights)))
    piv["xp_h"] = piv[[f"xp_gw{g}" for g in res.gws]].values @ wts
    piv["xp_next"] = piv[f"xp_gw{res.gws[0]}"]
    cols = ["web_name", "team", "team_id", "position", "now_cost", "status", "chance", "news",
            "selected_by_percent", "xg90", "xa90", "p60", "dc60", "bonus60"]
    base = res.players.set_index("player_id")[cols].rename(columns={"p60": "p60_recent"})
    return base.join(piv).sort_values("xp_h", ascending=False)
