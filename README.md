# Nhịp Trẻ Threads — Multi-Agent Threads Content & Affiliate Engine

Hệ thống Multi-Agent tập trung 100% vào **Threads Việt Nam (`@hoanghieu7074`)**, tự động săn xu hướng đa chủ đề cho giới trẻ (**Giới trẻ, Đời sống, Công sở, Du lịch, Giải trí, Công nghệ**), ghép tự nhiên với kho deal Affiliate đa nền tảng (**Shopee, TikTok Shop, Lazada, CellphoneS, GITIHO, ELSA, Klook, Trip.com...**) và điều khiển **24/7 trên Cloud** qua **Telegram Bot Webhook (Supabase Edge Function)** — chi phí vận hành **\$0/tháng**.

## Kiến trúc Cloud 24/7 (v0.4.0)

```text
[6 Nguồn RSS Đa Chủ Đề VN] + [Supabase curated_deals (Shopee, TikTok, Klook, Trip, ELSA, GITIHO, CellphoneS...)]
        │
        ▼
  Agent 1 (Scout)   ──► Chọn trend dễ tạo tranh luận trên Threads VN bằng Gemini 4 Helium (HIGH)
        │               Batch check trùng tin 1 query, lọc giá ảo, cộng điểm ưu tiên deal khớp chủ đề
        ▼
  Agent 2 (Editor)  ──► Viết bài Threads thuần chữ (0 icon, 0 link ở bài chính, không câu "mình để bên dưới")
        │               + Reply chuyển mạch tự nhiên sang 1 deal khớp chủ đề (kèm điểm trừ thật)
        │               bằng Gemini 4 Helium (MEDIUM)
        ▼
  Supabase Cloud    ──► Postgres (RLS + revoke anon/auth) + Edge Function `telegram-bot` (Webhook 24/7)
        │               + GitHub Actions tạo bài tự động & tự gia hạn Threads Token 60 ngày mỗi 20 ngày
        ▼
  Telegram Remote   ──► Menu 6 chủ đề, dán link tự trích tên/giá/ghi chú, sửa tay, duyệt 1 chạm 24/7
        │
        ▼
  Agent 3 (Publish) ──► Threads Graph API:
                        - "Đăng Threads + Reply" (bài chính → chờ FINISHED → tự reply gắn link)
                        - "Đăng bài sạch (0 link)" (chỉ đăng bài chính để giữ reach tự nhiên)
```

## Lệnh điều khiển ngay trong Telegram Bot (chạy 24/7 không cần bật PC)

- `/menu` — Mở bảng điều khiển nút bấm chọn nhanh 6 chủ đề (`Giới trẻ`, `Đời sống`, `Công sở`, `Du lịch`, `Giải trí`, `Công nghệ`).
- `/run` hoặc `/run du-lich` — Săn trend và tạo bản nháp Threads mới (tự ưu tiên deal khớp chủ đề).
- `/latest` — Xem bản nháp mới nhất kèm nút `Đăng Threads + Reply`, `Đăng bài sạch (0 link)`, `Viết lại góc khác`, `Sửa Threads Main`, `Sửa Threads Reply`.
- `/adddeal <link>` (hoặc dán thẳng 1 link bất kỳ vào chat) — Tự động trích xuất **Tên sản phẩm, Giá bán, Ghi chú** và lưu vào Supabase Cloud.
- `/deals` / `/deldeal <ID>` — Quản lý kho deal đa nền tảng.
- `/edit` — Chỉnh sửa thủ công bài Threads trước khi đăng.
- `/stats` — Xem thống kê hoạt động & hạn Threads Token.

## CLI & GitHub Actions

- `uv run niche-engine run-post [--topic du-lich]` — Chạy pipeline tạo bản nháp Threads.
- `uv run niche-engine publish <draft_id> [--target threads|threads_clean]` — Đăng bản nháp lên Threads.
- `uv run niche-engine refresh-threads-token` — Gia hạn Threads Access Token 60 ngày & lưu vào Supabase `runtime_config` (chạy tự động qua `.github/workflows/refresh_threads_token.yml` ngày 1 & 20 hằng tháng).
- `uv run niche-engine serve-bot` — Chế độ polling dự phòng trên máy cục bộ (không cần dùng khi Webhook Cloud đang bật).
