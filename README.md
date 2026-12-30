# Nhịp Trẻ Threads — Multi-Agent Content & Affiliate Engine

Hệ thống Multi-Agent tập trung vào **Threads Việt Nam + Telegram Channel**, tự động quét xu hướng đa chủ đề cho giới trẻ (**Giới trẻ, Đời sống, Công sở, Du lịch, Giải trí, Công nghệ**), ghép tự nhiên với kho deal Affiliate đa nền tảng (**Shopee, TikTok Shop, Lazada, CellphoneS, GITIHO, ELSA, Klook, Trip.com...**) và điều khiển trọn gói qua **Telegram Bot** dùng chung DB **Supabase Cloud**.

## Kiến trúc hệ thống

```text
[6 Nguồn RSS Đa Chủ Đề VN] + [Supabase curated_deals / curated_deals.json / AccessTrade / Shopee]
        │
        ▼
  Agent 1 (Scout)   ──► Chọn trend dễ tạo tranh luận trên Threads VN bằng Gemini 4 Helium (HIGH)
        │               Chống trùng tin, chống giảm giá ảo, kiểm tra link affiliate sống HTTP 200
        ▼
  Agent 2 (Editor)  ──► Viết bài Threads (thuần chữ, 0 icon, 0 link ở bài chính, không câu "mình để bên dưới")
        │               + Reply chuyển mạch tự nhiên sang deal khớp chủ đề (kèm điểm trừ thật)
        │               + Phiên bản ngắn đăng Telegram Channel bằng Gemini 4 Helium (MEDIUM)
        ▼
  Supabase Cloud DB ──► Đồng bộ 100% giữa GitHub Actions và Telegram Bot
        │
        ▼
  Telegram Bot      ──► Menu chọn chủ đề, dán link tự trích tên/giá/ghi chú, sửa thủ công & duyệt 1 chạm
        │
        ▼
  Agent 3 (Publish) ──► Threads Graph API (tự đăng bài chính → đợi FINISHED → tự reply link) + Telegram Channel
```

## Lệnh điều khiển ngay trong Telegram Bot

- `/menu` — Mở bảng điều khiển nút bấm chọn nhanh từng chủ đề (`Giới trẻ`, `Đời sống`, `Công sở`, `Du lịch`, `Giải trí`, `Công nghệ`).
- `/run` hoặc `/run du-lich` — Săn trend và tạo bản nháp Threads mới.
- `/latest` — Xem bản nháp mới nhất kèm nút `Đăng Threads`, `Đăng Threads + Telegram`, `Viết lại Threads`, `Chỉnh sửa thủ công`.
- `/adddeal <link>` (hoặc dán thẳng 1 link bất kỳ) — Tự động trích xuất **Tên sản phẩm, Giá bán, Ghi chú** và lưu vào Supabase Cloud.
- `/deals` / `/deldeal <ID>` — Quản lý kho deal đa nền tảng.
- `/edit` — Chỉnh sửa thủ công từng phần bài viết ngay trên điện thoại.
- `/stats` — Xem thống kê hoạt động.

## Chạy trên máy local

```powershell
uv sync --extra dev
uv run niche-engine check-config
uv run niche-engine run-post --topic gioi-tre --dry-run
uv run niche-engine serve-bot
```
