"""Đăng ký webhook + menu lệnh cho bot Telegram (giai đoạn 1.5).

Đọc từ biến môi trường: TELEGRAM_BOT_TOKEN, WEBHOOK_URL, WEBHOOK_SECRET.
Không in token hay URL có token ra log.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

COMMANDS = [
    ("doi", "Đội của tôi + đội hình gợi ý GW tới"),
    ("goiy", "Gợi ý transfer, captain, chip"),
    ("cauthu", "Tra cầu thủ, ví dụ /cauthu saka"),
    ("top", "Top xP 5 GW, ví dụ /top mid 8.5"),
    ("lich", "Lịch FDR, ví dụ /lich ars"),
    ("chip", "Kế hoạch chip, /chip wc hoặc /chip fh xem đội nháp"),
    ("deadline", "Deadline GW tới"),
    ("help", "Danh sách lệnh"),
]


def call(token: str, method: str, payload: dict) -> dict:
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/{method}",
        data=json.dumps(payload).encode(),
        headers={"content-type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        return {"ok": False, "description": f"HTTP {e.code}: {e.read().decode(errors='replace')[:200]}"}
    except urllib.error.URLError as e:
        return {"ok": False, "description": f"network: {e.reason}"}


def main() -> int:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    url = os.environ.get("WEBHOOK_URL", "").rstrip("/")
    secret = os.environ.get("WEBHOOK_SECRET", "")
    if not (token and url.startswith("https://") and secret):
        print("Thiếu TELEGRAM_BOT_TOKEN / WEBHOOK_URL / WEBHOOK_SECRET")
        return 1
    steps = [
        ("setWebhook", {"url": url + "/", "secret_token": secret, "allowed_updates": ["message"],
                        "drop_pending_updates": True, "max_connections": 5}),
        ("setMyCommands", {"commands": [{"command": c, "description": d} for c, d in COMMANDS]}),
    ]
    failed = False
    for method, payload in steps:
        res = call(token, method, payload)
        print(f"{method}: ok={res.get('ok')} {res.get('description', '')}")
        failed |= not res.get("ok")
    info = call(token, "getWebhookInfo", {}).get("result", {})
    print("webhook:", json.dumps({k: info.get(k) for k in ("pending_update_count", "last_error_message", "last_error_date")}))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
