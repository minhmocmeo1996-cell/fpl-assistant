# FPL Assistant

Hệ thống tự động thu thập, lưu trữ, xử lý dữ liệu Fantasy Premier League, gửi cảnh báo và bản tin chiến thuật qua Telegram.

## Trạng thái

- [x] Requirement v1.0 đã chốt, thiết kế D1–D4 đã duyệt
- [ ] **B0** Kiểm thử rủi ro: FPL API từ GitHub Actions + Telegram
- [ ] B1 Nền móng · B2 Ingest hằng ngày · B3 Ingest theo GW + backfill FDR
- [ ] B4 FDR + xP · B5 Optimizer · B6 Cảnh báo + bản tin dạng mẫu → **MVP**
- [ ] B7 Tác vụ Claude · B8 Dashboard (giai đoạn 1)

## GitHub Secrets cần có

| Tên | Ý nghĩa |
|---|---|
| `FPL_MANAGER_ID` | id đội FPL (số trong URL `fantasy.premierleague.com/entry/<id>/...`) |
| `TELEGRAM_BOT_TOKEN` | token bot từ @BotFather |
| `TELEGRAM_CHAT_ID` | chat_id của bạn với bot |

## Chạy B0

Actions → **B0 smoke test** → Run workflow. Kết quả hiện trong Summary của lần chạy và được gửi về Telegram.
