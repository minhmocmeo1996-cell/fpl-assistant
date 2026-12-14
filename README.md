# FPL Assistant

Hệ thống tự động thu thập, lưu trữ, xử lý dữ liệu Fantasy Premier League, gửi cảnh báo và bản tin chiến thuật qua Telegram.

## Trạng thái

- [x] Requirement v1.0 đã chốt, thiết kế D1–D4 đã duyệt
- [x] **B0** Kiểm thử rủi ro: FPL API từ GitHub Actions + Telegram
- [x] B1 Nền móng · B2 Ingest hằng ngày · B3 Ingest theo GW + backfill FDR
- [ ] B4 FDR + xP · B5 Optimizer · B6 Cảnh báo + bản tin dạng mẫu → **MVP**
- [ ] B7 Tác vụ Claude · B8 Dashboard (giai đoạn 1)

## GitHub Secrets cần có

| Tên | Ý nghĩa |
|---|---|
| `FPL_MANAGER_ID` | id đội FPL (số trong URL `fantasy.premierleague.com/entry/<id>/...`) |
| `TELEGRAM_BOT_TOKEN` | token bot từ @BotFather |
| `TELEGRAM_CHAT_ID` | chat_id của bạn với bot |

## Lệnh

```bash
pip install -e ".[dev]"
python -m fpl daily     # snapshot hằng ngày: bootstrap, fixtures, đội của bạn
python -m fpl gw        # ingest GW đã xong chưa xử lý (lần đầu tự backfill cả mùa)
python -m fpl status    # thống kê DB
pytest -q
```

## Workflow

| Workflow | Khi nào | Việc |
|---|---|---|
| `daily.yml` | 02:15 UTC (09:15 VN) hằng ngày + chạy tay | Tải DB từ nhánh `data` → `daily` → `gw` → lưu DB |
| `ci.yml` | mỗi lần push | Test; trên nhánh khác `main` chạy thật với FPL API (không ghi nhánh `data`) |
| `b0_smoke.yml` | chạy tay | Kiểm tra nhanh FPL API + Telegram |

DB lưu ở nhánh `data` (một file `fpl.sqlite.gz`, mỗi lần ghi đè để repo không phình). Mỗi lần chạy `daily.yml` còn giữ một bản sao lưu 7 ngày trong Artifacts.
