# Niche Affiliate & Morning Newsletter Engine

Hệ thống Multi-Agent tự động săn tin ngách, lọc deal giảm giá thật (chống tăng giá ảo), soạn đa kênh (**Telegram Channel + Threads 2 bước + Email Newsletter + Ảnh thẻ 1080×1080**) và đẩy bản nháp về Telegram cá nhân để bạn duyệt trong 5 phút mỗi sáng.

## Kiến trúc hệ thống

```text
[RSS Ngách] + [Shopee Affiliate API / AccessTrade VN / curated_deals.json]
        │
        ▼
  Agent 1 (Scout)   ──► Chống trùng URL/Deal (SQLite), theo dõi lịch sử giá,
        │               chấm điểm bằng Gemini Flash-Lite (Model Routing tiết kiệm)
        ▼
  Agent 2 (Editor)  ──► Viết bản tin sáng + Threads Hook/Reply + Email HTML
        │               bằng Gemini Flash + Guardrail khóa cứng giá & link affiliate
        ▼
  Visual Card PNG   ──► Tạo ảnh thẻ 1080×1080 (hỗ trợ tiếng Việt)
        │
        ▼
  Telegram HITL Bot ──► 6h30 gửi bản nháp + nút [🚀 Đăng tất cả | 📣 Telegram | 🧵 Threads | 📧 Email]
        │
        ▼
  Agent 3 (Publish) ──► Telegram Channel + Threads (Link để dưới Reply tránh bóp reach) + Resend/SMTP Email
```

## Bắt đầu nhanh trong 5 phút

### 1. Cài đặt môi trường
```powershell
cd C:\Users\ttai2\.gemini\antigravity\scratch\niche-affiliate-engine
uv sync --extra dev
copy .env.example .env
```

### 2. Chạy thử ngay (chưa cần API key!)
```powershell
uv run niche-engine check-config
uv run niche-engine run-morning --dry-run
```
Mở thư mục `output/<YYYY-MM-DD>/` để xem:
- `newsletter_preview.html` (mở trực tiếp trên trình duyệt)
- `morning_card.png` (ảnh thẻ 1080×1080)
- `telegram_preview.html` & `threads_preview.txt`

### 3. Kết nối API miễn phí để chạy thật
1. **Gemini API (Free Tier):** Lấy key miễn phí tại `https://aistudio.google.com/apikey` → dán vào `GEMINI_API_KEY`.
   - Hệ thống tự chia tầng: lọc/xếp hạng tin dùng `gemini-4-helium` (`HIGH`), viết bài chính dùng `gemini-4-helium` (`MEDIUM`) — có tự động fallback sang `gemini-3.5-flash` nếu cao điểm.
2. **Telegram Bot + Kênh:**
   - Nhắn `@BotFather` tạo bot → lấy `TELEGRAM_BOT_TOKEN`.
   - Nhắn `@userinfobot` lấy ID cá nhân → điền `TELEGRAM_ADMIN_CHAT_ID`.
   - Tạo Telegram Channel công khai, thêm bot làm Admin → điền `TELEGRAM_CHANNEL_ID=@TenKenh`.
3. **Nguồn Affiliate (chọn 1 hoặc kết hợp):**
   - **Ngày 1 (chưa cần duyệt API):** Sửa trực tiếp file `data/curated_deals.json` bằng các link affiliate bạn đã lấy sẵn.
   - **Tự động hoàn toàn:** Điền `SHOPEE_APP_ID` + `SHOPEE_SECRET` (Shopee Affiliate Open API) và/hoặc `ACCESSTRADE_API_TOKEN`.
4. **Threads (tùy chọn):** Điền `THREADS_USER_ID` + `THREADS_ACCESS_TOKEN` (Meta Threads Graph API). Hệ thống tự đăng bài chính **không có link** để tối ưu reach, sau đó tự reply bình luận chứa link Affiliate + link mời vào Telegram.
5. **Email Newsletter (tùy chọn):** Đăng ký Resend (3.000 mail/tháng miễn phí) hoặc dùng Gmail SMTP App Password.

### 4. Các lệnh vận hành hằng ngày
```powershell
# Tạo bản tin sáng & đẩy bản nháp về Telegram cá nhân để duyệt
uv run niche-engine run-morning

# Chạy bot lắng nghe nút bấm Duyệt/Đăng trên điện thoại
uv run niche-engine serve-bot

# Đăng thủ công một draft từ dòng lệnh
uv run niche-engine publish 1 --target telegram

# Thêm người đăng ký nhận Email Newsletter
uv run niche-engine add-subscriber reader@example.com --name "Minh"

# Xem thống kê DB (tin đã quét, lịch sử giá, subscribers, lịch sử đăng)
uv run niche-engine stats
```

### 5. Lên lịch tự động 6h30 sáng mỗi ngày
- **Chạy miễn phí trên Cloud:** Đẩy repo lên GitHub và thêm các biến vào `Settings → Secrets and variables → Actions`. File `.github/workflows/morning_digest.yml` đã cấu hình sẵn chạy `06:30 sáng giờ VN`.
- **Chạy trên máy Windows cá nhân:**
  ```powershell
  powershell -ExecutionPolicy Bypass -File scripts/setup_windows_task.ps1
  ```

## Đổi sang ngách khác (Mẹ & Bé, Skincare, Gia dụng...)
Chỉ cần chỉnh `config/niche.yaml` (đổi `brand`, `persona`, `rss_feeds`, `search_keywords` và `sponsor`) — toàn bộ pipeline tự thích nghi theo ngách mới.
