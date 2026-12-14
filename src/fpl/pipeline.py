"""Ghép các bước: ingest → mô hình → optimizer → cảnh báo/bản tin → export."""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass
from datetime import datetime

import pandas as pd

from . import claude_queue, db
from .client import FplClient
from .config import Settings
from .ingest.bootstrap import season_from_bootstrap
from .ingest.entry import ingest_history
from .jobs import pending_gws, run_daily, run_gw
from .models.strength import TeamStrength, custom_weight, team_fixture_table, team_strength
from .models.xp import XpResult, compute_xp, horizon_table
from .optimizer import Advice, advise
from .squad import Squad, load_squad
from .telegram import Telegram
from .timeutil import hours_until, is_quiet, parse_utc

log = logging.getLogger(__name__)


@dataclass
class Context:
    season: str
    now: datetime
    next_gw: int
    deadline: datetime
    gws: list[int]
    weights: list[float]
    w_custom: float
    ts: TeamStrength
    xp: XpResult
    table: pd.DataFrame
    fixtures: pd.DataFrame          # bảng FDR theo đội × trận trong tầm nhìn
    teams: dict[int, str]
    squad: Squad | None
    advice: Advice | None
    chip_rules: list[dict]
    settings: Settings

    def name(self, pid: int) -> str:
        return str(self.table.at[pid, "web_name"]) if pid in self.table.index else str(pid)


def build_context(conn: sqlite3.Connection, settings: Settings, now: datetime) -> Context | None:
    season = db.get_meta(conn, "season_current")
    if not season:
        return None
    row = conn.execute(
        "SELECT gw, deadline_utc FROM gameweeks WHERE season = ? AND deadline_utc > ? ORDER BY gw LIMIT 1",
        (season, now.isoformat()),
    ).fetchone()
    if not row:
        return None  # hết mùa
    next_gw, deadline = row[0], parse_utc(row[1])
    max_gw = conn.execute("SELECT MAX(gw) FROM gameweeks WHERE season = ?", (season,)).fetchone()[0]
    horizon = int(settings.model.get("horizon_gws", 5))
    gws = list(range(next_gw, min(max_gw, next_gw + horizon - 1) + 1))
    weights = list(settings.model.get("horizon_weights") or [1.0] * horizon)

    w = custom_weight(settings.model, next_gw - 1)
    ts = team_strength(conn, season, next_gw, settings.model)
    res = compute_xp(conn, season, ts, gws, w, settings.model, settings.scoring)
    table = horizon_table(res, weights)
    fixtures = team_fixture_table(conn, season, ts, gws, w)
    teams = {r[0]: r[1] for r in conn.execute("SELECT team_id, short_name FROM teams WHERE season = ?", (season,))}
    chip_rules = [dict(zip(("name", "start_event", "stop_event"), r)) for r in conn.execute(
        "SELECT name, start_event, stop_event FROM chip_rules WHERE season = ?", (season,))]

    squad = advice = None
    if settings.manager_id:
        squad = load_squad(conn, season, settings.manager_id, settings.optimizer)
        if squad and all(p in table.index for p in squad.players):
            advice = advise(table, squad, gws, weights, settings.optimizer, chip_rules)
    return Context(season, now, next_gw, deadline, gws, weights, w, ts, res, table, fixtures, teams,
                   squad, advice, chip_rules, settings)


def save_predictions(conn: sqlite3.Connection, ctx: Context) -> int:
    """Lưu xP GW tới (ghi đè tới sát deadline) để sau vòng so với điểm thật."""
    if ctx.now >= ctx.deadline:
        return 0
    created = ctx.now.replace(microsecond=0).isoformat()
    col = f"xp_gw{ctx.next_gw}"
    n = db.upsert(conn, "model_xp", (
        {"season": ctx.season, "gw": ctx.next_gw, "player_id": int(pid), "xp": float(r[col]),
         "p60": float(r["p60_recent"]), "created_at": created}
        for pid, r in ctx.table.iterrows()
    ))
    conn.commit()
    return n


# ---------------- Hàng đợi tin ----------------
def enqueue(conn: sqlite3.Connection, key: str, text: str | None, priority: int = 0) -> bool:
    if not text:
        return False
    cur = conn.execute(
        "INSERT OR IGNORE INTO alert_outbox (key, created_at, priority, text) VALUES (?, ?, ?, ?)",
        (key, db.utcnow_iso(), priority, text),
    )
    conn.commit()
    return cur.rowcount > 0


def flush_outbox(conn: sqlite3.Connection, tg: Telegram, now: datetime, settings: Settings) -> int:
    quiet = is_quiet(now, settings.alerts.get("quiet_hours", [23, 7]), settings.timezone)
    rows = conn.execute(
        "SELECT key, text, priority FROM alert_outbox WHERE sent_at IS NULL ORDER BY priority DESC, created_at"
    ).fetchall()
    sent = 0
    for key, text, prio in rows:
        if quiet and prio < 1:
            continue
        if tg.send(text) or not tg.enabled:
            conn.execute("UPDATE alert_outbox SET sent_at = ? WHERE key = ?", (db.utcnow_iso(), key))
            sent += 1
    conn.commit()
    return sent


