"""Private Telegram control bot for Threads-only diverse youth content, manual editing & auto link deals."""

from __future__ import annotations

import html
import logging
import re
import time
from typing import Callable

import httpx

from niche_engine.agents.publisher import PublisherOrchestrator
from niche_engine.config import AppSettings
from niche_engine.models import DealItem, DraftRecord, detect_affiliate_platform, make_item_id
from niche_engine.storage import EngineStorage

logger = logging.getLogger(__name__)

BOT_COMMANDS: list[dict[str, str]] = [
    {"command": "menu", "description": "Mở bảng điều khiển chọn chủ đề & lệnh nhanh"},
    {"command": "run", "description": "Tạo bài Threads mới (/run hoặc /run du-lich...)"},
    {"command": "latest", "description": "Xem bản nháp mới nhất kèm nút duyệt đăng"},
    {"command": "adddeal", "description": "Dán link để tự trích tên, giá & ghi chú"},
    {"command": "deals", "description": "Xem danh sách deal đa nền tảng trong kho"},
    {"command": "deldeal", "description": "Gỡ deal hết hạn khỏi kho (/deldeal ID)"},
    {"command": "edit", "description": "Chỉnh sửa thủ công bài Threads trước khi đăng"},
    {"command": "stats", "description": "Xem thống kê bài viết, deal & lượt đăng"},
    {"command": "clear", "description": "Xóa lịch sử trò chuyện AI để bắt đầu mạch mới"},
    {"command": "cancel", "description": "Hủy thao tác đang mở"},
]

EDITABLE_FIELDS: dict[str, dict[str, object]] = {
    "threads_main_post": {
        "label": "Threads Main (bài chính)",
        "max_len": 500,
        "hint": "Tối đa 500 ký tự. Không link, không icon, không câu 'mình để bên dưới'.",
    },
    "threads_reply_post": {
        "label": "Threads Reply (bình luận gắn link)",
        "max_len": 500,
        "hint": "Tối đa 500 ký tự. Chuyển mạch tự nhiên sang deal + link affiliate.",
    },
}

DEAL_EDIT_FIELDS: dict[str, str] = {
    "title": "Tên sản phẩm",
    "sale_price": "Giá bán (VNĐ, chỉ nhập số — VD: 399000)",
    "voucher_note": "Ghi chú ưu đãi / điểm trừ",
}

TOPIC_LABELS: dict[str, str] = {
    "gioi-tre": "Giới trẻ / Trend",
    "doi-song": "Đời sống / Tiêu dùng",
    "cong-so": "Công sở / Kỹ năng",
    "du-lich": "Du lịch / Ăn chơi",
    "giai-tri": "Giải trí / Phim nhạc",
    "cong-nghe": "Công nghệ / AI",
    "suc-khoe": "Sức khỏe",
    "lam-dep": "Làm đẹp",
    "decor": "Decor / Nhà cửa",
}


