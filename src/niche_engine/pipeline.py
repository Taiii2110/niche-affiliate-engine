"""End-to-end Threads-only content pipeline: Agent 1 (Scout) -> Agent 2 (Editor) -> Admin Bot -> Agent 3 (Threads)."""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from niche_engine.agents.editor import EditorAgent
from niche_engine.agents.publisher import PublisherOrchestrator, ThreadsPublisher
from niche_engine.agents.scout import ScoutAgent
from niche_engine.bot.approval_bot import TelegramApprovalBot
from niche_engine.config import AppSettings, NicheConfig, load_niche_config
from niche_engine.integrations.link_inspector import inspect_affiliate_link
from niche_engine.llm import GeminiRouter
from niche_engine.models import DealItem, DraftRecord, PublishResult
from niche_engine.storage import EngineStorage
from niche_engine.supabase_storage import SupabaseStorage

logger = logging.getLogger(__name__)


def _parse_vnd_display(display: str) -> int:
    digits = re.sub(r"[^\d]", "", display or "")
    return int(digits) if digits.isdigit() else 0


def create_storage(settings: AppSettings) -> EngineStorage | SupabaseStorage:
    if settings.supabase_url.strip() and settings.supabase_service_role_key.strip():
        logger.info("Using Supabase shared cloud DB: %s", settings.supabase_url.strip())
        return SupabaseStorage(
            settings.supabase_url.strip(),
            settings.supabase_service_role_key.strip(),
        )
    return EngineStorage(settings.resolve_path(settings.database_path))


