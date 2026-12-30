"""Application settings (.env) and niche configuration (YAML)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class RSSFeedConfig(BaseModel):
    name: str
    url: str
    lang: str = "vi"
    weight: float = 1.0


class BrandConfig(BaseModel):
    name: str = "TechPulse Sáng"
    tagline: str = "3 phút nắm gọn AI, công nghệ & deal đồ setup giảm thật mỗi sáng"
    telegram_handle: str = "@TechPulseSang"
    telegram_invite_url: str = "https://t.me/TechPulseSang"
    threads_handle: str = "@techpulsesang"
    language: str = "vi"


class PersonaConfig(BaseModel):
    tone: str
    audience: str


class NewsConfig(BaseModel):
    max_age_hours: int = 48
    max_items_to_fetch_per_feed: int = 8
    target_digest_count: int = 4
    keywords_boost: list[str] = Field(default_factory=list)
    rss_feeds: list[RSSFeedConfig] = Field(default_factory=list)


class DealsConfig(BaseModel):
    target_deal_count: int = 2
    min_discount_pct: int = 15
    min_rating: float = 4.5
    min_sold: int = 20
    deal_cooldown_days: int = 7
    verify_live_urls: bool = True
    search_keywords: list[str] = Field(default_factory=list)
    accesstrade_domains: list[str] = Field(default_factory=lambda: ["tiki.vn"])
    accesstrade_categories: list[str] = Field(default_factory=lambda: ["electronic_accessories"])
    local_deals_path: str = "data/curated_deals.json"
    deal_rss_feeds: list[RSSFeedConfig] = Field(default_factory=list)


class SponsorConfig(BaseModel):
    enabled: bool = False
    title: str = ""
    description: str = ""
    cta_text: str = "Tìm hiểu thêm"
    url: str = ""


class PublishingConfig(BaseModel):
    threads_link_in_reply: bool = True
    generate_visual_card: bool = True
    sponsor: SponsorConfig = Field(default_factory=SponsorConfig)


class NicheConfig(BaseModel):
    brand: BrandConfig = Field(default_factory=BrandConfig)
    persona: PersonaConfig
    news: NewsConfig = Field(default_factory=NewsConfig)
    deals: DealsConfig = Field(default_factory=DealsConfig)
    publishing: PublishingConfig = Field(default_factory=PublishingConfig)


class AppSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Gemini API (Free Tier supported via Google AI Studio)
    gemini_api_key: str = ""
    gemini_light_model: str = "gemini-4-helium"
    gemini_light_thinking_level: str = "HIGH"
    gemini_smart_model: str = "gemini-4-helium"
    gemini_smart_thinking_level: str = "MEDIUM"

    # Telegram
    telegram_bot_token: str = ""
    telegram_admin_chat_id: str = ""
    telegram_channel_id: str = ""

    # Affiliate providers
    shopee_app_id: str = ""
    shopee_secret: str = ""
    accesstrade_api_token: str = ""
    accesstrade_utm_source: str = "niche_morning_brief"

    # Threads Graph API
    threads_user_id: str = ""
    threads_access_token: str = ""

    # Email Newsletter
    email_provider: Literal["resend", "smtp"] = "resend"
    resend_api_key: str = ""
    email_from: str = "Morning Brief <brief@example.com>"
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""

    # Supabase shared cloud DB (optional — falls back to local SQLite when blank)
    supabase_url: str = ""
    supabase_service_role_key: str = ""

    # Runtime paths
    niche_config_path: str = "config/niche.yaml"
    database_path: str = "data/engine.db"
    output_dir: str = "output"
    timezone: str = "Asia/Ho_Chi_Minh"

    @property
    def project_root(self) -> Path:
        return Path.cwd()

    def resolve_path(self, raw_path: str) -> Path:
        path = Path(raw_path)
        return path if path.is_absolute() else (self.project_root / path)


def load_niche_config(path: Path) -> NicheConfig:
    with path.open("r", encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    return NicheConfig.model_validate(raw)
