"""Telegram Human-in-the-Loop (HITL) approval & manual editing bot."""

from __future__ import annotations

import html
import logging
import re
import time
from pathlib import Path
from typing import Callable

import httpx

from niche_engine.agents.publisher import PublisherOrchestrator
from niche_engine.config import AppSettings
from niche_engine.models import DealItem, DraftRecord, detect_affiliate_platform, make_item_id
from niche_engine.storage import EngineStorage

logger = logging.getLogger(__name__)

EDITABLE_FIELDS: dict[str, dict[str, object]] = {
    "telegram_digest": {
        "label": "Bài Telegram",
        "max_len": 4000,
        "hint": "Hỗ trợ HTML cơ bản của Telegram (<b>, <i>, <a href=\"...\">).",
    },
    "threads_main_post": {
        "label": "Threads Main (bài chính)",
        "max_len": 500,
        "hint": "Tối đa 500 ký tự. Nên giữ không có link để tối ưu tương tác.",
    },
    "threads_reply_post": {
        "label": "Threads Reply (bình luận gắn link)",
        "max_len": 500,
        "hint": "Tối đa 500 ký tự. Đặt link affiliate + link Telegram tại đây.",
    },
    "newsletter_subject": {
        "label": "Tiêu đề Email Newsletter",
        "max_len": 120,
        "hint": "Tối đa 120 ký tự, ngắn gọn và rõ ý chính.",
    },
    "email_intro": {
        "label": "Đoạn mở đầu Email",
        "max_len": 800,
        "hint": "Đoạn chào đầu bản tin sáng trong email HTML.",
    },
    "card_headline": {
        "label": "Tiêu đề Ảnh Card (1080×1080)",
        "max_len": 90,
        "hint": "Tối đa 90 ký tự. Sau khi sửa bot sẽ tự vẽ lại ảnh thẻ PNG.",
    },
}