# ---------------- Thay đổi chấn thương / tin tức ----------------
def record_status_changes(conn: sqlite3.Connection, season: str, boot: dict, captured_at: str) -> list[dict]:
    """So status/chance/news mới với lần biết gần nhất; ghi log và trả về danh sách thay đổi."""
    last: dict[int, tuple] = {}
    for pid, st, ch, news in conn.execute(
        "SELECT player_id, status, chance_of_playing_next_round, news FROM player_daily WHERE season = ? "
        "AND snapshot_date = (SELECT MAX(snapshot_date) FROM player_daily WHERE season = ?)", (season, season)):
        last[pid] = (st, ch, news or "")
    for pid, st, ch, news in conn.execute(
        """SELECT l.player_id, l.status, l.chance_of_playing_next_round, l.news FROM player_status_log l
           JOIN (SELECT player_id, MAX(captured_at) m FROM player_status_log WHERE season = ? GROUP BY player_id) x
             ON x.player_id = l.player_id AND x.m = l.captured_at WHERE l.season = ?""", (season, season)):
        last[pid] = (st, ch, news or "")

    changes = []
    for p in boot["elements"]:
        cur = (p.get("status"), p.get("chance_of_playing_next_round"), p.get("news") or "")
        prev = last.get(p["id"])
        if prev is not None and prev != cur:
            changes.append({"player_id": p["id"], "web_name": p.get("web_name"), "prev": prev, "cur": cur})
            db.upsert(conn, "player_status_log", [{
                "season": season, "player_id": p["id"], "captured_at": captured_at, "status": cur[0],
                "chance_of_playing_next_round": cur[1], "news": cur[2]}])
    conn.commit()
    return changes


def worsened(prev: tuple, cur: tuple) -> bool:
    def score(t):
        st, ch, _ = t
        if st in ("i", "s", "u", "n"):
            return 0 if ch is None else ch
        return 100 if ch is None else ch
    return score(cur) < score(prev)


# ---------------- Job tổng ----------------
def refresh_after_gw(client: FplClient, conn: sqlite3.Connection, boot: dict, settings: Settings) -> list[int]:
    """Ingest GW mới xong (nếu có) và cập nhật lịch sử đội. Trả về các GW vừa xử lý."""
    pending = pending_gws(conn, boot)
    if not pending:
        return []
    run_gw(client, conn, boot, settings.manager_id)
    if settings.manager_id:
        ingest_history(conn, season_from_bootstrap(boot), settings.manager_id,
                       client.entry_history(settings.manager_id))
        conn.commit()
    return pending


def review_gws(conn: sqlite3.Connection, season: str, done: list[int]) -> list[int]:
    """Chỉ tổng kết GW từ lúc bắt đầu theo dõi đội (có picks + dự đoán), tránh dồn tin khi backfill."""
    start = int(db.get_meta(conn, f"tracking_start_gw:{season}") or 0)
    return [g for g in done if g >= start]


def run_daily_pipeline(client: FplClient, conn: sqlite3.Connection, settings: Settings, tg: Telegram,
                       now: datetime) -> dict:
    from . import export, report

    res, boot = run_daily(client, conn, settings.manager_id, now=now)
    done = refresh_after_gw(client, conn, boot, settings)
    ctx = build_context(conn, settings, now)
    out = {"ingest": res.summary(), "gw_ingested": done}
    if ctx is None:
        return out
    out["predictions"] = save_predictions(conn, ctx)
    out["exports"] = export.write_exports(ctx, conn=conn)

    reviewed = review_gws(conn, ctx.season, done)
    for gw in reviewed:
        enqueue(conn, f"review:{ctx.season}:{gw}", report.review(conn, ctx, gw))
    out["claude_tasks"] = claude_queue.schedule_tasks(conn, ctx, now, reviewed)
    claude_queue.write_queue(conn, now, export.EXPORT_DIR)
    enqueue(conn, f"digest:{now.date().isoformat()}", report.digest(conn, ctx))
    lo, hi = settings.alerts.get("bulletin_window_h", [12, 40])
    h = hours_until(ctx.deadline, now)
    if lo <= h <= hi:
        enqueue(conn, f"bulletin:{ctx.season}:{ctx.next_gw}", report.bulletin(ctx))
    out["sent"] = flush_outbox(conn, tg, now, settings)
    return out


def run_tick(client: FplClient, conn: sqlite3.Connection, settings: Settings, tg: Telegram, now: datetime) -> dict:
    from . import export, report

    boot = client.bootstrap()
    season = season_from_bootstrap(boot)
    changes = record_status_changes(conn, season, boot, now.replace(microsecond=0).isoformat())
    done = refresh_after_gw(client, conn, boot, settings)
    ctx = build_context(conn, settings, now)
    out = {"status_changes": len(changes), "gw_ingested": done}
    if ctx is None:
        return out

    if done:
        save_predictions(conn, ctx)
        export.write_exports(ctx, conn=conn)
        reviewed = review_gws(conn, ctx.season, done)
        for gw in reviewed:
            enqueue(conn, f"review:{ctx.season}:{gw}", report.review(conn, ctx, gw))
        out["claude_tasks"] = claude_queue.schedule_tasks(conn, ctx, now, reviewed)
    claude_queue.write_queue(conn, now, export.EXPORT_DIR)

    if ctx.squad:
        mine = set(ctx.squad.players)
        bad = [c for c in changes if c["player_id"] in mine and worsened(c["prev"], c["cur"])]
        if bad:
            key = "injury:" + ",".join(f"{c['player_id']}:{c['cur'][0]}:{c['cur'][1]}" for c in bad)
            enqueue(conn, key, report.injury_alert(ctx, bad))

    lo, hi = settings.alerts.get("deadline_alert_window_h", [1, 3])
    if lo <= hours_until(ctx.deadline, now) <= hi:
        save_predictions(conn, ctx)
        enqueue(conn, f"deadline:{ctx.season}:{ctx.next_gw}", report.deadline_alert(ctx), priority=1)
    out["sent"] = flush_outbox(conn, tg, now, settings)
    return out
