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
from .jobs import run_daily, run_gw, status


def _write_summary(text: str) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fpl")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("daily", help="Snapshot hằng ngày (bootstrap, fixtures, đội của bạn)")
    gw = sub.add_parser("gw", help="Ingest các GW đã xong mà chưa xử lý (lần đầu = backfill)")
    gw.add_argument("--force", action="store_true", help="Chạy lại element-summary dù không có GW mới")
    sub.add_parser("status", help="In thống kê DB")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = load_settings()
    conn = db.connect(settings.db_path)

    if args.cmd == "status":
        print(json.dumps(status(conn), ensure_ascii=False, indent=2))
        return 0

    client = FplClient(settings.http)
    try:
        if args.cmd == "daily":
            res, _ = run_daily(client, conn, settings.manager_id)
        else:
            boot = client.bootstrap()
            res = run_gw(client, conn, boot, settings.manager_id, force=args.force)
    except FplUpdatingError as e:
        # Không coi là lỗi: lần chạy kế tiếp sẽ làm lại. Dữ liệu đã commit vẫn giữ.
        msg = f"FPL đang cập nhật, bỏ qua lần chạy này ({e})"
        logging.warning(msg)
        _write_summary(f"⏸️ {args.cmd}: {msg}")
        return 0

    line = res.summary()
    if settings.manager_id:
        line = line.replace(str(settings.manager_id), "<manager_id>")
    print(line)
    _write_summary(f"✅ `{line}`")
    return 0


if __name__ == "__main__":
    sys.exit(main())
