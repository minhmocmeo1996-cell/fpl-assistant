"""Kết nối SQLite, áp schema, upsert tiện dụng."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from importlib import resources
from pathlib import Path
from typing import Iterable, Mapping

SCHEMA_VERSION = "1"


def connect(path: Path | str) -> sqlite3.Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    # Một file duy nhất (không WAL) để dễ lưu vào nhánh git `data`.
    conn.execute("PRAGMA journal_mode=DELETE")
    apply_schema(conn)
    return conn


def apply_schema(conn: sqlite3.Connection) -> None:
    sql = resources.files("fpl").joinpath("schema.sql").read_text(encoding="utf-8")
    conn.executescript(sql)
    set_meta(conn, "schema_version", SCHEMA_VERSION)
    conn.commit()


_columns_cache: dict[tuple[int, str], list[str]] = {}


def table_columns(conn: sqlite3.Connection, table: str) -> list[str]:
    key = (id(conn), table)
    if key not in _columns_cache:
        _columns_cache[key] = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
    return _columns_cache[key]


def upsert(conn: sqlite3.Connection, table: str, rows: Iterable[Mapping]) -> int:
    """INSERT OR REPLACE theo khóa chính. Bỏ qua khóa không có trong bảng (FPL hay thêm trường mới)."""
    cols = table_columns(conn, table)
    count = 0
    batch: list[tuple] = []
    for row in rows:
        batch.append(tuple(_clean(row.get(c)) for c in cols))
        count += 1
    if batch:
        placeholders = ",".join("?" * len(cols))
        conn.executemany(
            f"INSERT OR REPLACE INTO {table} ({','.join(cols)}) VALUES ({placeholders})", batch
        )
    return count


def _clean(v):
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, (dict, list)):
        import json

        return json.dumps(v, ensure_ascii=False, separators=(",", ":"))
    return v


def get_meta(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row[0] if row else None


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value))


def job_done(conn: sqlite3.Connection, job: str, key: str) -> bool:
    return conn.execute("SELECT 1 FROM job_state WHERE job = ? AND key = ?", (job, key)).fetchone() is not None


def mark_job(conn: sqlite3.Connection, job: str, key: str, detail: str = "") -> None:
    conn.execute(
        "INSERT OR REPLACE INTO job_state (job, key, done_at, detail) VALUES (?, ?, ?, ?)",
        (job, key, utcnow_iso(), detail),
    )


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()
