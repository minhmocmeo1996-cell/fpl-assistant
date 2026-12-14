"""Backtest xP: với mỗi GW g, chỉ dùng dữ liệu trước g để dự đoán, rồi so với điểm thật.

Mốc chuẩn (baseline): điểm trung bình 5 GW gần nhất của cầu thủ.
Lưu ý: không có status/chấn thương lịch sử nên backtest bỏ qua phần khả năng ra sân theo tin tức.
"""

from __future__ import annotations

import sqlite3

import numpy as np
import pandas as pd

from .strength import custom_weight, team_strength
from .xp import compute_xp


def run_backtest(conn: sqlite3.Connection, season: str, gws: list[int], cfg: dict, scoring: dict) -> dict:
    actual = pd.read_sql_query(
        "SELECT gw, player_id, total_points, minutes FROM player_gw_live WHERE season = ?", conn, params=(season,)
    )
    per_gw = []
    for g in gws:
        ts = team_strength(conn, season, g, cfg)
        res = compute_xp(conn, season, ts, [g], custom_weight(cfg, g - 1), cfg, scoring, asof_gw=g, use_status=False)
        pred = res.per_gw[["player_id", "xp"]]
        prev = actual[(actual.gw < g) & (actual.gw >= g - 5)]
        base = prev.groupby("player_id")["total_points"].mean().rename("baseline")
        played_recent = prev[prev.minutes > 0]["player_id"].unique()
        act = actual[actual.gw == g][["player_id", "total_points", "minutes"]]
        df = act.merge(pred, on="player_id").merge(base, on="player_id", how="left").fillna({"baseline": 0})
        df = df[df.player_id.isin(played_recent) | (df.minutes > 0)]
        df["gw"] = g
        per_gw.append(df)

    d = pd.concat(per_gw)

    def metrics(col: str) -> dict:
        err = d[col] - d["total_points"]
        top = d.sort_values(col, ascending=False).groupby("gw").head(20)
        return {
            "mae": round(float(err.abs().mean()), 3),
            "bias": round(float(err.mean()), 3),
            "corr": round(float(np.corrcoef(d[col], d["total_points"])[0, 1]), 3),
            "top20_actual_avg": round(float(top["total_points"].mean()), 2),
        }

    by_gw = d.groupby("gw").apply(
        lambda x: pd.Series({"n": len(x), "mae_xp": (x.xp - x.total_points).abs().mean(),
                             "mae_base": (x.baseline - x.total_points).abs().mean()}),
        include_groups=False,
    ).round(2)
    return {"n": len(d), "xp": metrics("xp"), "baseline": metrics("baseline"),
            "by_gw": by_gw.reset_index().to_dict("records")}