class ThreadsPipeline:
    """Orchestrates diverse Threads youth content creation, private Telegram remote, and Threads publishing."""

    def __init__(self, settings: AppSettings | None = None) -> None:
        self.settings = settings or AppSettings()
        self.niche: NicheConfig = load_niche_config(
            self.settings.resolve_path(self.settings.niche_config_path)
        )
        self.storage = create_storage(self.settings)
        self.llm = GeminiRouter(
            api_key=self.settings.gemini_api_key,
            light_model=self.settings.gemini_light_model,
            smart_model=self.settings.gemini_smart_model,
            light_thinking_level=self.settings.gemini_light_thinking_level,
            smart_thinking_level=self.settings.gemini_smart_thinking_level,
        )
        self.scout = ScoutAgent(self.settings, self.niche, self.storage, self.llm)
        self.editor = EditorAgent(self.settings, self.niche, self.llm)
        self.publisher = PublisherOrchestrator(self.settings, self.storage)
        self._threads_rewrite_counter = 0
        self.approval_bot = TelegramApprovalBot(
            self.settings,
            self.storage,
            self.publisher,
            on_trigger_post=lambda topic: self.run_post(dry_run=False, send_to_admin=False, topic=topic),
            on_rerender_draft=self.rerender_draft_assets,
            on_regenerate_threads=self.regenerate_threads_for_draft,
            on_inspect_link=lambda url: inspect_affiliate_link(url, self.llm),
            on_chat=self.chat_with_assistant,
        )

    def _today_labels(self) -> tuple[str, str]:
        try:
            tz = ZoneInfo(self.settings.timezone)
            now = datetime.now(tz)
        except Exception:
            now = datetime.now()
        return now.strftime("%Y-%m-%d"), now.strftime("%d/%m/%Y")

    def run_post(
        self,
        *,
        dry_run: bool = False,
        offline_llm: bool = False,
        send_to_admin: bool = True,
        topic: str | None = None,
    ) -> DraftRecord:
        run_date, date_label = self._today_labels()
        logger.info("=== Threads Pipeline Start (%s | topic=%s | dry_run=%s) ===", run_date, topic or "auto", dry_run)

        news_items = self.scout.scout_news(offline_llm=offline_llm, topic=topic)
        deals = self.scout.scout_deals(topic=topic)
        logger.info("Agent 1 Scout picked %d stories and %d deals.", len(news_items), len(deals))

        pack = self.editor.create_content_pack(
            news_items=news_items,
            deals=deals,
            date_label=date_label,
            topic=topic,
            offline_llm=offline_llm,
        )

        out_dir: Path = self.settings.resolve_path(self.settings.output_dir) / run_date
        out_dir.mkdir(parents=True, exist_ok=True)
        self._write_preview_files(out_dir, pack)

        draft = self.storage.save_draft(
            run_date=run_date,
            content_pack=pack,
            news_ids=[n.item_id for n in news_items],
            deal_ids=[d.product_id for d in deals],
        )

        if not dry_run and send_to_admin and self.approval_bot.is_configured:
            self.approval_bot.send_draft_for_approval(draft)
            logger.info("Sent Draft #%d to Telegram Admin for approval.", draft.id)

        return draft

    def rerender_draft_assets(self, draft: DraftRecord) -> None:
        out_dir: Path = self.settings.resolve_path(self.settings.output_dir) / draft.run_date
        out_dir.mkdir(parents=True, exist_ok=True)
        self._write_preview_files(out_dir, draft.content_pack)

    @staticmethod
    def _write_preview_files(out_dir: Path, pack) -> None:
        (out_dir / "threads_preview.txt").write_text(
            (
                f"=== THREADS MAIN ({len(pack.threads_main_post)} chars) ===\n"
                f"{pack.threads_main_post}\n\n"
                f"=== THREADS REPLY ({len(pack.threads_reply_post)} chars) ===\n"
                f"{pack.threads_reply_post}\n"
            ),
            encoding="utf-8",
        )
        (out_dir / "content_pack.json").write_text(
            pack.model_dump_json(indent=2),
            encoding="utf-8",
        )

    def regenerate_threads_for_draft(self, draft_id: int) -> DraftRecord:
        draft = self.storage.get_draft(draft_id)
        if not draft:
            raise ValueError(f"Không tìm thấy Draft #{draft_id}")

        deals = [
            DealItem(
                product_id=sp.product_id,
                source="curated",
                title=sp.title,
                sale_price=_parse_vnd_display(sp.sale_price_display),
                original_price=_parse_vnd_display(sp.original_price_display),
                discount_pct=sp.discount_pct,
                voucher_note=sp.review_note,
                affiliate_url=sp.affiliate_url,
            )
            for sp in draft.content_pack.deal_spotlights
        ]
        self._threads_rewrite_counter += 1
        new_main, new_reply = self.editor.regenerate_threads_only(
            existing_pack=draft.content_pack,
            deals=deals,
            angle_index=self._threads_rewrite_counter,
        )
        updated_pack = draft.content_pack.model_copy(
            update={"threads_main_post": new_main, "threads_reply_post": new_reply}
        )
        updated_draft = self.storage.update_draft_content(draft_id, updated_pack)
        assert updated_draft is not None
        self.rerender_draft_assets(updated_draft)
        return updated_draft

    def chat_with_assistant(self, message: str, history: list[tuple[str, str]]) -> str:
        """Respond to natural free-form Telegram messages using Gemini with live draft & deal context."""
        if not self.llm.is_enabled:
            return (
                "Chưa có GEMINI_API_KEY nên chưa chat tự do được. "
                "Bạn vẫn dùng được các lệnh /menu, /run, /latest, /deals hoặc dán link sản phẩm nha."
            )

        latest = self.storage.get_latest_draft()
        if latest:
            draft_ctx = (
                f"Bản nháp mới nhất (Draft #{latest.id}, ngày {latest.run_date}, chủ đề {latest.content_pack.topic_tag}):\n"
                f"- Threads Main: {latest.content_pack.threads_main_post}\n"
                f"- Threads Reply: {latest.content_pack.threads_reply_post}"
            )
        else:
            draft_ctx = "Chưa có bản nháp nào."

        deals = self.storage.list_curated_deals()[:10]
        if deals:
            deals_ctx = "\n".join(
                f"- {d.title} ({d.sale_price_display or 'Ưu đãi'}) | {d.affiliate_url}"
                for d in deals
            )
        else:
            deals_ctx = "(Chưa có deal riêng trong DB)"

        system_instruction = (
            f"Bạn là trợ lý AI riêng trên Telegram cho hệ thống nội dung & Affiliate '{self.niche.brand.name}' "
            f"(trọng tâm Threads Việt Nam: công nghệ, sức khỏe, làm đẹp, decor, đời sống).\n"
            "Trả lời bằng tiếng Việt tự nhiên, gọn gàng, đi thẳng vào ý, thân thiện như cộng sự làm content.\n"
            "Bạn có thể: trò chuyện, brainstorm ý tưởng, viết/viết lại bài Threads theo yêu cầu "
            "(ngắn gọn đời thường 70-220 ký tự, không văn mẫu AI, không emoji nếu viết bài Threads), "
            "gợi ý cách gài link affiliate tự nhiên, hoặc giải đáp mọi câu hỏi.\n"
            "Nếu người dùng muốn tạo bài tự động từ tin RSS hôm nay hay mở bảng điều khiển, nhắc nhẹ họ có thể dùng /menu hoặc /run.\n\n"
            f"NGỮ CẢNH HIỆN TẠI:\n{draft_ctx}\n\n"
            f"KHO DEAL ĐANG CÓ:\n{deals_ctx}"
        )
        return self.llm.chat_reply(
            system_instruction=system_instruction,
            history=history,
            message=message,
        )

    def publish_draft(self, draft_id: int, target: str = "threads") -> list[PublishResult]:
        draft = self.storage.get_draft(draft_id)
        if not draft:
            raise ValueError(f"Không tìm thấy Draft #{draft_id}")
        resolved = "threads_clean" if target == "threads_clean" else "threads"
        return self.publisher.publish_targets(draft, [resolved])

    def refresh_threads_token(self, *, notify_telegram: bool = True) -> dict[str, object]:
        """Auto-refresh the 60-day Threads long-lived token and store it in shared DB runtime_config."""
        stored = self.storage.get_runtime_config("threads_access_token")
        current_token = (stored[0] if stored and stored[0].strip() else self.settings.threads_access_token).strip()
        if not current_token:
            raise RuntimeError("Không tìm thấy THREADS_ACCESS_TOKEN trong DB hay .env.")

        try:
            new_token, expires_in = ThreadsPublisher.refresh_long_lived_token(current_token)
            expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)
            expires_iso = expires_at.isoformat()
            self.storage.set_runtime_config("threads_access_token", new_token, expires_at=expires_iso)
            self.publisher.threads.access_token = new_token
            days_left = round(expires_in / 86400)
            msg = (
                f"Đã tự động gia hạn <b>Threads Access Token</b> thành công (+{days_left} ngày).\n"
                f"Hạn mới: <code>{expires_at.strftime('%d/%m/%Y')}</code> (đã lưu vào Supabase dùng chung cho Bot &amp; Actions)."
            )
            if notify_telegram and self.approval_bot.is_configured:
                self.approval_bot.notify_admin(msg)
            return {"refreshed": True, "expires_at": expires_iso, "expires_in": expires_in}
        except Exception as exc:
            err_text = str(exc)
            if notify_telegram and self.approval_bot.is_configured:
                self.approval_bot.notify_admin(
                    f"<b>Cảnh báo gia hạn Threads Token</b>\nChi tiết: <code>{err_text[:400]}</code>\n"
                    "<i>(Lưu ý: Token mới tạo dưới 24h chưa thể gia hạn; nếu sắp hết hạn 60 ngày hãy kiểm tra lại trên Meta Developers.)</i>"
                )
            return {"refreshed": False, "error": err_text}


# Backwards-compatible alias
MorningPipeline = ThreadsPipeline
