"""Gửi tin Telegram (HTML), tự chia tin dài hơn giới hạn 4096 ký tự."""

from __future__ import annotations

import html
import logging
import os

import requests

log = logging.getLogger(__name__)
LIMIT = 4000


def esc(text: object) -> str:
    return html.escape(str(text), quote=False)


def split_message(text: str, limit: int = LIMIT) -> list[str]:
    parts, cur = [], ""
    for line in text.split("\n"):
        while len(line) > limit:
            parts.append(line[:limit])
            line = line[limit:]
        if len(cur) + len(line) + 1 > limit:
            parts.append(cur.rstrip("\n"))
            cur = ""
        cur += line + "\n"
    if cur.strip():
        parts.append(cur.rstrip("\n"))
    return parts


class Telegram:
    def __init__(self, token: str | None = None, chat_id: str | None = None, session: requests.Session | None = None):
        self.token = (token if token is not None else os.environ.get("TELEGRAM_BOT_TOKEN", "")).strip()
        self.chat_id = (chat_id if chat_id is not None else os.environ.get("TELEGRAM_CHAT_ID", "")).strip()
        self.session = session or requests.Session()

    @property
    def enabled(self) -> bool:
        return bool(self.token and self.chat_id)

    def send(self, text: str) -> bool:
        if not self.enabled:
            log.info("Telegram chưa cấu hình, in ra thay vì gửi:\n%s", text)
            return False
        ok = True
        for part in split_message(text):
            try:
                data = {"chat_id": self.chat_id, "text": part, "parse_mode": "HTML",
                        "disable_web_page_preview": "true"}
                url = f"https://api.telegram.org/bot{self.token}/sendMessage"
                r = self.session.post(url, data=data, timeout=30)
                if r.status_code == 400:
                    # HTML không hợp lệ (vd văn bản do Claude viết): gửi lại dạng chữ thường.
                    data.pop("parse_mode")
                    r = self.session.post(url, data=data, timeout=30)
                good = r.status_code == 200 and r.json().get("ok", False)
            except requests.RequestException as e:
                log.error("Telegram lỗi mạng: %s", type(e).__name__)
                good = False
            if not good:
                # Không log URL để tránh lộ token.
                log.error("Telegram gửi thất bại (HTTP %s)", getattr(locals().get("r"), "status_code", "?"))
            ok &= good
        return ok
