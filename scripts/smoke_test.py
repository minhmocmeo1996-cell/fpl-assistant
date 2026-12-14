"""B0 - Kiểm thử rủi ro: FPL API có gọi được từ GitHub Actions không, Telegram có gửi được không.

Chỉ dùng thư viện chuẩn của Python để không phụ thuộc gì khi chạy thử.

Biến môi trường (lấy từ GitHub Secrets, đều không bắt buộc):
  FPL_MANAGER_ID       id đội FPL của bạn
  TELEGRAM_BOT_TOKEN   token bot lấy từ @BotFather
  TELEGRAM_CHAT_ID     chat_id của bạn
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://fantasy.premierleague.com/api"
UA = "Mozilla/5.0 (compatible; fpl-assistant/0.1)"


def get_json(url: str, retries: int = 4) -> tuple[dict | list, float]:
    """GET JSON, retry với backoff khi lỗi mạng, 429 hoặc 5xx (FPL trả 503 lúc đang cập nhật)."""
    delay = 2.0
    for attempt in range(1, retries + 1):
        start = time.monotonic()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = resp.read()
            return json.loads(body), time.monotonic() - start
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or attempt == retries:
                raise
            print(f"  ! HTTP {e.code} tại {url}, thử lại sau {delay:.0f}s ({attempt}/{retries})")
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt == retries:
                raise
            print(f"  ! Lỗi mạng {e} tại {url}, thử lại sau {delay:.0f}s ({attempt}/{retries})")
        time.sleep(delay)
        delay *= 2
    raise RuntimeError("unreachable")


def send_telegram(text: str) -> bool:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("- Telegram: bỏ qua (chưa có TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID)")
        return True
    data = urllib.parse.urlencode({"chat_id": chat_id, "text": text}).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            ok = json.loads(resp.read()).get("ok", False)
    except urllib.error.HTTPError as e:
        # Không in URL để tránh lộ token trong log.
        print(f"- Telegram: LỖI HTTP {e.code} - kiểm tra lại token và chat_id")
        return False
    print(f"- Telegram: {'OK' if ok else 'LỖI'}")
    return ok


def main() -> int:
    lines: list[str] = []
    failed = False

    def check(name: str, url: str):
        nonlocal failed
        try:
            data, secs = get_json(url)
            lines.append(f"OK   {name} ({secs:.1f}s)")
            return data
        except Exception as e:  # noqa: BLE001 - smoke test cần ghi nhận mọi lỗi
            failed = True
            lines.append(f"FAIL {name}: {type(e).__name__} {e}")
            return None

    boot = check("bootstrap-static", f"{BASE}/bootstrap-static/")
    gw = None
    if boot:
        events = boot["events"]
        current = next((e for e in events if e.get("is_current")), None)
        nxt = next((e for e in events if e.get("is_next")), None)
        gw = current["id"] if current else None
        lines.append(f"     {len(boot['elements'])} cầu thủ, {len(boot['teams'])} đội, GW hiện tại = {gw}")
        if nxt:
            lines.append(f"     Deadline GW{nxt['id']}: {nxt['deadline_time']} (UTC)")
        sample = boot["elements"][0]
        has_defcon = "defensive_contribution" in sample
        has_xgi = "expected_goal_involvements" in sample
        lines.append(f"     Trường xGI: {'có' if has_xgi else 'KHÔNG'} | defensive_contribution: {'có' if has_defcon else 'không'}")
        chips = boot.get("chips")
        if chips:
            lines.append("     Chips: " + ", ".join(f"{c['name']}(GW{c['start_event']}-{c['stop_event']})" for c in chips))

    fixtures = check("fixtures", f"{BASE}/fixtures/")
    if fixtures is not None:
        lines.append(f"     {len(fixtures)} trận trong mùa")

    if gw:
        live = check(f"event/{gw}/live", f"{BASE}/event/{gw}/live/")
        if live:
            lines.append(f"     {len(live['elements'])} cầu thủ có dữ liệu live")
        if boot:
            pid = boot["elements"][0]["id"]
            check(f"element-summary/{pid}", f"{BASE}/element-summary/{pid}/")

    manager_id = os.environ.get("FPL_MANAGER_ID", "").strip()
    if manager_id:
        entry = check("entry/{manager_id}", f"{BASE}/entry/{manager_id}/")
        if entry:
            lines.append(f"     Đội: {entry.get('name')} | điểm: {entry.get('summary_overall_points')}")
        check("entry/{manager_id}/history", f"{BASE}/entry/{manager_id}/history/")
        if gw:
            check(f"entry/{{manager_id}}/event/{gw}/picks", f"{BASE}/entry/{manager_id}/event/{gw}/picks/")
        check("entry/{manager_id}/transfers", f"{BASE}/entry/{manager_id}/transfers/")
    else:
        lines.append("SKIP entry/* (chưa có FPL_MANAGER_ID)")

    report = "\n".join(lines)
    print(report)

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as f:
            f.write("## B0 smoke test\n```\n" + report + "\n```\n")

    status = "❌ CÓ LỖI" if failed else "✅ THÀNH CÔNG"
    tg_ok = send_telegram(f"FPL Assistant - B0 smoke test: {status}\n\n{report}")

    return 1 if failed or not tg_ok else 0


if __name__ == "__main__":
    sys.exit(main())
