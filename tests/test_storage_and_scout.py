from __future__ import annotations

from pathlib import Path

from niche_engine.agents.scout import NewsRankingResponse, RankedNewsPick, ScoutAgent
from niche_engine.config import AppSettings, NicheConfig, PersonaConfig
from niche_engine.llm import GeminiRouter
from niche_engine.models import DealItem, NewsItem, make_item_id, normalize_url
from niche_engine.storage import EngineStorage


def test_url_normalization_strips_tracking_params() -> None:
    u1 = "https://example.com/post/ai-news/?utm_source=fb&utm_medium=cpc&id=42#top"
    u2 = "https://EXAMPLE.COM/post/ai-news?id=42"
    assert normalize_url(u1) == normalize_url(u2)
    assert make_item_id(u1) == make_item_id(u2)


def test_price_history_detects_fake_discount(tmp_path: Path) -> None:
    storage = EngineStorage(tmp_path / "test.db")
    low_deal = DealItem(
        product_id="p-100",
        source="shopee_api",
        title="Sạc GaN 65W",
        original_price=700_000,
        sale_price=400_000,
        discount_pct=43,
        affiliate_url="https://s.shopee.vn/p100",
    )
    real_pct, is_fake = storage.record_deal_price(low_deal)
    assert real_pct == 43
    assert is_fake is False

    # Seller hikes sale price from 400k -> 500k while claiming 35% off
    inflated = low_deal.model_copy(
        update={"original_price": 770_000, "sale_price": 500_000, "discount_pct": 35}
    )
    real_pct_2, is_fake_2 = storage.record_deal_price(inflated)
    assert real_pct_2 == 0
    assert is_fake_2 is True


def test_deal_cooldown_and_scoring(tmp_path: Path) -> None:
    deals_json = tmp_path / "deals.json"
    deals_json.write_text(
        """
        [
          {
            "product_id": "d1",
            "source": "curated",
            "title": "Chuột công thái học A",
            "original_price": 1000000,
            "sale_price": 600000,
            "discount_pct": 40,
            "commission_pct": 8.0,
            "rating": 4.9,
            "sold_count": 1200,
            "is_mall": true,
            "affiliate_url": "https://s.shopee.vn/d1"
          },
          {
            "product_id": "d2",
            "source": "curated",
            "title": "Sản phẩm giảm ít rating thấp",
            "original_price": 500000,
            "sale_price": 460000,
            "discount_pct": 8,
            "rating": 4.1,
            "sold_count": 5,
            "affiliate_url": "https://s.shopee.vn/d2"
          }
        ]
        """,
        encoding="utf-8",
    )

    storage = EngineStorage(tmp_path / "test.db")
    settings = AppSettings(_env_file=None, database_path=str(tmp_path / "test.db"))
    niche = NicheConfig(
        persona=PersonaConfig(tone="Ngắn gọn", audience="Dev VN"),
        deals={"local_deals_path": str(deals_json), "target_deal_count": 2},
    )
    llm = GeminiRouter(api_key="")
    scout = ScoutAgent(settings, niche, storage, llm)

    picked = scout.scout_deals()
    assert [d.product_id for d in picked] == ["d1"]

    # After publishing, d1 enters cooldown and is skipped
    storage.mark_deals_published([("d1", "curated", "Chuột công thái học A")])
    assert scout.scout_deals() == []


