# Nhịp Trẻ Threads — Multi-Agent Threads Content & Affiliate Engine

Hệ thống Multi-Agent tập trung 100% vào **Threads Việt Nam (`@hoanghieu7074`)**, tự động săn xu hướng đa chủ đề cho giới trẻ (**Giới trẻ, Đời sống, Công sở, Du lịch, Giải trí, Công nghệ**), ghép tự nhiên với kho deal Affiliate đa nền tảng (**Shopee, TikTok Shop, Lazada, CellphoneS, GITIHO, ELSA, Klook, Trip.com...**) và điều khiển duyệt/sửa trực tiếp qua **Telegram Bot cá nhân** trên nền **Supabase Cloud**.

## Kiến trúc tinh gọn (v0.3.0)

```text
[6 Nguồn RSS Đa Chủ Đề VN] + [Supabase curated_deals / curated_deals.json / AccessTrade / Shopee]
        │
        ▼
  Agent 1 (Scout)   ──► Chọn trend dễ tạo tranh luận trên Threads VN bằng Gemini 4 Helium (HIGH)
        │               Chống trùng tin, theo dõi lịch sử giá, kiểm tra link sống HTTP 200
        ▼
  Agent 2 (Editor)  ──► Viết bài Threads thuần chữ (0 icon, 0 link ở bài chính, không câu "mình để bên dưới")
        │               + Reply chuyển mạch tự nhiên sang 1 deal khớp chủ đề (kèm điểm trừ thật)
        │               bằng Gemini 4 Helium (MEDIUM)
        ▼
  Supabase Cloud DB ──► Đồng bộ 100% giữa GitHub Actions và Telegram Control Bot
        │
        ▼
  Telegram Remote   ──► Menu chọn chủ đề, dán link tự trích tên/giá/ghi chú, sửa tay & bấm duyệt 1 chạm
        │
        ▼
  Agent 3 (Publish) ──► Threads Graph API (đăng bài chính → chờ FINISHED → tự reply gắn link)
```

## Lệnh điều khiển ngay trong Telegram Bot

- `/menu` — Mở bảng điều khiển nút bấm chọn nhanh 6 chủ đề (`Giới trẻ`, `Đời sống`, `Công sở`, `Du lịch`, `Giải trí`, `Công nghệ`).
- `/run` hoặc `/run du-lich` — Săn trend và tạo bản nháp Threads mới.
- `/latest` — Xem bản nháp mới nhất kèm nút `Đăng lên Threads`, `Viết lại góc khác`, `Sửa Threads Main`, `Sửa Threads Reply`.
- `/adddeal <link>` (hoặc dán thẳng 1 link bất kỳ vào chat) — Tự động trích xuất **Tên sản phẩm, Giá bán, Ghi chú** và lưu vào Supabase Cloud.
- `/deals` / `/deldeal <ID>` — Quản lý kho deal đa nền tảng.
- `/edit` — Chỉnh sửa thủ công bài Threads trước khi đăng.
- `/stats` — Xem thống kê hoạt động.
