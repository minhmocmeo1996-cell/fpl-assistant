"""Sức mạnh công/thủ của đội từ xG, và FDR trộn với FDR của FPL.

λ (số bàn kỳ vọng) của đội X trong một trận:
    λ_X = league_avg × venue_X × attack_X × [w × defence_opp + (1 − w) × fpl_mult(fdr_X)]
- attack > 1: tạo nhiều xG hơn trung bình; defence > 1: để đối thủ tạo nhiều xG hơn trung bình.
- Đã điều chỉnh theo sân nhà/khách và theo độ mạnh đối thủ đã gặp (lặp vài vòng).
- w = trọng số FDR tự tính, tăng dần theo số GW có dữ liệu.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

import pandas as pd

# FDR của FPL (1 dễ … 5 khó) → hệ số nhân cho λ của đội gặp độ khó đó.
FPL_FDR_MULT = {1: 1.30, 2: 1.15, 3: 1.0, 4: 0.85, 5: 0.72}


@dataclass
class TeamStrength:
    league_avg: float
    home_mult: float
    away_mult: float
    attack: dict[int, float]
    defence: dict[int, float]
    matches: dict[int, int]

    def venue(self, home: bool) -> float:
        return self.home_mult if home else self.away_mult


def custom_weight(cfg: dict, current_gw: int | None) -> float:
    c = cfg.get("fdr_custom_weight") or {}
    start, step, mx, from_gw = c.get("start", 0.5), c.get("step", 0.03), c.get("max", 0.8), c.get("from_gw", 15)
    if not current_gw:
        return start
    return float(min(mx, max(start, start + step * (current_gw - from_gw))))


def team_strength(conn: sqlite3.Connection, season: str, asof_gw: int, cfg: dict) -> TeamStrength:
    """Dùng các trận có gw < asof_gw."""
    df = pd.read_sql_query(
        "SELECT gw, fixture_id, kickoff_utc, team_id, was_home, opponent_id, xg_for, xg_against "
        "FROM team_fixture_xg WHERE season = ? AND gw < ? ORDER BY kickoff_utc",
        conn, params=(season, asof_gw),
    )
    teams = [r[0] for r in conn.execute("SELECT team_id FROM teams WHERE season = ?", (season,))]
    if df.empty:
        ones = {t: 1.0 for t in teams}
        return TeamStrength(1.35, 1.1, 0.9, ones, dict(ones), {t: 0 for t in teams})

    league_avg = df["xg_for"].mean()
    home_mult = df.loc[df.was_home == 1, "xg_for"].mean() / league_avg
    away_mult = df.loc[df.was_home == 0, "xg_for"].mean() / league_avg

    n = int(cfg.get("team_form_matches", 8))
    half_life = float(cfg.get("team_half_life", 4))
    prior = float(cfg.get("team_prior_matches", 4))

    df = df.sort_values("kickoff_utc", ascending=False)
    df["rank"] = df.groupby("team_id").cumcount()
    recent = df[df["rank"] < n].copy()
    recent["w"] = 0.5 ** (recent["rank"] / half_life)
    venue_for = recent["was_home"].map({1: home_mult, 0: away_mult})
    venue_against = recent["was_home"].map({1: away_mult, 0: home_mult})
    recent["f"] = recent["xg_for"] / (league_avg * venue_for)
    recent["a"] = recent["xg_against"] / (league_avg * venue_against)

    attack = {t: 1.0 for t in teams}
    defence = {t: 1.0 for t in teams}
    for _ in range(4):  # điều chỉnh theo độ mạnh đối thủ đã gặp
        rf = recent["f"] / recent["opponent_id"].map(defence)
        ra = recent["a"] / recent["opponent_id"].map(attack)
        g = recent.assign(rf=rf * recent["w"], ra=ra * recent["w"]).groupby("team_id")
        sw = g["w"].sum()
        new_att = ((g["rf"].sum() + prior) / (sw + prior)).to_dict()
        new_def = ((g["ra"].sum() + prior) / (sw + prior)).to_dict()
        # chuẩn hóa về trung bình 1
        ma = sum(new_att.values()) / len(new_att)
        md = sum(new_def.values()) / len(new_def)
        attack = {t: new_att.get(t, 1.0) / ma for t in teams}
        defence = {t: new_def.get(t, 1.0) / md for t in teams}

    matches = recent.groupby("team_id").size().to_dict()
    return TeamStrength(float(league_avg), float(home_mult), float(away_mult), attack, defence,
                        {t: int(matches.get(t, 0)) for t in teams})


def fixture_lambdas(
    ts: TeamStrength, team_h: int, team_a: int, fdr_h: int | None, fdr_a: int | None, w: float
) -> tuple[float, float]:
    """λ đội nhà, λ đội khách (số bàn kỳ vọng), đã trộn với FDR của FPL."""
    def blend(def_opp: float, fdr: int | None) -> float:
        fpl = FPL_FDR_MULT.get(int(fdr), 1.0) if fdr else def_opp
        return w * def_opp + (1 - w) * fpl

    lam_h = ts.league_avg * ts.home_mult * ts.attack[team_h] * blend(ts.defence[team_a], fdr_h)
    lam_a = ts.league_avg * ts.away_mult * ts.attack[team_a] * blend(ts.defence[team_h], fdr_a)
    return lam_h, lam_a


def fdr_display(
    ts: TeamStrength, opp: int, home: bool, fdr_fpl: int | None, w: float, slope: float = 0.15
) -> tuple[float, float]:
    """FDR thang 1–5 (1 = dễ) chỉ dựa trên đối thủ và sân, đã trộn với FDR của FPL.

    - FDR tấn công: đối thủ phòng ngự yếu → dễ ghi bàn (dùng khi chọn MID/FWD).
    - FDR phòng ngự: đối thủ tấn công mạnh → khó giữ sạch lưới (dùng khi chọn GKP/DEF).
    """
    fpl = FPL_FDR_MULT.get(int(fdr_fpl), 1.0) if fdr_fpl else None
    def_opp = ts.defence[opp] if fpl is None else w * ts.defence[opp] + (1 - w) * fpl
    att_opp = ts.attack[opp] if fpl is None else w * ts.attack[opp] + (1 - w) / fpl
    r_att = ts.venue(home) * def_opp
    r_def = ts.venue(not home) * att_opp
    clip = lambda x: round(min(5.0, max(1.0, x)), 1)  # noqa: E731
    return clip(3 - (r_att - 1) / slope), clip(3 + (r_def - 1) / slope)


def upcoming_fixtures(conn: sqlite3.Connection, season: str, gws: list[int]) -> pd.DataFrame:
    q = ",".join("?" * len(gws))
    return pd.read_sql_query(
        f"SELECT fixture_id, gw, kickoff_utc, team_h, team_a, team_h_difficulty, team_a_difficulty "
        f"FROM fixtures WHERE season = ? AND gw IN ({q}) ORDER BY kickoff_utc",
        conn, params=(season, *gws),
    )


def team_fixture_table(
    conn: sqlite3.Connection, season: str, ts: TeamStrength, gws: list[int], w: float
) -> pd.DataFrame:
    """Mỗi dòng = một đội trong một trận sắp tới: λ ghi bàn, λ thủng lưới, FDR công/thủ (đã trộn)."""
    fx = upcoming_fixtures(conn, season, gws)
    rows = []
    for f in fx.itertuples():
        lh, la = fixture_lambdas(ts, f.team_h, f.team_a, f.team_h_difficulty, f.team_a_difficulty, w)
        for team, opp, home, lf, lag, fpl in (
            (f.team_h, f.team_a, 1, lh, la, f.team_h_difficulty),
            (f.team_a, f.team_h, 0, la, lh, f.team_a_difficulty),
        ):
            fa, fd = fdr_display(ts, opp, bool(home), fpl, w)
            rows.append({"fixture_id": f.fixture_id, "gw": f.gw, "kickoff_utc": f.kickoff_utc, "team_id": team,
                         "opponent_id": opp, "was_home": home, "lambda_for": lf, "lambda_against": lag,
                         "fdr_attack": fa, "fdr_defence": fd, "fdr_fpl": fpl})
    return pd.DataFrame(rows)
