"""Domain models for News/Trends, Multi-Platform Deals, Threads/Telegram Content Packs, and Drafts."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Literal
from urllib.parse import urlparse, urlunparse

from pydantic import BaseModel, Field


def normalize_url(url: str) -> str:
    """Strip fragments and noisy tracking params for stable deduplication."""
    parsed = urlparse(url.strip())
    clean_query_parts = [
        part
        for part in parsed.query.split("&")
        if part and not part.lower().startswith(("utm_", "fbclid=", "gclid=", "ref="))
    ]
    return urlunparse(
        (
            parsed.scheme.lower() or "https",
            parsed.netloc.lower(),
            parsed.path.rstrip("/") or "/",
            "",
            "&".join(clean_query_parts),
            "",
        )
    )


def make_item_id(url: str) -> str:
    return hashlib.sha256(normalize_url(url).encode("utf-8")).hexdigest()[:16]


def detect_affiliate_platform(url: str) -> tuple[str, str]:
    """Return (source_code, human_platform_name) from any affiliate URL."""
    host = urlparse(url.strip()).netloc.lower()
    if "tiktok.com" in host:
        return "curated_tiktokshop", "TikTok Shop"
    if "shopee.vn" in host:
        return "curated_shopee", "Shopee"
    if "lazada.vn" in host:
        return "curated_lazada", "Lazada"
    if "tiki.vn" in host:
        return "curated_tiki", "Tiki"
    if "isclix.com" in host or "shorten.asia" in host or "accesstrade" in host:
        return "curated_accesstrade", "AccessTrade"
    clean_host = host.removeprefix("www.") or "Web"
    return "curated_direct", clean_host


def format_vnd(amount: int | float) -> str:
    if amount <= 0:
        return ""
    return f"{int(round(amount)):,}".replace(",", ".") + "đ"


class NewsItem(BaseModel):
    item_id: str
    title: str
    url: str
    source: str
    category: str = "tong-hop"
    summary: str = ""
    lang: str = "vi"
    published_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    score: float = 0.0
    why_selected: str = ""


class DealItem(BaseModel):
    product_id: str
    source: str
    title: str
    category: str = ""
    original_price: int = 0
    sale_price: int = 0
    discount_pct: int = 0
    real_discount_pct: int | None = None
    is_fake_discount_risk: bool = False
    commission_pct: float = 0.0
    rating: float = 0.0
    sold_count: int = 0
    shop_name: str = ""
    is_mall: bool = False
    affiliate_url: str
    image_url: str = ""
    voucher_note: str = ""
    highlights: list[str] = Field(default_factory=list)
    score: float = 0.0

    @property
    def sale_price_display(self) -> str:
        return format_vnd(self.sale_price)

    @property
    def original_price_display(self) -> str:
        return format_vnd(self.original_price) if self.original_price > self.sale_price else ""


class SourceStory(BaseModel):
    title: str
    url: str
    summary: str
    angle_note: str = ""


class DealSpotlight(BaseModel):
    product_id: str
    title: str
    sale_price_display: str
    original_price_display: str = ""
    discount_pct: int = 0
    review_note: str = ""
    affiliate_url: str


class ContentPack(BaseModel):
    topic_tag: str = "Đời sống"
    post_title: str = Field(default="", max_length=140)
    source_stories: list[SourceStory] = Field(default_factory=list)
    deal_spotlights: list[DealSpotlight] = Field(default_factory=list)
    threads_main_post: str
    threads_reply_post: str
    telegram_post: str
    card_headline: str
    card_subheadline: str
    card_highlights: list[str] = Field(default_factory=list)


class DraftRecord(BaseModel):
    id: int
    run_date: str
    status: Literal["pending", "approved", "published", "rejected"] = "pending"
    content_pack: ContentPack
    email_html: str = ""
    card_path: str = ""
    news_ids: list[str] = Field(default_factory=list)
    deal_ids: list[str] = Field(default_factory=list)
    admin_message_id: int | None = None
    published_targets: list[str] = Field(default_factory=list)
    created_at: str = ""


class PublishResult(BaseModel):
    target: str
    success: bool
    external_id: str = ""
    detail: str = ""
