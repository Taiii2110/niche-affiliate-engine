"""Agent 1 (Scout): Collects, deduplicates, topic-matches deals, checks real price drops, and ranks items."""

from __future__ import annotations

import logging
from pathlib import Path
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, Field

from niche_engine.config import AppSettings, NicheConfig
from niche_engine.integrations.accesstrade import AccessTradeClient
from niche_engine.integrations.local_deals import load_local_deals
from niche_engine.integrations.rss import fetch_rss_feed
from niche_engine.integrations.shopee import ShopeeAffiliateClient
from niche_engine.llm import GeminiRouter
from niche_engine.models import DealItem, NewsItem
from niche_engine.storage import EngineStorage

logger = logging.getLogger(__name__)

# Topic-to-deal keyword boosting so Editor always gets topic-relevant deals (e.g. Klook/Trip for du-lich)
TOPIC_DEAL_KEYWORDS: dict[str, tuple[str, ...]] = {
    "du-lich": ("du lịch", "klook", "trip", "vé máy bay", "khách sạn", "sim", "esim", "sạc dự phòng", "balo", "bình giữ nhiệt"),
    "cong-so": ("excel", "power bi", "gitiho", "elsa", "tiếng anh", "bàn phím", "chuột", "công sở", "văn phòng", "kỹ năng", "khóa học", "khăn giấy"),
    "cong-nghe": ("cellphones", "sạc", "bàn phím", "chuột", "tai nghe", "cáp", "điện thoại", "laptop", "ai", "elsa", "gitiho"),
    "doi-song": ("khăn giấy", "gia dụng", "tiện ích", "bình giữ nhiệt", "sạc dự phòng", "topgia", "top gia"),
    "gioi-tre": ("tai nghe", "sạc dự phòng", "bàn phím", "klook", "elsa", "khăn giấy", "tiktok"),
    "giai-tri": ("klook", "vé", "tai nghe", "sạc dự phòng", "trip", "khăn giấy"),
}


class RankedNewsPick(BaseModel):
    item_id: str
    score: float = Field(ge=0.0, le=10.0)
    why_selected: str


class NewsRankingResponse(BaseModel):
    selected: list[RankedNewsPick] = Field(default_factory=list)


