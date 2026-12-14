"""Gộp site/ + exports/ thành dist/ để deploy lên Cloudflare Pages.

Nếu dashboard.include_my_team = false thì bỏ đội của bạn và gợi ý khỏi brief.json.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fpl.config import load_settings  # noqa: E402


def main(out: Path = ROOT / "dist") -> int:
    settings = load_settings()
    exports = ROOT / "exports"
    if not (exports / "players.json").exists():
        print("Chưa có exports/players.json: chạy `python -m fpl daily` hoặc tải nhánh data trước")
        return 1
    shutil.rmtree(out, ignore_errors=True)
    shutil.copytree(ROOT / "site", out)
    data = out / "data"
    data.mkdir()
    brief = json.loads((exports / "brief.json").read_text(encoding="utf-8"))
    include = bool(settings.dashboard.get("include_my_team", False))
    if not include:
        brief.pop("my_team", None)
        brief.pop("advice", None)
    brief["include_my_team"] = include
    (data / "brief.json").write_text(json.dumps(brief, ensure_ascii=False), encoding="utf-8")
    for name in ("players.json", "price_history.json"):
        if (exports / name).exists():
            shutil.copy(exports / name, data / name)
    # Không cho máy tìm kiếm lập chỉ mục
    (out / "robots.txt").write_text("User-agent: *\nDisallow: /\n", encoding="utf-8")
    print(f"Đã build {out} (đội của bạn: {'có' if include else 'không'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
