"""End-to-end Threads-first content pipeline: Agent 1 (Scout) -> Agent 2 (Editor) -> Approval -> Agent 3."""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from niche_engine.agents.editor import EditorAgent
from niche_engine.agents.publisher import PublisherOrchestrator
from niche_engine.agents.scout import ScoutAgent
from niche_engine.bot.approval_bot import TelegramApprovalBot
from niche_engine.config import AppSettings, NicheConfig, load_niche_config
from niche_engine.integrations.link_inspector import inspect_affiliate_link
from niche_engine.llm import GeminiRouter
from niche_engine.media.card_generator import generate_morning_card
from niche_engine.models import DealItem, DraftRecord, PublishResult
from niche_engine.storage import EngineStorage
from niche_engine.supabase_storage import SupabaseStorage

logger = logging.getLogger(__name__)


def create_storage(settings: AppSettings) -> EngineStorage | SupabaseStorage:
    if settings.supabase_url.strip() and settings.supabase_service_role_key.strip():
        logger.info("Using Supabase shared cloud DB: %s", settings.supabase_url.strip())
        return SupabaseStorage(
            settings.supabase_url.strip(),
            settings.supabase_service_role_key.strip(),
        )
    return EngineStorage(settings.resolve_path(settings.database_path))


class MorningPipeline:
    """Orchestrates diverse Threads & Telegram youth content creation and publishing."""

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
        logger.info("=== Content Pipeline Start (%s | topic=%s | dry_run=%s) ===", run_date, topic or "auto", dry_run)

        news_items = self.scout.scout_news(offline_llm=offline_llm, topic=topic)
        deals = self.scout.scout_deals()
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

        card_path_str = ""
        if self.niche.publishing.generate_visual_card:
            card_path = generate_morning_card(
                pack=pack,
                brand=self.niche.brand,
                date_label=date_label,
                output_path=out_dir / "post_card.png",
            )
            card_path_str = str(card_path)

        self._write_preview_files(out_dir, pack)

        draft = self.storage.save_draft(
            run_date=run_date,
            content_pack=pack,
            email_html="",
            card_path=card_path_str,
            news_ids=[n.item_id for n in news_items],
            deal_ids=[d.product_id for d in deals],
        )

        if not dry_run and send_to_admin and self.approval_bot.is_configured:
            self.approval_bot.send_draft_for_approval(draft)
            logger.info("Sent Draft #%d to Telegram Admin for approval.", draft.id)

        return draft

    # Backward-compatible alias for scheduled tasks / scripts
    def run_morning(
        self,
        *,
        dry_run: bool = False,
        offline_llm: bool = False,
        send_to_admin: bool = True,
        topic: str | None = None,
    ) -> DraftRecord:
        return self.run_post(
            dry_run=dry_run,
            offline_llm=offline_llm,
            send_to_admin=send_to_admin,
            topic=topic,
        )

    def rerender_draft_assets(
        self,
        draft: DraftRecord,
        regenerate_card: bool = False,
    ) -> str:
        """Re-write preview files and optionally regenerate PNG card after manual edits."""
        try:
            dt = datetime.strptime(draft.run_date, "%Y-%m-%d")
            date_label = dt.strftime("%d/%m/%Y")
        except ValueError:
            date_label = draft.run_date

        pack = draft.content_pack
        out_dir: Path = self.settings.resolve_path(self.settings.output_dir) / draft.run_date
        out_dir.mkdir(parents=True, exist_ok=True)

        card_path_str = draft.card_path
        if regenerate_card and self.niche.publishing.generate_visual_card:
            card_path = generate_morning_card(
                pack=pack,
                brand=self.niche.brand,
                date_label=date_label,
                output_path=out_dir / "post_card.png",
            )
            card_path_str = str(card_path)

        self._write_preview_files(out_dir, pack)
        return card_path_str

    @staticmethod
    def _write_preview_files(out_dir: Path, pack) -> None:
        (out_dir / "telegram_preview.html").write_text(pack.telegram_post, encoding="utf-8")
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
        """Rewrite Threads main + reply with a fresher angle using Gemini Helium."""
        draft = self.storage.get_draft(draft_id)
        if not draft:
            raise ValueError(f"Không tìm thấy Draft #{draft_id}")

        deals = [
            DealItem(
                product_id=sp.product_id,
                source="curated",
                title=sp.title,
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
        self.rerender_draft_assets(updated_draft, regenerate_card=False)
        return updated_draft

    def publish_draft(self, draft_id: int, target: str = "all") -> list[PublishResult]:
        draft = self.storage.get_draft(draft_id)
        if not draft:
            raise ValueError(f"Không tìm thấy Draft #{draft_id}")
        targets = ["threads", "telegram"] if target == "all" else [target]
        return self.publisher.publish_targets(draft, targets)