class TelegramApprovalBot:
    """Private admin Telegram remote for generating, editing, and publishing Threads posts."""

    def __init__(
        self,
        settings: AppSettings,
        storage: EngineStorage,
        publisher: PublisherOrchestrator,
        on_trigger_post: Callable[[str | None], DraftRecord] | None = None,
        on_rerender_draft: Callable[[DraftRecord], None] | None = None,
        on_regenerate_threads: Callable[[int], DraftRecord] | None = None,
        on_inspect_link: Callable[[str], tuple[DealItem, bool]] | None = None,
        on_chat: Callable[[str, list[tuple[str, str]]], str] | None = None,
        timeout: float = 35.0,
    ) -> None:
        self.settings = settings
        self.storage = storage
        self.publisher = publisher
        self.on_trigger_post = on_trigger_post
        self.on_rerender_draft = on_rerender_draft
        self.on_regenerate_threads = on_regenerate_threads
        self.on_inspect_link = on_inspect_link
        self.on_chat = on_chat
        self.bot_token = settings.telegram_bot_token.strip()
        self.admin_chat_id = settings.telegram_admin_chat_id.strip()
        self.timeout = timeout
        self._pending_edit: dict[str, object] | None = None
        self._awaiting_deal_link: bool = False
        self._pending_deal: DealItem | None = None
        self._pending_deal_edit_field: str | None = None
        self._chat_history: list[tuple[str, str]] = []

    @property
    def is_configured(self) -> bool:
        return bool(self.bot_token and self.admin_chat_id)

    @property
    def base_url(self) -> str:
        return f"https://api.telegram.org/bot{self.bot_token}"

    def register_bot_commands(self, client: httpx.Client | None = None) -> bool:
        if not self.bot_token:
            return False
        own = client is None
        http = client or httpx.Client(timeout=15.0)
        try:
            resp = http.post(
                f"{self.base_url}/setMyCommands",
                json={"commands": BOT_COMMANDS},
            )
            resp.raise_for_status()
            logger.info("Registered %d Telegram menu commands via setMyCommands.", len(BOT_COMMANDS))
            return True
        except Exception as exc:
            logger.warning("Failed to register Telegram commands: %s", exc)
            return False
        finally:
            if own:
                http.close()

    def build_main_menu_keyboard(self) -> dict:
        return {
            "inline_keyboard": [
                [
                    {"text": "Tạo bài Threads tự động", "callback_data": "cmd:run"},
                    {"text": "Bản nháp mới nhất", "callback_data": "cmd:latest"},
                ],
                [
                    {"text": "Chủ đề: Giới trẻ", "callback_data": "runtopic:gioi-tre"},
                    {"text": "Chủ đề: Đời sống", "callback_data": "runtopic:doi-song"},
                ],
                [
                    {"text": "Chủ đề: Công sở", "callback_data": "runtopic:cong-so"},
                    {"text": "Chủ đề: Du lịch", "callback_data": "runtopic:du-lich"},
                ],
                [
                    {"text": "Chủ đề: Giải trí", "callback_data": "runtopic:giai-tri"},
                    {"text": "Chủ đề: Công nghệ", "callback_data": "runtopic:cong-nghe"},
                ],
                [
                    {"text": "Chủ đề: Sức khỏe", "callback_data": "runtopic:suc-khoe"},
                    {"text": "Chủ đề: Làm đẹp", "callback_data": "runtopic:lam-dep"},
                    {"text": "Chủ đề: Decor", "callback_data": "runtopic:decor"},
                ],
                [
                    {"text": "Thêm link Deal tự động", "callback_data": "cmd:adddeal"},
                    {"text": "Kho Deal đang bật", "callback_data": "cmd:deals"},
                ],
                [
                    {"text": "Chỉnh sửa thủ công", "callback_data": "cmd:edit"},
                    {"text": "Thống kê hệ thống", "callback_data": "cmd:stats"},
                ],
            ]
        }

    def build_deal_preview_keyboard(self) -> dict:
        return {
            "inline_keyboard": [
                [
                    {"text": "Lưu vào kho Deal", "callback_data": "deal_save"},
                    {"text": "Hủy", "callback_data": "deal_cancel"},
                ],
                [
                    {"text": "Sửa tên", "callback_data": "deal_edit:title"},
                    {"text": "Sửa giá", "callback_data": "deal_edit:sale_price"},
                    {"text": "Sửa ghi chú", "callback_data": "deal_edit:voucher_note"},
                ],
            ]
        }

    def build_approval_keyboard(self, draft_id: int) -> dict:
        return {
            "inline_keyboard": [
                [
                    {"text": "Đăng Threads + Reply", "callback_data": f"pub:threads:{draft_id}"},
                    {"text": "Đăng bài sạch (0 link)", "callback_data": f"pub:threads_clean:{draft_id}"},
                ],
                [
                    {"text": "Viết lại góc khác", "callback_data": f"regen_threads:{draft_id}"},
                    {"text": "Bỏ qua", "callback_data": f"reject:{draft_id}"},
                ],
                [
                    {"text": "Sửa Threads Main", "callback_data": f"edit:threads_main_post:{draft_id}"},
                    {"text": "Sửa Threads Reply", "callback_data": f"edit:threads_reply_post:{draft_id}"},
                ],
                [
                    {"text": "Menu chính", "callback_data": "cmd:menu"},
                ],
            ]
        }

    def build_edit_menu_keyboard(self, draft_id: int) -> dict:
        return {
            "inline_keyboard": [
                [
                    {"text": "Sửa Threads Main", "callback_data": f"edit:threads_main_post:{draft_id}"},
                    {"text": "Sửa Threads Reply", "callback_data": f"edit:threads_reply_post:{draft_id}"},
                ],
                [
                    {"text": "Quay lại duyệt đăng", "callback_data": f"back:{draft_id}"},
                ],
            ]
        }

    def send_main_menu(self, client: httpx.Client | None = None) -> None:
        if not self.is_configured:
            return
        own = client is None
        http = client or httpx.Client(timeout=self.timeout)
        try:
            http.post(
                f"{self.base_url}/sendMessage",
                json={
                    "chat_id": self.admin_chat_id,
                    "text": (
                        "<b>BẢNG ĐIỀU KHIỂN THREADS AFFILIATE</b>\n\n"
                        "Chọn chủ đề tạo bài nhanh bên dưới hoặc dùng nút <b>Menu (/)</b> góc trái:\n"
                        "- <code>/run</code> — Tự chọn trend hot nhất hôm nay để viết bài Threads\n"
                        "- <code>/run du-lich</code> (hoặc <code>gioi-tre</code>, <code>doi-song</code>, <code>cong-so</code>, <code>giai-tri</code>, <code>cong-nghe</code>)\n"
                        "- <code>/latest</code> — Xem bản nháp mới nhất để duyệt đăng lên Threads\n"
                        "- <code>/adddeal &lt;link&gt;</code> — Dán link bất kỳ để tự trích tên, giá &amp; ghi chú\n"
                        "- <code>/deals</code> — Xem kho deal đa nền tảng đang bật\n"
                        "- <code>/deldeal &lt;ID&gt;</code> — Gỡ deal đã hết hạn\n"
                        "- <code>/edit</code> — Sửa thủ công Threads Main / Reply\n"
                        "- <code>/stats</code> — Thống kê hoạt động"
                    ),
                    "parse_mode": "HTML",
                    "reply_markup": self.build_main_menu_keyboard(),
                },
            )
        finally:
            if own:
                http.close()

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
            threads_preview = (
                f"<b>[THREADS DRAFT #{draft.id} | Chủ đề: {html.escape(pack.topic_tag)}]</b>\n\n"
                f"<b>Threads Main ({len(pack.threads_main_post)} ký tự):</b>\n"
                f"{html.escape(pack.threads_main_post)}\n\n"
                f"<b>Threads Reply ({len(pack.threads_reply_post)} ký tự):</b>\n"
                f"{html.escape(pack.threads_reply_post)}\n\n"
                f"<b>Chọn hành động bên dưới:</b>"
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

        logger.info("Control bot polling started for admin chat %s...", self.admin_chat_id)
        offset = 0
        with httpx.Client(timeout=self.timeout) as http:
            self.register_bot_commands(client=http)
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
                    logger.info("Control bot stopped by user.")
                    break
                except Exception as exc:
                    logger.warning("Polling error: %s", exc)
                    time.sleep(3)

    def _clear_interactive_state(self) -> None:
        self._pending_edit = None
        self._awaiting_deal_link = False
        self._pending_deal_edit_field = None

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

        if action == "runtopic" and len(parts) == 2:
            topic = parts[1]
            self._clear_interactive_state()
            label = TOPIC_LABELS.get(topic, topic)
            self._answer_cb(http, cb_id, f"Đang tạo bài chủ đề {label}...")
            self._trigger_post_run(http, topic=topic)
            return

        if action == "cmd" and len(parts) == 2:
            cmd_name = parts[1]
            self._clear_interactive_state()
            if cmd_name == "menu":
                self._answer_cb(http, cb_id, "Mở menu chính")
                self.send_main_menu(client=http)
            elif cmd_name == "run":
                self._answer_cb(http, cb_id, "Đang tạo bài Threads mới...")
                self._trigger_post_run(http, topic=None)
            elif cmd_name == "latest":
                self._answer_cb(http, cb_id, "Tải bản nháp mới nhất...")
                self._send_latest_draft(http)
            elif cmd_name == "adddeal":
                self._awaiting_deal_link = True
                self._pending_deal = None
                self._answer_cb(http, cb_id, "Hãy gửi link sản phẩm")
                self._send_admin_text(
                    http,
                    "<b>Thêm link Deal tự động</b>\n"
                    "Hãy dán <b>1 đường link Affiliate</b> (Shopee, TikTok Shop, Lazada, Tiki, CellphoneS, GITIHO, ELSA, Klook...) vào khung chat.\n"
                    "Bot sẽ tự trích xuất <b>tên sản phẩm, giá và ghi chú</b> để bạn xác nhận trước khi lưu.\n"
                    "<i>(Gõ <code>/cancel</code> để hủy.)</i>",
                )
            elif cmd_name == "deals":
                self._answer_cb(http, cb_id, "Đang tải kho deal...")
                self._handle_list_deals(http)
            elif cmd_name == "edit":
                draft = self.storage.get_latest_draft()
                if not draft:
                    self._answer_cb(http, cb_id, "Chưa có bản nháp nào.")
                    self._send_admin_text(http, "Chưa có bản nháp nào để chỉnh sửa.")
                else:
                    self._answer_cb(http, cb_id, f"Mở menu sửa Draft #{draft.id}")
                    self._send_edit_menu(http, draft)
            elif cmd_name == "stats":
                self._answer_cb(http, cb_id, "Đang tải thống kê...")
                self._send_stats(http)
            return

        if action == "deal_save":
            if not self._pending_deal:
                self._answer_cb(http, cb_id, "Không có deal nào đang chờ lưu.")
                return
            deal = self._pending_deal
            self.storage.add_curated_deal(deal)
            self._pending_deal = None
            self._clear_interactive_state()
            self._answer_cb(http, cb_id, "Đã lưu deal vào kho chung!")
            self._send_admin_text(
                http,
                f"Đã lưu thành công deal vào kho chung Supabase!\n"
                f"- <b>ID:</b> <code>{html.escape(deal.product_id)}</code>\n"
                f"- <b>Sản phẩm:</b> {html.escape(deal.title)}\n"
                f"- <b>Giá:</b> {html.escape(deal.sale_price_display or 'Theo trang ưu đãi')}\n"
                f"- <b>Ghi chú:</b> {html.escape(deal.voucher_note or '-')}",
            )
            return

        if action == "deal_cancel":
            self._pending_deal = None
            self._clear_interactive_state()
            self._answer_cb(http, cb_id, "Đã hủy thêm deal")
            self._send_admin_text(http, "Đã hủy thao tác thêm deal.")
            return

        if action == "deal_edit" and len(parts) == 2:
            field = parts[1]
            if not self._pending_deal or field not in DEAL_EDIT_FIELDS:
                self._answer_cb(http, cb_id, "Không có deal đang chờ sửa.")
                return
            self._pending_deal_edit_field = field
            self._answer_cb(http, cb_id, f"Nhập {DEAL_EDIT_FIELDS[field]} mới")
            self._send_admin_text(
                http,
                f"Hãy gửi tin nhắn chứa <b>{html.escape(DEAL_EDIT_FIELDS[field])}</b> mới cho deal này (hoặc gõ <code>/cancel</code>):",
            )
            return

        if action == "reject" and len(parts) == 2:
            draft_id = int(parts[1])
            self._clear_interactive_state()
            self.storage.update_draft_status(draft_id, "rejected")
            self._answer_cb(http, cb_id, f"Đã bỏ qua Draft #{draft_id}")
            self._send_admin_text(http, f"Đã đánh dấu bỏ qua <b>Draft #{draft_id}</b>.")
            return

        if action == "regen_threads" and len(parts) == 2:
            draft_id = int(parts[1])
            self._clear_interactive_state()
            if not self.on_regenerate_threads:
                self._answer_cb(http, cb_id, "Chức năng viết lại Threads chưa sẵn sàng.")
                return
            self._answer_cb(http, cb_id, f"Gemini Helium đang viết góc Threads mới cho Draft #{draft_id}...")
            self._send_admin_text(http, f"Đang dùng Gemini Helium viết lại góc Threads mới cho <b>Draft #{draft_id}</b>...")
            try:
                updated = self.on_regenerate_threads(draft_id)
                self.send_draft_for_approval(updated, client=http)
            except Exception as exc:
                logger.exception("Threads regeneration failed")
                self._send_admin_text(http, f"Lỗi khi viết lại Threads: {html.escape(str(exc))}")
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
            self._clear_interactive_state()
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
            pub_target = "threads_clean" if parts[1] == "threads_clean" else "threads"
            draft_id = int(parts[2])
            self._clear_interactive_state()
            draft = self.storage.get_draft(draft_id)
            if not draft:
                self._answer_cb(http, cb_id, "Không tìm thấy draft.")
                return

            mode_label = "bài sạch (0 link)" if pub_target == "threads_clean" else "Threads + Reply"
            self._answer_cb(http, cb_id, f"Đang đăng Draft #{draft_id} ({mode_label})...")
            results = self.publisher.publish_targets(draft, [pub_target])

            lines = [f"<b>Kết quả đăng Draft #{draft_id}:</b>"]
            for r in results:
                status_tag = "[OK]" if r.success else "[LỖI]"
                lines.append(f"{status_tag} <b>{r.target}</b>: {html.escape(r.detail)}")
            self._send_admin_text(http, "\n".join(lines))

    def _handle_message(self, http: httpx.Client, msg: dict) -> None:
        chat_id = str((msg.get("chat") or {}).get("id", ""))
        if chat_id != self.admin_chat_id:
            return
        text = (msg.get("text") or "").strip()
        if not text:
            return

        if text.startswith("/cancel"):
            had_state = bool(
                self._pending_edit or self._awaiting_deal_link or self._pending_deal_edit_field or self._pending_deal
            )
            self._pending_deal = None
            self._clear_interactive_state()
            self._send_admin_text(
                http,
                "Đã hủy thao tác hiện tại." if had_state else "Hiện không có thao tác nào đang mở.",
            )
            return

        if text.startswith("/start") or text.startswith("/menu") or text.startswith("/help"):
            self._clear_interactive_state()
            self.send_main_menu(client=http)
            return

        if text.startswith("/stats"):
            self._send_stats(http)
            return

        if text.startswith("/latest"):
            self._clear_interactive_state()
            self._send_latest_draft(http)
            return

        if text.startswith("/adddeal"):
            self._clear_interactive_state()
            self._handle_add_deal(http, text)
            return

        if text.startswith("/deals"):
            self._handle_list_deals(http)
            return

        if text.startswith("/deldeal"):
            self._handle_delete_deal(http, text)
            return

        if text.startswith("/edit"):
            tokens = text.split()
            draft = (
                self.storage.get_draft(int(tokens[1]))
                if len(tokens) >= 2 and tokens[1].isdigit()
                else self.storage.get_latest_draft()
            )
            if not draft:
                self._send_admin_text(http, "Không tìm thấy bản nháp nào để chỉnh sửa.")
                return
            self._clear_interactive_state()
            self._send_edit_menu(http, draft)
            return

        if text.startswith("/clear"):
            self._chat_history.clear()
            self._send_admin_text(http, "Đã xóa lịch sử trò chuyện AI. Bạn có thể bắt đầu chủ đề mới!")
            return

        if text.startswith("/run"):
            self._clear_interactive_state()
            topic_arg = text[len("/run") :].strip() or None
            self._trigger_post_run(http, topic=topic_arg)
            return

        if self._pending_deal_edit_field and self._pending_deal:
            self._apply_pending_deal_field_edit(http, text)
            return

        if self._awaiting_deal_link:
            self._awaiting_deal_link = False
            self._inspect_and_preview_deal_url(http, text)
            return

        if self._pending_edit:
            self._apply_manual_edit(http, text)
            return

        if re.fullmatch(r"https?://\S+", text):
            self._inspect_and_preview_deal_url(http, text)
            return

        if self.on_chat:
            self._handle_free_chat(http, text)

    def _handle_free_chat(self, http: httpx.Client, text: str) -> None:
        assert self.on_chat is not None
        try:
            http.post(
                f"{self.base_url}/sendChatAction",
                json={"chat_id": self.admin_chat_id, "action": "typing"},
            )
        except Exception:
            pass
        try:
            reply = self.on_chat(text, list(self._chat_history))
            self._chat_history.append(("user", text))
            self._chat_history.append(("model", reply))
            if len(self._chat_history) > 20:
                self._chat_history = self._chat_history[-20:]
            self._send_plain_text(http, reply)
        except Exception as exc:
            logger.exception("Free chat failed")
            self._send_admin_text(
                http,
                f"<b>AI đang bận hoặc gặp lỗi</b>: <code>{html.escape(str(exc)[:300])}</code>\n"
                "Bạn thử nhắn lại sau vài giây nhé.",
            )

    def _send_plain_text(self, http: httpx.Client, text: str) -> None:
        chunk_size = 4000
        cleaned = text.strip() or "(Trống)"
        for idx in range(0, len(cleaned), chunk_size):
            http.post(
                f"{self.base_url}/sendMessage",
                json={
                    "chat_id": self.admin_chat_id,
                    "text": cleaned[idx : idx + chunk_size],
                    "disable_web_page_preview": True,
                },
            )

    def notify_admin(self, html_text: str, client: httpx.Client | None = None) -> None:
        if not self.is_configured:
            return
        own = client is None
        http = client or httpx.Client(timeout=self.timeout)
        try:
            self._send_admin_text(http, html_text)
        finally:
            if own:
                http.close()

    def _trigger_post_run(self, http: httpx.Client, topic: str | None = None) -> None:
        if not self.on_trigger_post:
            self._send_admin_text(http, "Chức năng /run chưa được gắn callback.")
            return
        topic_msg = f" chủ đề <b>{html.escape(TOPIC_LABELS.get(topic, topic))}</b>" if topic else " đa chủ đề"
        self._send_admin_text(http, f"Đang săn xu hướng{topic_msg}, lọc deal phù hợp và soạn bài Threads...")
        try:
            draft = self.on_trigger_post(topic)
            self.send_draft_for_approval(draft, client=http)
        except Exception as exc:
            logger.exception("Post generation failed for topic=%s", topic)
            self._send_admin_text(
                http,
                f"<b>Không tạo được bản nháp</b>: <code>{html.escape(str(exc)[:400])}</code>\n"
                "Hãy thử lại sau ít phút hoặc chọn chủ đề khác từ <code>/menu</code>.",
            )

    def _send_latest_draft(self, http: httpx.Client) -> None:
        draft = self.storage.get_latest_draft()
        if not draft:
            self._send_admin_text(http, "Chưa có bản nháp nào.")
        else:
            self.send_draft_for_approval(draft, client=http)

    def _send_stats(self, http: httpx.Client) -> None:
        st = self.storage.get_stats()
        custom_deals = len(self.storage.list_curated_deals())
        self._send_admin_text(
            http,
            "<b>Thống kê hệ thống</b>\n"
            f"- Tin đã quét / đã dùng: {st['seen_news']} / {st['published_news']}\n"
            f"- Mốc giá đã theo dõi: {st['tracked_price_points']}\n"
            f"- Deal trong kho DB / đã đăng: {custom_deals} / {st['published_deals']}\n"
            f"- Drafts (tổng / chờ duyệt): {st['drafts_total']} / {st['drafts_pending']}\n"
            f"- Lượt đăng Threads thành công: {st['publish_success']}",
        )

    def _handle_add_deal(self, http: httpx.Client, text: str) -> None:
        raw_body = text[len("/adddeal") :].strip()
        if not raw_body:
            self._awaiting_deal_link = True
            self._pending_deal = None
            self._send_admin_text(
                http,
                "<b>Thêm link Deal tự động</b>\n"
                "Chỉ cần gửi <b>1 đường link Affiliate</b> (Shopee, TikTok Shop, Lazada, Tiki, CellphoneS, GITIHO, ELSA, Klook...) — bot sẽ tự trích xuất <b>tên sản phẩm, giá và ghi chú</b>.\n\n"
                "<i>Hoặc nhập nhanh thủ công theo mẫu:</i>\n"
                "<code>/adddeal link | tên sản phẩm | giá | ghi chú</code>",
            )
            return

        if "|" not in raw_body:
            self._inspect_and_preview_deal_url(http, raw_body)
            return

        parts = [p.strip() for p in raw_body.split("|")]
        url = parts[0]
        title = parts[1] if len(parts) > 1 and parts[1] else ""
        price_raw = re.sub(r"[^\d]", "", parts[2]) if len(parts) > 2 else ""
        note = parts[3] if len(parts) > 3 else ""

        if not url.startswith(("http://", "https://")) or not title:
            self._send_admin_text(
                http,
                "Cần có đủ <b>link hợp lệ (https://...)</b> và <b>tên sản phẩm</b> cách nhau bởi dấu <code>|</code>.",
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
            f"Đã thêm deal <b>{html.escape(platform_name)}</b> vào kho chung!\n"
            f"- <b>ID:</b> <code>{html.escape(pid)}</code>\n"
            f"- <b>Sản phẩm:</b> {html.escape(title)}\n"
            f"- <b>Giá:</b> {html.escape(price_disp)}\n"
            f"- <b>Link:</b> {html.escape(url)}",
        )

    def _inspect_and_preview_deal_url(self, http: httpx.Client, raw_url: str) -> None:
        url_match = re.search(r"https?://\S+", raw_url)
        if not url_match:
            self._send_admin_text(
                http,
                "Không tìm thấy đường link hợp lệ (bắt đầu bằng <code>https://</code>). Hãy gửi lại link hoặc gõ <code>/cancel</code>.",
            )
            return
        url = url_match.group(0).strip()
        self._send_admin_text(http, f"Đang phân tích link và trích xuất tên sản phẩm, giá, ghi chú...\n<code>{html.escape(url)}</code>")

        if self.on_inspect_link:
            deal, metadata_found = self.on_inspect_link(url)
        else:
            source_code, platform_name = detect_affiliate_platform(url)
            deal = DealItem(
                product_id=f"{source_code.replace('curated_', '')}-{make_item_id(url)[:10]}",
                source=source_code,
                title=f"Sản phẩm {platform_name}",
                shop_name=platform_name,
                voucher_note=f"Ưu đãi trên {platform_name}.",
                affiliate_url=url,
            )
            metadata_found = False

        self._pending_deal = deal
        self._pending_deal_edit_field = None
        self._send_pending_deal_preview(http, deal, metadata_found=metadata_found)

    def _send_pending_deal_preview(
        self,
        http: httpx.Client,
        deal: DealItem,
        *,
        metadata_found: bool = True,
    ) -> None:
        price_str = deal.sale_price_display or "Chưa đọc được giá (bấm 'Sửa giá' nếu muốn điền)"
        if deal.discount_pct > 0:
            price_str += f" (-{deal.discount_pct}%)"
        warning = (
            "\n<i>Lưu ý: Trang sàn này chặn đọc tự động phần tên/giá, bạn bấm nút bên dưới để chỉnh nhanh trước khi lưu nhé.</i>"
            if not metadata_found
            else ""
        )
        http.post(
            f"{self.base_url}/sendMessage",
            json={
                "chat_id": self.admin_chat_id,
                "text": (
                    "<b>THÔNG TIN SẢN PHẨM TRÍCH XUẤT TỪ LINK</b>\n\n"
                    f"- <b>Nền tảng:</b> {html.escape(deal.shop_name or deal.source)}\n"
                    f"- <b>Tên sản phẩm:</b> {html.escape(deal.title)}\n"
                    f"- <b>Giá bán:</b> {html.escape(price_str)}\n"
                    f"- <b>Ghi chú:</b> {html.escape(deal.voucher_note or '-')}\n"
                    f"- <b>Link:</b> {html.escape(deal.affiliate_url)}"
                    f"{warning}\n\n"
                    "Bấm <b>Lưu vào kho Deal</b> hoặc chọn sửa nhanh bên dưới:"
                ),
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
                "reply_markup": self.build_deal_preview_keyboard(),
            },
        )

    def _apply_pending_deal_field_edit(self, http: httpx.Client, new_text: str) -> None:
        assert self._pending_deal is not None and self._pending_deal_edit_field is not None
        field = self._pending_deal_edit_field
        if field == "sale_price":
            digits = re.sub(r"[^\d]", "", new_text)
            if not digits.isdigit():
                self._send_admin_text(http, "Giá không hợp lệ — chỉ nhập số (VD: 399000), hoặc gõ <code>/cancel</code>.")
                return
            self._pending_deal = self._pending_deal.model_copy(update={"sale_price": int(digits)})
        elif field == "title":
            self._pending_deal = self._pending_deal.model_copy(update={"title": new_text.strip()[:150]})
        elif field == "voucher_note":
            pct_match = re.search(r"(\d{1,2})\s*%", new_text)
            updates: dict[str, object] = {"voucher_note": new_text.strip()[:300]}
            if pct_match and self._pending_deal.discount_pct == 0:
                updates["discount_pct"] = int(pct_match.group(1))
            self._pending_deal = self._pending_deal.model_copy(update=updates)

        self._pending_deal_edit_field = None
        self._send_pending_deal_preview(http, self._pending_deal, metadata_found=True)

    def _handle_list_deals(self, http: httpx.Client) -> None:
        deals = self.storage.list_curated_deals()
        if not deals:
            self._send_admin_text(
                http,
                "Kho deal tùy chọn trên DB đang trống (hệ thống vẫn đang dùng file <code>curated_deals.json</code> và AccessTrade).\n"
                "Dùng <code>/adddeal &lt;link&gt;</code> để thêm link TikTok Shop / Shopee / Lazada / SaaS ngay!",
            )
            return
        lines = [f"<b>Kho deal đa nền tảng đang bật ({len(deals)}):</b>"]
        for d in deals[:15]:
            price_disp = d.sale_price_display or "Ưu đãi"
            lines.append(
                f"- <code>{html.escape(d.product_id)}</code> [{html.escape(d.shop_name or d.source)}] "
                f"{html.escape(d.title[:55])} — <b>{html.escape(price_disp)}</b>"
            )
        lines.append("\nGỡ deal hết hạn: <code>/deldeal &lt;ID&gt;</code>")
        self._send_admin_text(http, "\n".join(lines))

    def _handle_delete_deal(self, http: httpx.Client, text: str) -> None:
        tokens = text.split(maxsplit=1)
        if len(tokens) < 2 or not tokens[1].strip():
            self._send_admin_text(http, "Cách dùng: <code>/deldeal &lt;ID&gt;</code> (xem ID bằng lệnh <code>/deals</code>).")
            return
        pid = tokens[1].strip()
        ok = self.storage.deactivate_curated_deal(pid)
        if ok:
            self._send_admin_text(http, f"Đã gỡ deal <code>{html.escape(pid)}</code> khỏi kho.")
        else:
            self._send_admin_text(http, f"Không tìm thấy deal có ID <code>{html.escape(pid)}</code>.")

    def _send_edit_menu(self, http: httpx.Client, draft: DraftRecord) -> None:
        http.post(
            f"{self.base_url}/sendMessage",
            json={
                "chat_id": self.admin_chat_id,
                "text": (
                    f"<b>Chỉnh sửa thủ công — Draft #{draft.id} ({draft.run_date})</b>\n"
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
            f"<b>Đang sửa: {html.escape(str(meta['label']))} (Draft #{draft.id})</b>\n"
            f"<i>{html.escape(str(meta['hint']))}</i>\n\n"
            f"Copy nội dung hiện tại bên dưới, sửa lại rồi <b>gửi tin nhắn mới</b> "
            f"(hoặc gõ <code>/cancel</code> để hủy):",
        )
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
                f"Nội dung quá dài (<b>{len(new_text)}/{max_len} ký tự</b> cho mục "
                f"<b>{html.escape(str(meta['label']))}</b>).\n"
                f"Vui lòng rút gọn và gửi lại, hoặc gõ <code>/cancel</code> để hủy.",
            )
            return

        draft = self.storage.get_draft(draft_id)
        if not draft:
            self._pending_edit = None
            self._send_admin_text(http, f"Không tìm thấy Draft #{draft_id}.")
            return

        updated_pack = draft.content_pack.model_copy(update={field_name: new_text})
        updated_draft = self.storage.update_draft_content(draft_id, updated_pack)
        if not updated_draft:
            self._pending_edit = None
            self._send_admin_text(http, f"Lưu thất bại Draft #{draft_id}.")
            return

        if self.on_rerender_draft:
            self.on_rerender_draft(updated_draft)

        self._pending_edit = None
        self._send_admin_text(
            http,
            f"Đã cập nhật <b>{html.escape(str(meta['label']))}</b> cho <b>Draft #{draft_id}</b> "
            f"({len(new_text)} ký tự). Bản xem trước mới nhất:",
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
