# FPL Assistant

Hệ thống tự động thu thập, lưu trữ, xử lý dữ liệu Fantasy Premier League, gửi cảnh báo và bản tin chiến thuật qua Telegram.

## Trạng thái

- [x] Requirement v1.0 đã chốt, thiết kế D1–D4 đã duyệt
- [x] **B0** Kiểm thử rủi ro: FPL API từ GitHub Actions + Telegram
- [x] B1 Nền móng · B2 Ingest hằng ngày · B3 Ingest theo GW + backfill FDR
- [x] B4 FDR + xP · B5 Optimizer · B6 Cảnh báo + bản tin dạng mẫu → **MVP**
- [x] B7 Tác vụ Claude (scheduled task trên gói Pro) · B8 Dashboard (Cloudflare Pages)
- [x] Giai đoạn 1.5: lệnh tra cứu Telegram qua Cloudflare Worker
- [ ] Giai đoạn 2: MCP

## GitHub Secrets cần có

| Tên | Ý nghĩa |
|---|---|
| `FPL_MANAGER_ID` | id đội FPL (số trong URL `fantasy.premierleague.com/entry/<id>/...`) |
| `TELEGRAM_BOT_TOKEN` | token bot từ @BotFather |
| `TELEGRAM_CHAT_ID` | chat_id của bạn với bot |
| `CLOUDFLARE_API_TOKEN` | (tuỳ chọn, B8) token quyền *Cloudflare Pages: Edit* |
| `CLOUDFLARE_ACCOUNT_ID` | (tuỳ chọn, B8) Account ID Cloudflare |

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
| `send_outbox.yml` | push vào nhánh `claude/outbox` | Gửi bản tin Claude viết (`outbox/*.md`) qua Telegram, đánh dấu tác vụ xong |
| `deploy_site.yml` | sau mỗi lần `Daily snapshot` thành công + chạy tay | Build `dist/` từ `site/` + exports, deploy Cloudflare Pages (bỏ qua nếu thiếu secret) |
| `deploy_bot.yml` | push vào `worker/**` trên `main` + chạy tay | Test, deploy Worker `fpl-bot`, đăng ký webhook + menu lệnh Telegram |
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

## Tác vụ Claude (B7)

- `daily` ghi hàng đợi `exports/claude_queue.json` lên nhánh `data`: `pre_deadline` (deadline còn 12–48 giờ), `post_gw` (sau khi tổng kết vòng), `midweek` (chỉ khi có biến động: chấn thương, giá).
- Scheduled task của Claude Code (10:23 giờ VN hằng ngày, gói Pro) làm theo `claude/TASK.md`: đọc hàng đợi, nếu không có việc thì dừng; nếu có thì đọc `brief.json`, viết `outbox/<task_id>.md`, push lên nhánh `claude/outbox`.
- `send_outbox.yml` gửi bản tin qua Telegram. Nếu Claude không chạy, bản tin dạng mẫu của Python vẫn được gửi như cũ.

## Dashboard (B8)

- Mã nguồn tĩnh trong `site/` (không CDN, mobile-first, có dark mode): Scouting, Lịch FDR, Đội tôi.
- Xem thử cục bộ: `python -m fpl daily` (hoặc `bash scripts/db_sync.sh pull`) → `python scripts/build_site.py` → `python -m http.server -d dist`.
- Site công khai (không khoá). Không có token, chat_id hay manager_id trên web. Muốn khoá lại: khôi phục `functions/_middleware.js` từ lịch sử git (Basic Auth, secret `DASH_PASSWORD`).
- `dashboard.include_my_team: false` (mặc định): không đưa đội và gợi ý lên web. Bật `true` thì đội, bank, chip và gợi ý của bạn hiện công khai trên web.

## Lệnh tra cứu Telegram (giai đoạn 1.5)

`/doi` · `/goiy` · `/chip [wc|fh]` · `/cauthu <tên>` · `/top [GKP|DEF|MID|FWD] [giá tối đa]` · `/lich [đội]` · `/deadline` · `/help`

- Telegram → Cloudflare Worker `worker/` (miễn phí 100k request/ngày) → đọc `brief.json`, `players.json` trên dashboard → trả lời ngay trong phản hồi webhook. Worker **không giữ token bot**.
- Bảo vệ: Telegram gửi kèm `WEBHOOK_SECRET` (sha256 của token, tạo trong workflow); Worker chỉ trả lời chat có id = `TELEGRAM_CHAT_ID`.
- Token Cloudflare cần thêm quyền **Account → Workers Scripts → Edit**; tài khoản phải có subdomain `workers.dev`.
- Dữ liệu cập nhật theo dashboard (sau mỗi lần daily). Test: `cd worker && npm test`.

## Kế hoạch chip

`src/fpl/chips.py`: thử mọi cách xếp chip còn lại vào 5 GW tới (mỗi GW tối đa 1 chip), mô phỏng đội qua từng GW
(Wildcard = đội tối ưu cho các GW còn lại, Free Hit = đội tối ưu riêng 1 GW, BB = cộng dự bị, TC = cộng captain lần nữa),
so với không dùng chip. Chip hết hạn trong tầm nhìn luôn được xếp; chip còn hạn chỉ xếp khi lợi ích ≥ `chip_thresholds`.
Lịch chênh nhau < `chip_tie_xp` (mặc định 1 xP) coi như ngang nhau → ưu tiên giữ Free Hit/BB/TC muộn.
Kết quả có trong bản tin, tin tổng hợp, cảnh báo deadline, lệnh `/chip` và tab Đội tôi (kèm đội nháp Wildcard/Free Hit).
