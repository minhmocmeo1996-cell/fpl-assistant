"""HTTP client cho FPL API: giới hạn tốc độ, retry có backoff, xử lý lúc FPL đang cập nhật."""

from __future__ import annotations

import logging
import time
from typing import Any, Callable

import requests

from .config import HttpSettings

log = logging.getLogger(__name__)

BASE_URL = "https://fantasy.premierleague.com/api"
USER_AGENT = "Mozilla/5.0 (compatible; fpl-assistant/0.1)"
RETRY_STATUS = {429, 500, 502, 503, 504}


class FplError(RuntimeError):
    pass


class FplUpdatingError(FplError):
    """FPL đang cập nhật dữ liệu (thường quanh deadline và sau vòng đấu). Job nên dừng êm và chạy lại sau."""


class FplNotFoundError(FplError):
    pass


def _is_updating(resp: requests.Response) -> bool:
    try:
        text = resp.text[:500].lower()
    except Exception:  # noqa: BLE001
        return False
    return "being updated" in text


class FplClient:
    def __init__(
        self,
        settings: HttpSettings | None = None,
        session: requests.Session | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.s = settings or HttpSettings()
        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
        self._sleep = sleep
        self._clock = clock
        self._last_request = -1e9
        self.request_count = 0

    def _throttle(self) -> None:
        wait = self.s.min_interval_s - (self._clock() - self._last_request)
        if wait > 0:
            self._sleep(wait)
        self._last_request = self._clock()

    def get(self, path: str) -> Any:
        url = f"{BASE_URL}/{path.strip('/')}/"
        delay = self.s.backoff_base_s
        updating = False
        last_error: str = ""
        for attempt in range(1, self.s.max_retries + 1):
            self._throttle()
            self.request_count += 1
            try:
                resp = self.session.get(url, timeout=self.s.timeout_s)
            except requests.RequestException as e:
                last_error = f"{type(e).__name__}: {e}"
            else:
                if resp.status_code == 200:
                    try:
                        return resp.json()
                    except ValueError:
                        updating = _is_updating(resp)
                        last_error = "200 nhưng không phải JSON"
                elif resp.status_code == 404:
                    raise FplNotFoundError(url)
                elif resp.status_code in RETRY_STATUS:
                    updating = _is_updating(resp)
                    last_error = f"HTTP {resp.status_code}"
                    retry_after = resp.headers.get("Retry-After", "")
                    if retry_after.isdigit():
                        delay = max(delay, float(retry_after))
                else:
                    raise FplError(f"HTTP {resp.status_code} tại {url}")

            if attempt == self.s.max_retries:
                break
            wait = max(delay, self.s.updating_backoff_s) if updating else delay
            log.warning("%s tại %s, thử lại sau %.0fs (%d/%d)", last_error, url, wait, attempt, self.s.max_retries)
            self._sleep(wait)
            delay *= 2

        if updating:
            raise FplUpdatingError(f"FPL đang cập nhật: {url}")
        raise FplError(f"Hết lượt thử ({last_error}) tại {url}")

    # --- Endpoint ---------------------------------------------------------
    def bootstrap(self) -> dict:
        return self.get("bootstrap-static")

    def fixtures(self) -> list[dict]:
        return self.get("fixtures")

    def element_summary(self, player_id: int) -> dict:
        return self.get(f"element-summary/{player_id}")

    def event_live(self, gw: int) -> dict:
        return self.get(f"event/{gw}/live")

    def entry(self, manager_id: int) -> dict:
        return self.get(f"entry/{manager_id}")

    def entry_history(self, manager_id: int) -> dict:
        return self.get(f"entry/{manager_id}/history")

    def entry_picks(self, manager_id: int, gw: int) -> dict:
        return self.get(f"entry/{manager_id}/event/{gw}/picks")

    def entry_transfers(self, manager_id: int) -> list[dict]:
        return self.get(f"entry/{manager_id}/transfers")