class ScoutAgent:
    """Agent 1: Scouts fresh niche news & verified topic-matched deals using Light LLM ranking."""

    def __init__(
        self,
        settings: AppSettings,
        niche: NicheConfig,
        storage: EngineStorage,
        llm: GeminiRouter,
    ) -> None:
        self.settings = settings
        self.niche = niche
        self.storage = storage
        self.llm = llm
        self.shopee = ShopeeAffiliateClient(settings.shopee_app_id, settings.shopee_secret)
        self.accesstrade = AccessTradeClient(
            settings.accesstrade_api_token,
            utm_source=settings.accesstrade_utm_source,
        )

    def scout_news(self, *, offline_llm: bool = False, topic: str | None = None) -> list[NewsItem]:
        fetched_all: list[NewsItem] = []
        seen_batch: set[str] = set()
        topic_clean = (topic or "").strip().lower()

        feeds = self.niche.news.rss_feeds
        if topic_clean:
            matched_feeds = [
                f for f in feeds
                if topic_clean in f.category.lower() or topic_clean in f.name.lower()
            ]
            if matched_feeds:
                feeds = matched_feeds

        with httpx.Client(timeout=15.0, follow_redirects=True) as http:
            for feed in feeds:
                fetched = fetch_rss_feed(
                    feed,
                    max_age_hours=self.niche.news.max_age_hours,
                    max_items=self.niche.news.max_items_to_fetch_per_feed,
                    client=http,
                )
                for item in fetched:
                    if item.item_id in seen_batch:
                        continue
                    seen_batch.add(item.item_id)
                    fetched_all.append(item)

        if not fetched_all:
            logger.warning("ScoutAgent found 0 RSS news items.")
            return []

        # Single batch DB query instead of N separate HTTP/SQL roundtrips
        unpublished_ids = self.storage.filter_unpublished_news_ids([it.item_id for it in fetched_all])
        raw_items: list[NewsItem] = []
        for item in fetched_all:
            if item.item_id not in unpublished_ids:
                continue
            item.score = self._heuristic_news_score(item)
            raw_items.append(item)

        if not raw_items:
            logger.warning("ScoutAgent found 0 fresh unpublished news items.")
            return []

        self.storage.record_seen_news(raw_items)

        raw_items.sort(key=lambda x: x.score, reverse=True)
        candidates = raw_items[: max(16, self.niche.news.target_digest_count * 5)]
        target_n = self.niche.news.target_digest_count

        if self.llm.is_enabled and not offline_llm and len(candidates) > target_n:
            try:
                return self._rank_news_with_light_llm(candidates, target_n, topic=topic_clean)
            except Exception as exc:
                logger.warning("Light LLM news ranking failed, falling back to heuristics: %s", exc)

        return candidates[:target_n]

    def _heuristic_news_score(self, item: NewsItem) -> float:
        text = f"{item.title} {item.summary}".lower()
        boost = 0.0
        for kw in self.niche.news.keywords_boost:
            if kw.lower() in text:
                boost += 0.6
        summary_bonus = 0.3 if len(item.summary) >= 80 else 0.0
        return round(item.score + boost + summary_bonus, 3)

    def _rank_news_with_light_llm(
        self,
        candidates: list[NewsItem],
        target_n: int,
        *,
        topic: str = "",
    ) -> list[NewsItem]:
        catalog = "\n".join(
            f"- id={it.item_id} | cat={it.category} | source={it.source} | title={it.title} | summary={it.summary[:180]}"
            for it in candidates
        )
        topic_clause = f"Ưu tiên chủ đề liên quan tới '{topic}'.\n" if topic else ""
        prompt = (
            f"Chọn đúng {target_n} câu chuyện/xu hướng DỄ TẠO TRANH LUẬN & HÚT TƯƠNG TÁC NHẤT trên Threads Việt Nam "
            f"cho đối tượng: {self.niche.persona.audience}.\n"
            f"{topic_clause}"
            "ƯU TIÊN: chuyện đời sống, công sở, tiêu dùng, xu hướng giới trẻ, cảnh báo lừa đảo, giải trí, du lịch, hoặc công nghệ gần gũi đời sống.\n"
            "TRÁNH TUYỆT ĐỐI: kết quả xổ số, tin hành chính/chính trị khô khan, số liệu vĩ mô nhàm chán.\n"
            f"Danh sách ứng viên:\n{catalog}"
        )
        ranked = self.llm.generate_structured(
            tier="light",
            system_instruction=(
                "Bạn là biên tập viên nội dung Threads Việt Nam cực nhạy trend giới trẻ. "
                "Chỉ chọn item_id có trong danh sách đầu vào và trả JSON đúng schema."
            ),
            prompt=prompt,
            response_model=NewsRankingResponse,
            temperature=0.15,
        )

        by_id = {it.item_id: it for it in candidates}
        picked: list[NewsItem] = []
        for choice in ranked.selected:
            item = by_id.get(choice.item_id)
            if item and item not in picked:
                item.score = choice.score
                item.why_selected = choice.why_selected
                picked.append(item)
            if len(picked) >= target_n:
                break

        if len(picked) < target_n:
            for item in candidates:
                if item not in picked:
                    picked.append(item)
                if len(picked) >= target_n:
                    break

        return picked

    def scout_deals(self, *, topic: str | None = None) -> list[DealItem]:
        raw_deals: list[DealItem] = []
        cfg = self.niche.deals
        topic_clean = (topic or "").strip().lower()

        if self.shopee.is_configured:
            raw_deals.extend(
                self.shopee.search_hot_deals(cfg.search_keywords, limit_per_keyword=4)
            )
        # Only query AccessTrade Datafeeds/Offers when domains are explicitly enabled
        if self.accesstrade.is_configured and cfg.accesstrade_domains:
            raw_deals.extend(
                self.accesstrade.fetch_datafeed_products(
                    domains=cfg.accesstrade_domains,
                    categories=cfg.accesstrade_categories,
                    keywords=cfg.search_keywords,
                    limit=50,
                )
            )
            if len(raw_deals) < cfg.target_deal_count:
                raw_deals.extend(
                    self.accesstrade.fetch_hot_offers(cfg.search_keywords, limit=50)
                )

        # Always include cloud/DB curated deals (TikTok Shop, Shopee, Klook, Trip.com, GITIHO, ELSA, CellphoneS...)
        raw_deals.extend(self.storage.list_curated_deals())

        has_live_api = self.shopee.is_configured or self.accesstrade.is_configured
        local_path: Path = self.settings.resolve_path(cfg.local_deals_path)
        local_deals = load_local_deals(local_path)
        if has_live_api:
            local_deals = [d for d in local_deals if "/demo-" not in d.affiliate_url]
        raw_deals.extend(local_deals)

        filtered: list[DealItem] = []
        seen_ids: set[str] = set()

        for deal in raw_deals:
            if deal.product_id in seen_ids:
                continue
            seen_ids.add(deal.product_id)

            if self.storage.is_deal_in_cooldown(deal.product_id, cfg.deal_cooldown_days):
                continue

            real_discount, is_fake = self.storage.record_deal_price(deal)
            deal.real_discount_pct = real_discount
            deal.is_fake_discount_risk = is_fake

            is_curated = deal.source.startswith("curated")
            if not is_curated and deal.discount_pct < cfg.min_discount_pct:
                continue
            if deal.rating > 0 and deal.rating < cfg.min_rating:
                continue
            if deal.sold_count > 0 and deal.sold_count < cfg.min_sold:
                continue

            topic_bonus = self._topic_relevance_bonus(deal, topic_clean)
            deal.score = round(self._score_deal(deal) + (8.0 if is_curated else 0.0) + topic_bonus, 2)
            filtered.append(deal)

        filtered.sort(key=lambda d: d.score, reverse=True)

        if cfg.verify_live_urls and has_live_api:
            verified: list[DealItem] = []
            with httpx.Client(timeout=12.0, follow_redirects=True) as http:
                for deal in filtered:
                    if self._is_target_url_live(deal.affiliate_url, client=http):
                        verified.append(deal)
                    else:
                        logger.info("Skipping dead/unavailable deal URL: %s", deal.title[:60])
                    if len(verified) >= cfg.target_deal_count:
                        break
            return verified

        return filtered[: cfg.target_deal_count]

    @staticmethod
    def _topic_relevance_bonus(deal: DealItem, topic: str) -> float:
        if not topic:
            return 0.0
        keywords = TOPIC_DEAL_KEYWORDS.get(topic)
        if not keywords:
            return 0.0
        haystack = f"{deal.title} {deal.shop_name} {deal.category} {deal.voucher_note}".lower()
        hits = sum(1 for kw in keywords if kw in haystack)
        return min(30.0, hits * 15.0)

    @staticmethod
    def _is_target_url_live(affiliate_url: str, *, client: httpx.Client | None = None) -> bool:
        """Verify the ACTUAL affiliate redirect URL resolves cleanly to a live merchant page."""
        if "/demo-" in affiliate_url:
            return False
        own = client is None
        http = client or httpx.Client(timeout=12.0, follow_redirects=True)
        try:
            resp = http.get(
                affiliate_url,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
            )
            final_host = urlparse(str(resp.url)).netloc.lower()
            if "isclix.com" in final_host:
                return False
            if resp.status_code == 403 and any(
                dom in final_host for dom in ("tiktok.com", "lazada.vn", "shopee.vn")
            ):
                return True
            if resp.status_code >= 400:
                return False
            head_snippet = resp.text[:600].lower()
            if "<title>404" in head_snippet or "not found" in head_snippet[:200]:
                return False
            return True
        except Exception:
            return False
        finally:
            if own:
                http.close()

    @staticmethod
    def _score_deal(deal: DealItem) -> float:
        effective_discount = (
            deal.real_discount_pct if deal.real_discount_pct is not None else deal.discount_pct
        )
        score = (
            min(effective_discount, 60) * 0.45
            + min(deal.commission_pct, 20) * 1.1
            + deal.rating * 3.0
            + min(deal.sold_count, 5000) / 500.0
            + (4.0 if deal.is_mall else 0.0)
        )
        if deal.is_fake_discount_risk:
            score -= 25.0
        return round(score, 2)