class TelegramApprovalBot:
    """Sends morning drafts to admin chat with inline approval & manual edit buttons."""

    def __init__(
        self,
        settings: AppSettings,
        storage: EngineStorage,
        publisher: PublisherOrchestrator,
        on_trigger_morning: Callable[[], DraftRecord] | None = None,
        on_rerender_draft: Callable[[DraftRecord, bool], tuple[str, str]] | None = None,
        on_regenerate_threads: Callable[[int], DraftRecord] | None = None,
        timeout: float = 35.0,
    ) -> None:
        self.settings = settings
        self.storage = storage
        self.publisher = publisher
        self.on_trigger_morning = on_trigger_morning
        self.on_rerender_draft = on_rerender_draft
        self.on_regenerate_threads = on_regenerate_threads
        self.bot_token = settings.telegram_bot_token.strip()
        self.admin_chat_id = settings.telegram_admin_chat_id.strip()
        self.timeout = timeout
        self._pending_edit: dict[str, object] | None = None

    @property
    def is_configured(self) -> bool:
        return bool(self.bot_token and self.admin_chat_id)

    @property
    def base_url(self) -> str:
        return f"https://api.telegram.org/bot{self.bot_token}"

    def build_approval_keyboard(self, draft_id: int) -> dict:
        return {
            "inline_keyboard": [
                [
                    {"text": "🧵 Đăng Threads", "callback_data": f"pub:threads:{draft_id}"},
                    {"text": "🚀 Đăng tất cả", "callback_data": f"pub:all:{draft_id}"},
                ],
                [
                    {"text": "📣 Chỉ Telegram", "callback_data": f"pub:telegram:{draft_id}"},
                    {"text": "📧 Gửi Email", "callback_data": f"pub:email:{draft_id}"},
                ],
                [
                    {"text": "🔄 Viết lại Threads", "callback_data": f"regen_threads:{draft_id}"},
                    {"text": "✏️ Chỉnh sửa thủ công", "callback_data": f"editmenu:{draft_id}"},
                ],
                [
                    {"text": "❌ Bỏ qua", "callback_data": f"reject:{draft_id}"},
                ],
            ]
        }

    def build_edit_menu_keyboard(self, draft_id: int) -> dict:
        return {
            "inline_keyboard": [
                [
                    {"text": "📝 Sửa bài Telegram", "callback_data": f"edit:telegram_digest:{draft_id}"},
                    {"text": "🧵 Sửa Threads Main", "callback_data": f"edit:threads_main_post:{draft_id}"},
                ],
                [
                    {"text": "💬 Sửa Threads Reply", "callback_data": f"edit:threads_reply_post:{draft_id}"},
                    {"text": "📧 Sửa Tiêu đề Email", "callback_data": f"edit:newsletter_subject:{draft_id}"},
                ],
                [
                    {"text": "✉️ Sửa Mở đầu Email", "callback_data": f"edit:email_intro:{draft_id}"},
                    {"text": "🖼 Sửa Tiêu đề Ảnh", "callback_data": f"edit:card_headline:{draft_id}"},
                ],
                [
                    {"text": "⬅️ Quay lại duyệt đăng", "callback_data": f"back:{draft_id}"},
                ],
            ]
        }

    def send_draft_for_approval(
        self,
        draft: DraftRecord,
        client: httpx.Client | None = None,
    ) -> int | None:
        if not self.is_configured:
            logger.info("Telegram admin bot not configured; skipping approval push.")
            return None

        own_client = client is None
        http = client or httpx.Client(timeout=self.timeout)
        try:
            pack = draft.content_pack
            # 1. Send generated PNG card preview if available
            card_file = Path(draft.card_path) if draft.card_path else None
            if card_file and card_file.exists():
                with card_file.open("rb") as f:
                    http.post(
                        f"{self.base_url}/sendPhoto",
                        data={
                            "chat_id": self.admin_chat_id,
                            "caption": f"🖼 Preview Card — Draft #{draft.id} ({draft.run_date})",
                        },
                        files={"photo": (card_file.name, f, "image/png")},
                    )

            # 2. Send Telegram Digest preview
            http.post(
                f"{self.base_url}/sendMessage",
                json={
                    "chat_id": self.admin_chat_id,
                    "text": f"<b>[PREVIEW TELEGRAM — DRAFT #{draft.id}]</b>\n\n{pack.telegram_digest}"[:4096],
                    "parse_mode": "HTML",
                    "disable_web_page_preview": True,
                },
            )

            # 3. Send Threads Main + Reply preview + Control Buttons
            threads_preview = (
                f"<b>[PREVIEW THREADS &amp; EMAIL — DRAFT #{draft.id}]</b>\n"
                f"📧 <b>Email Subject:</b> {html.escape(pack.newsletter_subject)}\n\n"
                f"🧵 <b>Threads Main ({len(pack.threads_main_post)} ký tự):</b>\n"
                f"{html.escape(pack.threads_main_post)}\n\n"
                f"💬 <b>Threads Reply ({len(pack.threads_reply_post)} ký tự):</b>\n"
                f"{html.escape(pack.threads_reply_post)}\n\n"
                f"👇 <b>Chọn hành động bên dưới để duyệt đăng hoặc chỉnh sửa:</b>"
            )
            resp = http.post(
                f"{self.base_url}/sendMessage",
                json={
                    "chat_id": self.admin_chat_id,
                    "text": threads_preview[:4096],
                    "parse_mode": "HTML",
                    "disable_web_page_preview": True,
                    "reply_markup": self.build_approval_keyboard(draft.id),
                },
            )
            resp.raise_for_status()
            msg_id = int(resp.json()["result"]["message_id"])
            self.storage.set_draft_admin_message_id(draft.id, msg_id)
            return msg_id
        finally:
            if own_client:
                http.close()

    def serve_polling(self) -> None:
        if not self.is_configured:
            raise RuntimeError("Cần cấu hình TELEGRAM_BOT_TOKEN và TELEGRAM_ADMIN_CHAT_ID trong .env")

        logger.info("Approval bot polling started for admin chat %s...", self.admin_chat_id)
        offset = 0
        with httpx.Client(timeout=self.timeout) as http:
            while True:
                try:
                    resp = http.get(
                        f"{self.base_url}/getUpdates",
                        params={"offset": offset, "timeout": 25},
                    )
                    resp.raise_for_status()
                    updates = resp.json().get("result") or []
                    for upd in updates:
                        offset = max(offset, int(upd["update_id"]) + 1)
                        self._handle_update(http, upd)
                except KeyboardInterrupt:
                    logger.info("Approval bot stopped by user.")
                    break
                except Exception as exc:
                    logger.warning("Polling error: %s", exc)
                    time.sleep(3)

    def _handle_update(self, http: httpx.Client, upd: dict) -> None:
        if "callback_query" in upd:
            self._handle_callback(http, upd["callback_query"])
        elif "message" in upd:
            self._handle_message(http, upd["message"])

    def _handle_callback(self, http: httpx.Client, cb: dict) -> None:
        cb_id = cb["id"]
        msg = cb.get("message") or {}
        chat_id = str((msg.get("chat") or {}).get("id", ""))
        if chat_id != self.admin_chat_id:
            self._answer_cb(http, cb_id, "Không có quyền duyệt.")
            return

        data = (cb.get("data") or "").strip()
        parts = data.split(":")
        action = parts[0]

        if action == "reject" and len(parts) == 2:
            draft_id = int(parts[1])
            self._pending_edit = None
            self.storage.update_draft_status(draft_id, "rejected")
            self._answer_cb(http, cb_id, f"Đã bỏ qua Draft #{draft_id}")
            self._send_admin_text(http, f"❌ Đã đánh dấu bỏ qua <b>Draft #{draft_id}</b>.")
            return

        if action == "regen_threads" and len(parts) == 2:
            draft_id = int(parts[1])
            self._pending_edit = None
            if not self.on_regenerate_threads:
                self._answer_cb(http, cb_id, "Chức năng viết lại Threads chưa sẵn sàng.")
                return
            self._answer_cb(http, cb_id, f"Gemini Helium đang viết góc Threads mới cho Draft #{draft_id}...")
            self._send_admin_text(http, f"⏳ Đang dùng Gemini Helium viết lại góc Threads cuốn hơn cho <b>Draft #{draft_id}</b>...")
            try:
                updated = self.on_regenerate_threads(draft_id)
                self.send_draft_for_approval(updated, client=http)
            except Exception as exc:
                logger.exception("Threads regeneration failed")
                self._send_admin_text(http, f"⚠️ Lỗi khi viết lại Threads: {html.escape(str(exc))}")
            return

        if action == "editmenu" and len(parts) == 2:
            draft_id = int(parts[1])
            draft = self.storage.get_draft(draft_id)
            if not draft:
                self._answer_cb(http, cb_id, "Không tìm thấy draft.")
                return
            self._answer_cb(http, cb_id, f"Mở menu sửa Draft #{draft_id}")
            self._send_edit_menu(http, draft)
            return

        if action == "back" and len(parts) == 2:
            draft_id = int(parts[1])
            self._pending_edit = None
            draft = self.storage.get_draft(draft_id)
            if not draft:
                self._answer_cb(http, cb_id, "Không tìm thấy draft.")
                return
            self._answer_cb(http, cb_id, f"Quay lại duyệt Draft #{draft_id}")
            self.send_draft_for_approval(draft, client=http)
            return

        if action == "edit" and len(parts) == 3:
            field_name = parts[1]
            draft_id = int(parts[2])
            if field_name not in EDITABLE_FIELDS:
                self._answer_cb(http, cb_id, "Mục chỉnh sửa không hợp lệ.")
                return
            draft = self.storage.get_draft(draft_id)
            if not draft:
                self._answer_cb(http, cb_id, "Không tìm thấy draft.")
                return
            self._start_edit_session(http, draft, field_name)
            self._answer_cb(http, cb_id, f"Hãy gửi nội dung mới cho {EDITABLE_FIELDS[field_name]['label']}")
            return

        if action == "pub" and len(parts) == 3:
            target_key = parts[1]
            draft_id = int(parts[2])
            self._pending_edit = None
            draft = self.storage.get_draft(draft_id)
            if not draft:
                self._answer_cb(http, cb_id, "Không tìm thấy draft.")
                return

            targets = ["telegram", "threads", "email"] if target_key == "all" else [target_key]
            self._answer_cb(http, cb_id, f"Đang đăng Draft #{draft_id} -> {', '.join(targets)}...")
            results = self.publisher.publish_targets(draft, targets)

            lines = [f"<b>Kết quả đăng Draft #{draft_id}:</b>"]
            for r in results:
                icon = "✅" if r.success else "⚠️"
                lines.append(f"{icon} <b>{r.target}</b>: {html.escape(r.detail)}")
            self._send_admin_text(http, "\n".join(lines))

    def _handle_message(self, http: httpx.Client, msg: dict) -> None:
        chat_id = str((msg.get("chat") or {}).get("id", ""))
        if chat_id != self.admin_chat_id:
            return
        text = (msg.get("text") or "").strip()
        if not text:
            return

        # Commands always work (including /cancel while editing)
        if text.startswith("/cancel"):
            if self._pending_edit:
                draft_id = int(self._pending_edit["draft_id"])
                self._pending_edit = None
                self._send_admin_text(http, f"↩️ Đã hủy thao tác chỉnh sửa <b>Draft #{draft_id}</b>.")
            else:
                self._send_admin_text(http, "Hiện không có mục nào đang chỉnh sửa.")
            return

        if text.startswith("/start") or text.startswith("/help"):
            self._send_admin_text(
                http,
                "🤖 <b>Niche Affiliate &amp; Newsletter Approval Bot</b>\n"
                "• <code>/run</code> — Chạy ngay pipeline săn tin + lọc deal và gửi bản nháp\n"
                "• <code>/latest</code> — Xem lại bản nháp mới nhất kèm nút duyệt\n"
                "• <code>/edit</code> hoặc <code>/edit 10</code> — Chỉnh sửa thủ công bản nháp\n"
                "• <code>/adddeal link | tên SP | giá | ghi chú</code> — Thêm link TikTok Shop, Shopee, Lazada, Tiki, SaaS vào kho chung Supabase\n"
                "• <code>/deals</code> — Xem danh sách deal đa nền tảng đang có trong kho\n"
                "• <code>/deldeal ID</code> — Gỡ deal đã hết hạn khỏi kho\n"
                "• <code>/cancel</code> — Hủy thao tác chỉnh sửa đang mở\n"
                "• <code>/stats</code> — Thống kê dữ liệu trong DB",
            )
            return

        if text.startswith("/adddeal"):
            self._handle_add_deal(http, text)
            return

        if text.startswith("/deals"):
            self._handle_list_deals(http)
            return

        if text.startswith("/deldeal"):
            self._handle_delete_deal(http, text)
            return

        if text.startswith("/stats"):
            st = self.storage.get_stats()
            self._send_admin_text(
                http,
                "📊 <b>Thống kê hệ thống</b>\n"
                f"• Tin đã quét / đã đăng: {st['seen_news']} / {st['published_news']}\n"
                f"• Mốc giá đã theo dõi: {st['tracked_price_points']}\n"
                f"• Deal đã đăng: {st['published_deals']}\n"
                f"• Drafts (tổng / chờ duyệt): {st['drafts_total']} / {st['drafts_pending']}\n"
                f"• Email subscribers: {st['active_subscribers']}\n"
                f"• Lượt xuất bản thành công: {st['publish_success']}",
            )
            return

        if text.startswith("/latest"):
            self._pending_edit = None
            draft = self.storage.get_latest_draft()
            if not draft:
                self._send_admin_text(http, "Chưa có bản nháp nào.")
            else:
                self.send_draft_for_approval(draft, client=http)
            return

        if text.startswith("/edit"):
            tokens = text.split()
            draft = None
            if len(tokens) >= 2 and tokens[1].isdigit():
                draft = self.storage.get_draft(int(tokens[1]))
            else:
                draft = self.storage.get_latest_draft()
            if not draft:
                self._send_admin_text(http, "Không tìm thấy bản nháp nào để chỉnh sửa.")
                return
            self._pending_edit = None
            self._send_edit_menu(http, draft)
            return

        if text.startswith("/run"):
            self._pending_edit = None
            if not self.on_trigger_morning:
                self._send_admin_text(http, "Chức năng /run chưa được gắn callback.")
                return
            self._send_admin_text(http, "⏳ Đang quét tin mới, lọc deal và soạn bản nháp...")
            draft = self.on_trigger_morning()
            self.send_draft_for_approval(draft, client=http)
            return

        # Non-command plain text: apply to active manual edit session if one is open
        if self._pending_edit:
            self._apply_manual_edit(http, text)

    def _handle_add_deal(self, http: httpx.Client, text: str) -> None:
        raw_body = text[len("/adddeal") :].strip()
        if not raw_body or "|" not in raw_body:
            self._send_admin_text(
                http,
                "📌 <b>Cách thêm link Affiliate đa nền tảng (TikTok Shop, Shopee, Lazada, Tiki, SaaS):</b>\n"
                "<code>/adddeal https://vt.tiktok.com/... | Tên sản phẩm | 399000 | Ghi chú ưu đãi / điểm trừ</code>\n\n"
                "<i>(Giá và ghi chú có thể để trống nếu là link chiến dịch/phần mềm.)</i>",
            )
            return

        parts = [p.strip() for p in raw_body.split("|")]
        url = parts[0]
        title = parts[1] if len(parts) > 1 and parts[1] else ""
        price_raw = re.sub(r"[^\d]", "", parts[2]) if len(parts) > 2 else ""
        note = parts[3] if len(parts) > 3 else ""

        if not url.startswith(("http://", "https://")) or not title:
            self._send_admin_text(
                http,
                "⚠️ Cần có đủ <b>link hợp lệ (https://...)</b> và <b>tên sản phẩm</b> cách nhau bởi dấu <code>|</code>.",
            )
            return

        source_code, platform_name = detect_affiliate_platform(url)
        sale_price = int(price_raw) if price_raw else 0
        pct_match = re.search(r"(\d{1,2})\s*%", note)
        discount_pct = int(pct_match.group(1)) if pct_match else 0
        pid = f"{source_code.replace('curated_', '')}-{make_item_id(url)[:10]}"

        deal = DealItem(
            product_id=pid,
            source=source_code,
            title=title,
            sale_price=sale_price,
            discount_pct=discount_pct,
            rating=4.8,
            sold_count=100,
            shop_name=platform_name,
            voucher_note=note,
            affiliate_url=url,
        )
        self.storage.add_curated_deal(deal)
        price_disp = deal.sale_price_display or "Theo trang ưu đãi"
        self._send_admin_text(
            http,
            f"✅ Đã thêm deal <b>{html.escape(platform_name)}</b> vào kho chung!\n"
            f"• <b>ID:</b> <code>{html.escape(pid)}</code>\n"
            f"• <b>Sản phẩm:</b> {html.escape(title)}\n"
            f"• <b>Giá:</b> {html.escape(price_disp)}\n"
            f"• <b>Link:</b> {html.escape(url)}",
        )

    def _handle_list_deals(self, http: httpx.Client) -> None:
        deals = self.storage.list_curated_deals()
        if not deals:
            self._send_admin_text(
                http,
                "Kho deal tùy chọn trên DB đang trống (hệ thống vẫn đang dùng file <code>curated_deals.json</code> và AccessTrade).\n"
                "Dùng <code>/adddeal link | tên SP | giá | ghi chú</code> để thêm link TikTok Shop / Lazada / SaaS ngay!",
            )
            return
        lines = [f"<b>📦 Kho deal đa nền tảng đang bật ({len(deals)}):</b>"]
        for d in deals[:15]:
            price_disp = d.sale_price_display or "Ưu đãi"
            lines.append(
                f"• <code>{html.escape(d.product_id)}</code> [{html.escape(d.shop_name or d.source)}] "
                f"{html.escape(d.title[:55])} — <b>{html.escape(price_disp)}</b>"
            )
        lines.append("\nXóa deal hết hạn: <code>/deldeal &lt;ID&gt;</code>")
        self._send_admin_text(http, "\n".join(lines))

    def _handle_delete_deal(self, http: httpx.Client, text: str) -> None:
        tokens = text.split(maxsplit=1)
        if len(tokens) < 2 or not tokens[1].strip():
            self._send_admin_text(http, "Cách dùng: <code>/deldeal &lt;ID&gt;</code> (xem ID bằng lệnh <code>/deals</code>).")
            return
        pid = tokens[1].strip()
        ok = self.storage.deactivate_curated_deal(pid)
        if ok:
            self._send_admin_text(http, f"🗑️ Đã gỡ deal <code>{html.escape(pid)}</code> khỏi kho.")
        else:
            self._send_admin_text(http, f"⚠️ Không tìm thấy deal có ID <code>{html.escape(pid)}</code>.")

    def _send_edit_menu(self, http: httpx.Client, draft: DraftRecord) -> None:
        http.post(
            f"{self.base_url}/sendMessage",
            json={
                "chat_id": self.admin_chat_id,
                "text": (
                    f"✏️ <b>Chỉnh sửa thủ công — Draft #{draft.id} ({draft.run_date})</b>\n"
                    f"Chọn phần nội dung bạn muốn sửa bên dưới:"
                ),
                "parse_mode": "HTML",
                "reply_markup": self.build_edit_menu_keyboard(draft.id),
            },
        )

    def _start_edit_session(self, http: httpx.Client, draft: DraftRecord, field_name: str) -> None:
        meta = EDITABLE_FIELDS[field_name]
        current_value = str(getattr(draft.content_pack, field_name, ""))
        self._pending_edit = {"draft_id": draft.id, "field": field_name}

        self._send_admin_text(
            http,
            f"✏️ <b>Đang sửa: {html.escape(str(meta['label']))} (Draft #{draft.id})</b>\n"
            f"<i>{html.escape(str(meta['hint']))}</i>\n\n"
            f"👇 Copy nội dung hiện tại bên dưới, sửa lại rồi <b>gửi tin nhắn mới</b> "
            f"(hoặc gõ <code>/cancel</code> để hủy):",
        )
        # Send raw current value as plain text (easy 1-tap copy on phone/desktop Telegram!)
        http.post(
            f"{self.base_url}/sendMessage",
            json={
                "chat_id": self.admin_chat_id,
                "text": current_value[:4096] or "(Trống)",
                "disable_web_page_preview": True,
            },
        )

    def _apply_manual_edit(self, http: httpx.Client, new_text: str) -> None:
        assert self._pending_edit is not None
        draft_id = int(self._pending_edit["draft_id"])
        field_name = str(self._pending_edit["field"])
        meta = EDITABLE_FIELDS[field_name]
        max_len = int(meta["max_len"])

        if len(new_text) > max_len:
            self._send_admin_text(
                http,
                f"⚠️ Nội dung quá dài (<b>{len(new_text)}/{max_len} ký tự</b> cho mục "
                f"<b>{html.escape(str(meta['label']))}</b>).\n"
                f"Vui lòng rút gọn và gửi lại, hoặc gõ <code>/cancel</code> để hủy.",
            )
            return

        draft = self.storage.get_draft(draft_id)
        if not draft:
            self._pending_edit = None
            self._send_admin_text(http, f"Không tìm thấy Draft #{draft_id}.")
            return

        cleaned_value = new_text
        if field_name == "telegram_digest":
            cleaned_value = re.sub(
                r"&(?!amp;|lt;|gt;|quot;|#\d+;|#x[0-9a-fA-F]+;)",
                "&amp;",
                new_text,
            )

        updated_pack = draft.content_pack.model_copy(update={field_name: cleaned_value})
        updated_draft = self.storage.update_draft_content(draft_id, updated_pack)
        if not updated_draft:
            self._pending_edit = None
            self._send_admin_text(http, f"Lưu thất bại Draft #{draft_id}.")
            return

        if self.on_rerender_draft:
            regen_card = field_name == "card_headline"
            new_html, new_card_path = self.on_rerender_draft(updated_draft, regen_card)
            updated_draft = self.storage.update_draft_content(
                draft_id,
                updated_draft.content_pack,
                email_html=new_html,
                card_path=new_card_path,
            ) or updated_draft

        self._pending_edit = None
        self._send_admin_text(
            http,
            f"✅ Đã cập nhật <b>{html.escape(str(meta['label']))}</b> cho <b>Draft #{draft_id}</b> "
            f"({len(cleaned_value)} ký tự). Dưới đây là bản xem trước mới nhất:",
        )
        self.send_draft_for_approval(updated_draft, client=http)

    def _answer_cb(self, http: httpx.Client, callback_id: str, text: str) -> None:
        http.post(
            f"{self.base_url}/answerCallbackQuery",
            json={"callback_query_id": callback_id, "text": text[:190]},
        )

    def _send_admin_text(self, http: httpx.Client, html_text: str) -> None:
        http.post(
            f"{self.base_url}/sendMessage",
            json={
                "chat_id": self.admin_chat_id,
                "text": html_text[:4096],
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            },
        )