def test_scout_deals_boosts_topic_matching_deals(tmp_path: Path) -> None:
    deals_json = tmp_path / "deals.json"
    deals_json.write_text(
        """
        [
          {
            "product_id": "office-1",
            "source": "curated_accesstrade",
            "title": "Khóa học Excel & Power BI GITIHO",
            "sale_price": 0,
            "discount_pct": 45,
            "rating": 4.9,
            "sold_count": 3000,
            "shop_name": "GITIHO",
            "is_mall": true,
            "affiliate_url": "https://shorten.asia/gitiho1"
          },
          {
            "product_id": "travel-1",
            "source": "curated_accesstrade",
            "title": "Đặt SIM du lịch và vé tham quan trên Klook",
            "sale_price": 0,
            "discount_pct": 15,
            "rating": 4.8,
            "sold_count": 500,
            "shop_name": "Klook",
            "is_mall": true,
            "affiliate_url": "https://shorten.asia/klook1"
          }
        ]
        """,
        encoding="utf-8",
    )
    storage = EngineStorage(tmp_path / "test.db")
    settings = AppSettings(_env_file=None, database_path=str(tmp_path / "test.db"))
    niche = NicheConfig(
        persona=PersonaConfig(tone="Tự nhiên", audience="Giới trẻ VN"),
        deals={"local_deals_path": str(deals_json), "target_deal_count": 1},
    )
    scout = ScoutAgent(settings, niche, storage, GeminiRouter(api_key=""))
    picked_travel = scout.scout_deals(topic="du-lich")
    assert [d.product_id for d in picked_travel] == ["travel-1"]

    picked_office = scout.scout_deals(topic="cong-so")
    assert [d.product_id for d in picked_office] == ["office-1"]


def test_scout_uses_light_llm_router_when_enabled(tmp_path: Path, monkeypatch) -> None:
    storage = EngineStorage(tmp_path / "test.db")
    settings = AppSettings(_env_file=None, database_path=str(tmp_path / "test.db"))
    niche = NicheConfig(
        persona=PersonaConfig(tone="Sắc sảo", audience="Dân công nghệ"),
        news={"target_digest_count": 2, "rss_feeds": [{"name": "FeedA", "url": "https://feed.test/rss"}]},
    )

    class DummyLLM(GeminiRouter):
        def __init__(self) -> None:
            self.api_key = "fake"
            self.light_model = "gemini-2.5-flash-lite"
            self.smart_model = "gemini-2.5-flash"
            self.usage_stats = {"light_calls": 0, "smart_calls": 0}
            self._client = object()  # type: ignore[assignment]
            self.seen_tiers: list[str] = []

        def generate_structured(self, *, tier, system_instruction, prompt, response_model, temperature=0.3):
            self.seen_tiers.append(tier)
            self.usage_stats[f"{tier}_calls"] += 1
            return NewsRankingResponse(
                selected=[
                    RankedNewsPick(item_id="id3", score=9.5, why_selected="Rất thực tế"),
                    RankedNewsPick(item_id="id1", score=8.8, why_selected="Xu hướng lớn"),
                ]
            )

    fake_items = [
        NewsItem(item_id=f"id{i}", title=f"News {i}", url=f"https://ex.com/{i}", source="FeedA", summary="Summary text")
        for i in range(1, 5)
    ]
    monkeypatch.setattr("niche_engine.agents.scout.fetch_rss_feed", lambda *a, **kw: fake_items)

    llm = DummyLLM()
    scout = ScoutAgent(settings, niche, storage, llm)
    picked = scout.scout_news()
    assert llm.seen_tiers == ["light"]
    assert [n.item_id for n in picked] == ["id3", "id1"]
    assert picked[0].why_selected == "Rất thực tế"


def test_live_url_check_blocks_broken_isclix_404_and_demo_links() -> None:
    import httpx
    import respx

    assert ScoutAgent._is_target_url_live("https://s.shopee.vn/demo-fake") is False

    broken_aff = "https://go.isclix.com/deep_link/123?url=https%3A%2F%2Ftiki.vn%2Fp1"
    with respx.mock:
        respx.get(broken_aff).mock(
            return_value=httpx.Response(
                500,
                text="<html><head><title>404</title></head><body>404 Page not found</body></html>",
            )
        )
        assert ScoutAgent._is_target_url_live(broken_aff) is False

    good_aff = "https://shorten.asia/good123"
    with respx.mock:
        respx.get(good_aff).mock(
            return_value=httpx.Response(
                302,
                headers={"Location": "https://shopee.vn/real-product-i.1.2"},
            )
        )
        respx.get("https://shopee.vn/real-product-i.1.2").mock(
            return_value=httpx.Response(200, text="<html><title>Củ sạc GaN 65W</title></html>")
        )
        assert ScoutAgent._is_target_url_live(good_aff) is True

