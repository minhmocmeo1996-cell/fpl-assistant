# FPL Assistant

Hệ thống tự động thu thập, lưu trữ, xử lý dữ liệu Fantasy Premier League, gửi cảnh báo và bản tin chiến thuật qua Telegram.

## Trạng thái

- [x] Requirement v1.0 đã chốt, thiết kế D1–D4 đã duyệt
- [x] **B0** Kiểm thử rủi ro: FPL API từ GitHub Actions + Telegram
- [x] B1 Nền móng · B2 Ingest hằng ngày · B3 Ingest theo GW + backfill FDR
- [x] B4 FDR + xP · B5 Optimizer · B6 Cảnh báo + bản tin dạng mẫu → **MVP**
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
python -m fpl daily     # snapshot + GW mới xong + mô hình + tin tổng hợp/bản tin + export
python -m fpl tick      # chấn thương mới, GW mới xong, cảnh báo deadline, gửi tin đang chờ
python -m fpl plan      # in bản tin GW tới (không gửi). --now 2026-12-18T02:20:00Z để giả lập thời điểm
python -m fpl backtest  # đo sai số mô hình xP trên các GW đã qua
python -m fpl gw --force  # ingest lại element-summary của mọi cầu thủ
python -m fpl status    # thống kê DB
pytest -q
```

## Workflow

| Workflow | Khi nào | Việc |
|---|---|---|
| `daily.yml` | 02:15 UTC (09:15 VN) hằng ngày + chạy tay | Tải DB → `daily` → lưu DB. Gửi tin tổng hợp; gửi bản tin khi deadline còn 12–40 giờ |
| `tick.yml` | mỗi 2 giờ (phút 45) + chạy tay | Tải DB → `tick` → lưu DB. Chấn thương cầu thủ trong đội, tổng kết sau vòng, cảnh báo 1–3 giờ trước deadline |
| `ci.yml` | mỗi lần push | Test; trên nhánh khác `main` chạy thật với FPL API (không ghi nhánh `data`) |
| `b0_smoke.yml` | chạy tay | Kiểm tra nhanh FPL API + Telegram |

DB lưu ở nhánh `data` (`fpl.sqlite.gz` + `exports/brief.json`, `exports/players.json`; mỗi lần ghi đè để repo không phình). Mỗi lần chạy `daily.yml` còn giữ một bản sao lưu 7 ngày trong Artifacts.

## Cấu hình

- `config/settings.yaml`: tầm nhìn và trọng số xP, trộn FDR, ngưỡng hit/giữ FT, ngưỡng chip, giờ yên lặng.
  Điền `model.europe_teams` (short_name, vd `[ARS, LIV]`) để tính thêm rủi ro xoay tua do đá cúp châu Âu.
  Điền `optimizer.free_transfers_override` nếu số FT hệ thống tính khác với app.
- `config/watchlist.yaml`: cầu thủ theo dõi giá/chấn thương ngoài đội.
- `config/scoring_rules.yaml`: luật điểm mùa này (đã đối chiếu với dữ liệu explain của FPL).

## Mô hình

- **FDR**: sức mạnh công/thủ từ xG 8 trận gần nhất (điều chỉnh sân và đối thủ), trộn với FDR của FPL
  (50% tự tính từ GW15, +3%/GW, tối đa 80%).
- **xP**: điểm ra sân + (bàn × xG + 3 × xA) theo đối thủ + sạch lưới/thủng lưới (Poisson) + DefCon + bonus + cứu thua.
  Backtest GW6–14: MAE 1,81 so với 1,90 của mốc "điểm TB 5 vòng"; top 20 mỗi vòng đạt 4,74 điểm thật so với 4,03.
- **Optimizer**: transfer 0/1/2 trong top ứng viên mỗi vị trí; hit chỉ khi lợi thêm > 6 xP/hit; giữ FT khi lợi < 1,5 xP.
