"""Dòng lệnh: python -m fpl {daily,gw,status}."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys

from . import db
from .client import FplClient, FplUpdatingError
from .config import load_settings
from .jobs import run_gw, status
from .pipeline import build_context, run_daily_pipeline, run_tick
from .telegram import Telegram
from .timeutil import utcnow


def _write_summary(text: str) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fpl")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("daily", help="Snapshot hằng ngày + mô hình + tin tổng hợp/bản tin + export")
    sub.add_parser("tick", help="Mỗi 2 giờ: chấn thương, GW mới xong, cảnh báo deadline, gửi tin chờ")
    plan = sub.add_parser("plan", help="In bản tin GW tới ra màn hình (không gửi)")
    plan.add_argument("--now", help="Giả lập thời điểm, ISO UTC (vd 2026-12-18T02:20:00Z)")
    bt = sub.add_parser("backtest", help="Backtest mô hình xP")
    bt.add_argument("--from-gw", type=int, default=6)
    bt.add_argument("--to-gw", type=int)
    gw = sub.add_parser("gw", help="Ingest các GW đã xong mà chưa xử lý (lần đầu = backfill)")
    gw.add_argument("--force", action="store_true", help="Chạy lại element-summary dù không có GW mới")
    sub.add_parser("status", help="In thống kê DB")
    so = sub.add_parser("send-outbox", help="Gửi bản tin Claude trong thư mục outbox qua Telegram")
    so.add_argument("--dir", required=True)
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = load_settings()
    conn = db.connect(settings.db_path)

    if args.cmd == "status":
        print(json.dumps(status(conn), ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "send-outbox":
        from pathlib import Path

        from .claude_queue import deliver_outbox, write_queue
        from .export import EXPORT_DIR
        from .pipeline import flush_outbox

        got = deliver_outbox(conn, Path(args.dir))
        sent = flush_outbox(conn, Telegram(), utcnow(), settings)
        write_queue(conn, utcnow(), EXPORT_DIR)
        print(json.dumps({"received": got, "sent": sent}, ensure_ascii=False))
        _write_summary(f"✅ outbox: nhận {got}, gửi {sent}")
        return 0
    if args.cmd == "plan":
        from . import report
        from .timeutil import parse_utc

        ctx = build_context(conn, settings, parse_utc(args.now) if args.now else utcnow())
        print(report.bulletin(ctx) if ctx else "Không có GW tới")
        return 0
    if args.cmd == "backtest":
        from .models.backtest import run_backtest

        season = db.get_meta(conn, "season_current")
        last = args.to_gw or conn.execute(
            "SELECT MAX(gw) FROM gameweeks WHERE season = ? AND finished = 1", (season,)).fetchone()[0]
        r = run_backtest(conn, season, list(range(args.from_gw, last + 1)), settings.model, settings.scoring)
        print(json.dumps(r, ensure_ascii=False, indent=1))
        _write_summary("## Backtest xP\n```json\n" + json.dumps({k: v for k, v in r.items() if k != "by_gw"},
                                                                 ensure_ascii=False, indent=1) + "\n```")
        return 0

    client = FplClient(settings.http)
    try:
        tg = Telegram()
        if args.cmd == "daily":
            res = run_daily_pipeline(client, conn, settings, tg, utcnow())
        elif args.cmd == "tick":
            res = run_tick(client, conn, settings, tg, utcnow())
        else:
            boot = client.bootstrap()
            res = run_gw(client, conn, boot, settings.manager_id, force=args.force).detail
    except FplUpdatingError as e:
        # Không coi là lỗi: lần chạy kế tiếp sẽ làm lại. Dữ liệu đã commit vẫn giữ.
        msg = f"FPL đang cập nhật, bỏ qua lần chạy này ({e})"
        logging.warning(msg)
        _write_summary(f"⏸️ {args.cmd}: {msg}")
        return 0

    line = f"[{args.cmd}] " + json.dumps(res, ensure_ascii=False, default=str)
    if settings.manager_id:
        line = line.replace(str(settings.manager_id), "<manager_id>")
    print(line)
    _write_summary(f"✅ `{line}`")
    return 0


if __name__ == "__main__":
    sys.exit(main())
