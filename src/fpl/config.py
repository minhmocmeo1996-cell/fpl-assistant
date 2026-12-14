"""Đọc config/settings.yaml và biến môi trường."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SETTINGS = ROOT / "config" / "settings.yaml"


@dataclass(frozen=True)
class HttpSettings:
    min_interval_s: float = 0.15
    timeout_s: float = 30
    max_retries: int = 5
    backoff_base_s: float = 2
    updating_backoff_s: float = 60


@dataclass(frozen=True)
class Settings:
    timezone: str = "Asia/Ho_Chi_Minh"
    db_path: Path = ROOT / "data" / "fpl.sqlite"
    http: HttpSettings = field(default_factory=HttpSettings)
    manager_id: int | None = None
    model: dict = field(default_factory=dict)
    optimizer: dict = field(default_factory=dict)
    alerts: dict = field(default_factory=dict)
    dashboard: dict = field(default_factory=dict)
    scoring: dict = field(default_factory=dict)
    watchlist: list = field(default_factory=list)


def load_settings(path: Path | None = None) -> Settings:
    path = path or DEFAULT_SETTINGS
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    raw = raw or {}

    db_path = Path(os.environ.get("FPL_DB_PATH") or raw.get("db_path") or "data/fpl.sqlite")
    if not db_path.is_absolute():
        db_path = ROOT / db_path

    manager_raw = os.environ.get("FPL_MANAGER_ID", "").strip()
    manager_id = int(manager_raw) if manager_raw.isdigit() else None

    return Settings(
        timezone=raw.get("timezone", "Asia/Ho_Chi_Minh"),
        db_path=db_path,
        http=HttpSettings(**(raw.get("http") or {})),
        manager_id=manager_id,
        model=raw.get("model") or {},
        optimizer=raw.get("optimizer") or {},
        alerts=raw.get("alerts") or {},
        dashboard=raw.get("dashboard") or {},
        scoring=_load_yaml(path.parent / "scoring_rules.yaml"),
        watchlist=(_load_yaml(path.parent / "watchlist.yaml").get("players") or []),
    )


def _load_yaml(path: Path) -> dict:
    if not path.exists():
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
