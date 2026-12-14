"""Xuất JSON cho tác vụ Claude (B7) và dashboard (B8). Lưu ở exports/ rồi đẩy lên nhánh data."""

from __future__ import annotations

import json
import math
from pathlib import Path

from .config import ROOT
from .pipeline import Context

EXPORT_DIR = ROOT / "exports"


def _clean(v):
    if isinstance(v, float):
        return None if math.isnan(v) else round(v, 3)
    if hasattr(v, "item"):
        return _clean(v.item())
    return v


def _rec(row: dict) -> dict:
    return {k: _clean(v) for k, v in row.items()}


def brief(ctx: Context) -> dict:
    t = ctx.table
    xp_cols = [f"xp_gw{g}" for g in ctx.gws]
    pcols = ["web_name", "team", "position", "now_cost", "status", "chance", "news", "selected_by_percent",
             "xg90", "xa90", "p60_recent", "dc60", "xp_h", *xp_cols]

    def players(ids):
        return [_rec({"id": int(pid), **t.loc[pid, pcols].to_dict()}) for pid in ids]

    out: dict = {
        "generated_at": ctx.now.replace(microsecond=0).isoformat(),
        "season": ctx.season,
        "next_gw": ctx.next_gw,
        "deadline_utc": ctx.deadline.isoformat(),
        "horizon_gws": ctx.gws,
        "horizon_weights": ctx.weights[: len(ctx.gws)],
        "fdr_custom_weight": ctx.w_custom,
        "notes": [
            "xp_h = tổng xP có trọng số trong tầm nhìn; xp_gwN = xP từng GW (DGW đã cộng, BGW = 0).",
            "now_cost, bank, giá bán: đơn vị x10 (vd 105 = £10.5m).",
            "Đội hình là đội đã khóa ở deadline gần nhất; transfer cho GW tới chưa hiện qua API công khai.",
        ],
        "top_by_position": {
            pos: players(t[(t.position == pos) & (t.status != "u")].head(15).index) for pos in ("GKP", "DEF", "MID", "FWD")
        },
        "fixtures": [
            _rec({"team": ctx.teams[r.team_id], "gw": int(r.gw), "opponent": ctx.teams[r.opponent_id],
                  "home": bool(r.was_home), "lambda_for": r.lambda_for, "lambda_against": r.lambda_against,
                  "fdr_attack": r.fdr_attack, "fdr_defence": r.fdr_defence, "fdr_fpl": r.fdr_fpl})
            for r in ctx.fixtures.itertuples()
        ],
    }
    if ctx.squad:
        sq = ctx.squad
        out["my_team"] = {
            "name": sq.team_name, "locked_gw": sq.gw, "bank": sq.bank, "free_transfers": sq.free_transfers,
            "total_budget": sq.total_budget, "chips_used": sq.chips_used,
            "players": [dict(p, selling=sq.selling[p["id"]], purchase=sq.purchase[p["id"]], pick=i + 1)
                        for i, p in enumerate(players(sq.players))],
        }
    if ctx.advice:
        a = ctx.advice

        def plan(p):
            return {"out": [ctx.name(x) for x in p.transfers_out], "in": [ctx.name(x) for x in p.transfers_in],
                    "out_ids": p.transfers_out, "in_ids": p.transfers_in, "gain_xp_h": round(p.gain, 2),
                    "hits": p.hits}

        out["advice"] = {
            "roll_transfer": a.roll,
            "recommended": plan(a.recommended),
            "alternatives": [plan(p) for p in a.alternatives],
            "lineup": {"xi": [ctx.name(x) for x in a.lineup.xi], "bench": [ctx.name(x) for x in a.lineup.bench],
                       "captain": ctx.name(a.lineup.captain), "vice": ctx.name(a.lineup.vice),
                       "xi_xp_next_gw": round(a.lineup.xi_xp, 2)},
            "chips": a.chips,
            "chip_plan": chip_plan_named(ctx, a.chip_plan),
        }
    return out


def chip_plan_named(ctx: Context, cp: dict) -> dict:
    """Đổi id cầu thủ trong kế hoạch chip sang tên (và thông tin ngắn cho đội nháp)."""
    if not cp:
        return {}
    t = ctx.table

    def info(pid):
        r = t.loc[pid]
        return {"id": int(pid), "name": r["web_name"], "team": r["team"], "position": r["position"],
                "now_cost": int(r["now_cost"])}

    out = {k: v for k, v in cp.items() if k not in ("wildcard_squad", "freehit_squad", "pre_wildcard")}
    if "pre_wildcard" in cp:
        pw = cp["pre_wildcard"]
        out["pre_wildcard"] = dict(pw, out=[ctx.name(x) for x in pw["out"]], **{"in": [ctx.name(x) for x in pw["in"]]})
    for key in ("wildcard_squad", "freehit_squad"):
        d = cp.get(key)
        if not d:
            continue
        gw = d["gw"]
        col = f"xp_gw{gw}"
        out[key] = {
            "gw": gw, "xi_xp": d["xi_xp"], "cost": d["cost"], "bank_left": d["bank_left"],
            "captain": ctx.name(d["captain"]), "vice": ctx.name(d["vice"]),
            "xi": [dict(info(p), xp=round(float(t.at[p, col]), 1)) for p in d["xi"]],
            "bench": [dict(info(p), xp=round(float(t.at[p, col]), 1)) for p in d["bench"]],
            "out": [ctx.name(p) for p in d["out"]], "in": [ctx.name(p) for p in d["in"]],
        }
    return out


def players_table(ctx: Context) -> list[dict]:
    t = ctx.table
    cols = ["web_name", "team", "position", "now_cost", "status", "chance", "news", "selected_by_percent", "xg90",
            "xa90", "p60_recent", "dc60", "bonus60", "xp_h", *[f"xp_gw{g}" for g in ctx.gws]]
    return [_rec({"id": int(pid), **r}) for pid, r in t[cols].iterrows()]


def price_history(conn, season: str) -> dict:
    """{player_id: [[ngày, giá, % sở hữu], ...]} từ snapshot hằng ngày."""
    out: dict = {}
    for pid, d, cost, sel in conn.execute(
        "SELECT player_id, snapshot_date, now_cost, selected_by_percent FROM player_daily WHERE season = ? "
        "ORDER BY snapshot_date", (season,)):
        out.setdefault(str(pid), []).append([d, cost, sel])
    return out


def write_exports(ctx: Context, directory: Path | None = None, conn=None) -> list[str]:
    d = directory or EXPORT_DIR
    d.mkdir(parents=True, exist_ok=True)
    files = {"brief.json": brief(ctx), "players.json": players_table(ctx)}
    if conn is not None:
        files["price_history.json"] = price_history(conn, ctx.season)
    for name, data in files.items():
        indent = None if name == "price_history.json" else 1
        (d / name).write_text(json.dumps(data, ensure_ascii=False, indent=indent, separators=None if indent else (",", ":")),
                              encoding="utf-8")
    return list(files)
