"""Hàng đợi việc cho tác vụ Claude định kỳ (B7, quyết định D1/D3).

- Python tạo việc (bảng claude_tasks) và xuất exports/claude_queue.json lên nhánh data.
- Tác vụ Claude đọc hàng đợi, viết outbox/<task_id>.md lên nhánh claude/outbox.
- Workflow send_outbox gửi file đó qua Telegram và đánh dấu việc đã xong.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from . import db
from .timeutil import hours_until, parse_utc

TYPE_LABEL = {
    "pre_deadline": "Bản tin chuyên sâu trước deadline",
    "post_gw": "Tổng kết sau vòng",
    "midweek": "Bản tin giữa tuần (có biến động)",
}


def add_task(conn: sqlite3.Connection, season: str, ttype: str, gw: int, now: datetime, expires: datetime,
             reason: str = "") -> bool:
    task_id = f"{season}-gw{gw}-{ttype}"
    cur = conn.execute(
        "INSERT OR IGNORE INTO claude_tasks (task_id, type, gw, created_at, expires_at, reason) VALUES (?,?,?,?,?,?)",
        (task_id, ttype, gw, now.replace(microsecond=0).isoformat(), expires.replace(microsecond=0).isoformat(),
         reason),
    )
    conn.commit()
    return cur.rowcount > 0


def pending(conn: sqlite3.Connection, now: datetime) -> list[dict]:
    cur = conn.execute(
        "SELECT task_id, type, gw, created_at, expires_at, reason FROM claude_tasks "
        "WHERE done_at IS NULL AND expires_at > ? ORDER BY created_at", (now.isoformat(),))
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r), label=TYPE_LABEL.get(r[1], r[1])) for r in cur.fetchall()]


def mark_done(conn: sqlite3.Connection, task_id: str) -> bool:
    cur = conn.execute("UPDATE claude_tasks SET done_at = ? WHERE task_id = ? AND done_at IS NULL",
                       (db.utcnow_iso(), task_id))
    conn.commit()
    return cur.rowcount > 0


def midweek_reason(conn: sqlite3.Connection, season: str, squad_ids: list[int], now: datetime) -> str:
    """Biến động đáng kể trong 24 giờ qua với cầu thủ trong đội: chấn thương/tin mới hoặc giảm giá."""
    since = (now - timedelta(hours=24)).replace(microsecond=0).isoformat()
    q = ",".join("?" * len(squad_ids))
    news = conn.execute(
        f"SELECT COUNT(DISTINCT player_id) FROM player_status_log WHERE season = ? AND captured_at > ? "
        f"AND player_id IN ({q}) AND status <> 'a'", (season, since, *squad_ids)).fetchone()[0]
    dates = [r[0] for r in conn.execute(
        "SELECT DISTINCT snapshot_date FROM player_daily WHERE season = ? ORDER BY snapshot_date DESC LIMIT 2",
        (season,))]
    drops = 0
    if len(dates) == 2:
        drops = conn.execute(
            f"""SELECT COUNT(*) FROM player_daily a JOIN player_daily b ON b.season = a.season
                AND b.player_id = a.player_id AND b.snapshot_date = ?
                WHERE a.season = ? AND a.snapshot_date = ? AND a.now_cost < b.now_cost AND a.player_id IN ({q})""",
            (dates[1], season, dates[0], *squad_ids)).fetchone()[0]
    parts = []
    if news:
        parts.append(f"{news} cầu thủ trong đội có tin chấn thương/vắng mặt mới")
    if drops:
        parts.append(f"{drops} cầu thủ trong đội giảm giá")
    return "; ".join(parts)


def schedule_tasks(conn: sqlite3.Connection, ctx, now: datetime, reviewed_gws: list[int]) -> list[str]:
    """Gọi từ job daily/tick. Trả về các task_id mới tạo."""
    created = []
    lo, hi = ctx.settings.alerts.get("bulletin_window_h", [12, 40])
    h = hours_until(ctx.deadline, now)
    if lo <= h <= hi + 8 and ctx.squad:
        if add_task(conn, ctx.season, "pre_deadline", ctx.next_gw, now, ctx.deadline,
                    f"Deadline còn {h:.0f} giờ"):
            created.append("pre_deadline")
    for gw in reviewed_gws:
        if add_task(conn, ctx.season, "post_gw", gw, now, now + timedelta(days=2), "GW vừa có kết quả chính thức"):
            created.append(f"post_gw:{gw}")
    if ctx.squad and h > hi + 8:
        reason = midweek_reason(conn, ctx.season, ctx.squad.players, now)
        if reason and add_task(conn, ctx.season, "midweek", ctx.next_gw, now, ctx.deadline, reason):
            created.append("midweek")
    return created


def write_queue(conn: sqlite3.Connection, now: datetime, directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "claude_queue.json"
    path.write_text(json.dumps({"generated_at": now.replace(microsecond=0).isoformat(),
                                "pending": pending(conn, now)}, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def deliver_outbox(conn: sqlite3.Connection, outbox_dir: Path) -> list[str]:
    """Đọc outbox/<task_id>.md, xếp vào hàng đợi Telegram, đánh dấu việc xong. Trả về task_id đã nhận."""
    from .pipeline import enqueue

    got = []
    for f in sorted(outbox_dir.glob("*.md")):
        task_id = f.stem
        row = conn.execute("SELECT done_at FROM claude_tasks WHERE task_id = ?", (task_id,)).fetchone()
        if row is None or row[0] is not None:
            continue
        text = f.read_text(encoding="utf-8").strip()
        if not text:
            continue
        if enqueue(conn, f"claude:{task_id}", text):
            mark_done(conn, task_id)
            got.append(task_id)
    return got


def is_expired(task: dict, now: datetime) -> bool:
    return parse_utc(task["expires_at"]) <= now
