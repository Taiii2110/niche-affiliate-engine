# Cẩm nang Hành văn Threads Việt Nam (rút từ 213 bài thật)

Phân tích thực nghiệm từ **213 bài đăng tiếng Việt thật** trên `threads.com` (feed For You + tìm kiếm các chủ đề đời sống, công sở, lương, tiêu dùng, du lịch, review).

## 1. Số liệu cốt lõi của người thật vs văn AI

| Chỉ số | Người dùng thật trên Threads VN (213 bài) | Hành văn AI cũ (cần bỏ) |
| :--- | :--- | :--- |
| **Độ dài bài chính** | **77% dưới 200 ký tự**, trung vị **95 ký tự**, trung bình **150,9 ký tự** | 320–420 ký tự, 3 đoạn kiểu tiểu luận |
| **Dấu chấm cuối bài (`.`)** | **91,5% KHÔNG đặt dấu chấm cuối bài** | Luôn kết bằng dấu chấm cứng hoặc câu hỏi giáo khoa |
| **Kết bài bằng `?`** | Chỉ **4,2%** kết đúng bằng `?` | 100% bài kết bằng *"Mọi người thấy sao?"* |
| **Viết thường chữ đầu** | **17,8%** viết thường toàn câu đầu như nhắn tin | Luôn viết hoa chỉn chu chuẩn văn bản hành chính |
| **Khẩu ngữ / từ đệm** | **62,0%** có từ đệm tự nhiên (`tui`/`mình`, `nha`, `nè`, `á`, `nhỉ`, `kiểu`, `cơ mà`, `ủa`, `=))`) | Dùng cụm sáo rỗng *"tâm lý người trẻ"*, *"trải nghiệm thực tế"*, *"cân bằng cuộc sống"* |
| **Cách gắn link mua hàng** | Bài chính kể thật/hỏi thật (**0 link**), reply gắn link kiểu nhắn bạn (*"lúc tui mua áp mã còn 149k, mỗi tội hơi nặng tay..."*) | *"Tiện nói chuyện chọn đồ đáng tiền, món này đang có giá ổn..."* |

## 2. 6 kiểu viết tự nhiên đang áp dụng trong `EditorAgent` & Cloud Bot (v0.5.0)

1. **Thắc mắc cộc lốc** (`Ủa...`, `có một chuyện chưa hiểu lắm là...`) — 70–180 ký tự.
2. **Kể 1 cảnh nhỏ đời thường 2–3 dòng cụt, nói xong dừng ngay** — 80–200 ký tự.
3. **Than nhẹ / cảm thán kiểu nhắn tin** (xưng `mình`/`tui`, chêm `kiểu`/`cơ mà`/`á`, có thể viết thường đầu câu) — 90–210 ký tự.
4. **Hỏi kinh nghiệm thật / Nhờ cộng đồng** (nêu cảnh thật trước rồi mới hỏi nhẹ) — 100–220 ký tự.
5. **Nhận xét thẳng tưng 1–2 câu sắc gọn** — 70–170 ký tự.
6. **Kinh nghiệm "ước gì biết sớm" / bóc sự thật ngắn** (có con số/giá/lỗi cụ thể) — 120–260 ký tự.

## 3. Danh sách cấm tuyệt đối (Anti-AI Slop)

- **Từ vựng cấm:** *"tâm lý người trẻ"*, *"xu hướng hiện nay"*, *"trải nghiệm thực tế"*, *"người tiêu dùng tỉnh táo"*, *"cân bằng cuộc sống"*, *"góc nhìn đa chiều"*, *"tối ưu hóa"*, *"ngân sách cá nhân"*, *"tuy nhiên"*, *"bên cạnh đó"*, *"không chỉ... mà còn..."*, *"trên mạng nói / thực tế"*, *"sản phẩm chất lượng"*, *"giá cực hời"*, *"ưu đãi hấp dẫn"*.
- **Cấu trúc cấm:** câu kết giáo khoa (*"Mọi người thấy sao?"*, *"Bạn nghĩ sao?"*, *"Còn bạn thì sao?"*), dấu gạch ngang dài (`—`), dấu chấm phẩy (`;`), emoji/icon Unicode, câu mồi bình luận (*"mình để ... ở bên dưới"*).
