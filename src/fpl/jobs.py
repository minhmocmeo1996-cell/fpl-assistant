"""Các job chạy theo lịch. Mọi job đều idempotent: chạy lại cùng ngày/cùng GW không sinh dữ liệu trùng."""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone

from . import db
from .client import FplClient, FplNotFoundError
from .ingest.bootstrap import current_gw, ingest_bootstrap, season_from_bootstrap
from .ingest.entry import ingest_entry, ingest_history, ingest_picks, ingest_transfers
from .ingest.fixtures import ingest_fixtures
from .ingest.players import ingest_element_summary, ingest_live

log = logging.getLogger(__name__)


@dataclass
class JobResult:
    job: str
    season: str = ""
    gw: int | None = None
    detail: dict = field(default_factory=dict)

    def summary(self) -> str:
        parts = [f"{k}={v}" for k, v in self.detail.items()]
        return f"[{self.job}] season={self.season} gw={self.gw} " + " ".join(parts)


def run_daily(
    client: FplClient, conn: sqlite3.Connection, manager_id: int | None, now: datetime | None = None
) -> tuple[JobResult, dict]:
    """Snapshot hằng ngày: bootstrap, fixtures, đội của bạn. Trả về cả bootstrap để job sau dùng lại."""
    now = now or datetime.now(timezone.utc)
    snapshot_date = now.date().isoformat()
    captured_at = now.replace(microsecond=0).isoformat()

    boot = client.bootstrap()
    season = ingest_bootstrap(conn, boot, snapshot_date, captured_at)
    gw = current_gw(boot)
    db.set_meta(conn, "season_current", season)
    if gw and db.get_meta(conn, f"tracking_start_gw:{season}") is None:
        db.set_meta(conn, f"tracking_start_gw:{season}", str(gw))

    n_fx = ingest_fixtures(conn, season, client.fixtures(), captured_at)

    detail: dict = {"date": snapshot_date, "players": len(boot["elements"]), "fixtures": n_fx}
    if manager_id:
        entry = client.entry(manager_id)
        ingest_entry(conn, season, manager_id, entry, snapshot_date)
        ingest_history(conn, season, manager_id, client.entry_history(manager_id))
        detail["transfers"] = ingest_transfers(conn, season, manager_id, client.entry_transfers(manager_id))
        if gw:
            # GW hiện tại = deadline đã qua, đội hình đã khóa.
            detail["picks"] = ingest_picks(conn, season, manager_id, gw, client.entry_picks(manager_id, gw))
        detail["team"] = entry.get("name")
    else:
        detail["manager"] = "bỏ qua (chưa có FPL_MANAGER_ID)"

    db.mark_job(conn, "daily", f"{season}:{snapshot_date}")
    conn.commit()
    return JobResult("daily", season, gw, detail), boot


def pending_gws(conn: sqlite3.Connection, boot: dict) -> list[int]:
    season = season_from_bootstrap(boot)
    done = [e["id"] for e in boot["events"] if e.get("finished") and e.get("data_checked")]
    return [g for g in sorted(done) if not db.job_done(conn, "gw", f"{season}:{g}")]


def run_gw(
    client: FplClient,
    conn: sqlite3.Connection,
    boot: dict,
    manager_id: int | None,
    force: bool = False,
    commit_every: int = 100,
) -> JobResult:
    """Ingest sau vòng: element-summary của mọi cầu thủ (thống kê từng trận) + event/live các GW mới xong.

    Lần chạy đầu sẽ thấy mọi GW đã xong là 'chờ xử lý', nên tự backfill GW1..hiện tại cho FDR.
    """
    season = season_from_bootstrap(boot)
    pending = pending_gws(conn, boot)
    result = JobResult("gw", season, current_gw(boot), {"pending": pending})
    if not pending and not force:
        result.detail["action"] = "không có GW mới"
        return result

    ids = [p["id"] for p in boot["elements"]]
    rows = missing = 0
    for i, pid in enumerate(ids, 1):
        try:
            rows += ingest_element_summary(conn, season, pid, client.element_summary(pid))
        except FplNotFoundError:
            missing += 1
        if i % commit_every == 0:
            conn.commit()
            log.info("element-summary %d/%d", i, len(ids))
    conn.commit()

    start = int(db.get_meta(conn, f"tracking_start_gw:{season}") or 0)
    live_rows = picks = 0
    for gw in pending:
        live_rows += ingest_live(conn, season, gw, client.event_live(gw))
        if manager_id and gw >= start:
            picks += ingest_picks(conn, season, manager_id, gw, client.entry_picks(manager_id, gw))
        db.mark_job(conn, "gw", f"{season}:{gw}")
    conn.commit()

    result.detail.update(
        {"players": len(ids), "fixture_rows": rows, "missing": missing, "live_rows": live_rows, "picks": picks,
         "requests": client.request_count}
    )
    return result


def status(conn: sqlite3.Connection) -> dict:
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}
    last = conn.execute("SELECT MAX(snapshot_date) FROM player_daily").fetchone()[0]
    days = conn.execute("SELECT COUNT(DISTINCT snapshot_date) FROM player_daily").fetchone()[0]
    gws = [r[0] for r in conn.execute("SELECT key FROM job_state WHERE job='gw' ORDER BY done_at")]
    return {"counts": counts, "last_snapshot": last, "snapshot_days": days, "gw_done": gws}
