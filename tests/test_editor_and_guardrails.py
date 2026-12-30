from __future__ import annotations

from niche_engine.agents.editor import EditorAgent
from niche_engine.config import AppSettings, NicheConfig, PersonaConfig, PublishingConfig
from niche_engine.llm import GeminiRouter
from niche_engine.models import ContentPack, DealItem, DealSpotlight, NewsItem, SourceStory


def _make_editor() -> EditorAgent:
    settings = AppSettings(_env_file=None)
    niche = NicheConfig(
        persona=PersonaConfig(tone="Tự nhiên, đời thường, không icon", audience="Giới trẻ VN trên Threads"),
        publishing=PublishingConfig(threads_link_in_reply=True),
    )
    return EditorAgent(settings, niche, GeminiRouter(api_key=""))


def test_guardrails_block_hallucinated_price_strip_bait_and_emojis() -> None:
    editor = _make_editor()

    news = [
        NewsItem(
            item_id="n1",
            title="Cảnh báo lừa đảo dịp cuối năm",
            url="https://kenh14.vn/canh-bao-lua-dao",
            source="Kenh14",
            category="gioi-tre",
            summary="Nhiều bạn trẻ bị lừa chuyển khoản khi đặt vé du lịch.",
        )
    ]
    deals = [
        DealItem(
            product_id="real-deal-1",
            source="curated_shopee",
            title="Sạc dự phòng GOOJODOQ 20000mAh",
            original_price=290_000,
            sale_price=149_000,
            discount_pct=49,
            affiliate_url="https://s.shopee.vn/REAL-AFF-LINK",
        )
    ]

    hallucinated = ContentPack(
        topic_tag="🔥 Giới trẻ",
        post_title="✨ Cảnh báo lừa đảo",
        source_stories=[
            SourceStory(
                title="Cảnh báo lừa đảo",
                url="https://invented-hallucinated-url.invalid/x",
                summary="Tóm tắt",
                angle_note="Đáng chú ý",
            )
        ],
        deal_spotlights=[
            DealSpotlight(
                product_id="real-deal-1",
                title="Tên bịa",
                sale_price_display="10.000đ",
                discount_pct=99,
                review_note="🔥 Sạc gọn nhẹ.",
                affiliate_url="https://fake-phishing-link.invalid",
            )
        ],
        telegram_post="<b>☀️ Bài Telegram</b> quên chèn link & có emoji.",
        threads_main_post=(
            "❌ Cuối năm lắm chiêu lừa đặt vé giá rẻ quá 🔥.\n"
            "✅ Cứ đặt qua kênh uy tín cho lành https://s.shopee.vn/leaked-url\n\n"
            "Mình để kèo sạc dự phòng ở bên dưới nhé.\n"
            "Link dưới bình luận nhé 👇"
        ),
        threads_reply_post="👉 Bình luận nhưng quên gắn link 🔥.",
        card_headline="☀️ Cảnh báo lừa đảo",
        card_subheadline="Nhịp Trẻ Threads",
        card_highlights=["🔥 Tin 1"],
    )

    fixed = editor.enforce_guardrails(hallucinated, news_items=news, deals=deals)

    assert fixed.deal_spotlights[0].sale_price_display == "149.000đ"
    assert fixed.deal_spotlights[0].discount_pct == 49
    assert fixed.deal_spotlights[0].affiliate_url == "https://s.shopee.vn/REAL-AFF-LINK"
    assert fixed.source_stories[0].url == "https://kenh14.vn/canh-bao-lua-dao"

    assert "http://" not in fixed.threads_main_post
    assert "https://" not in fixed.threads_main_post
    assert "bên dưới" not in fixed.threads_main_post.lower()
    assert "bình luận" not in fixed.threads_main_post.lower()
    for bad_icon in ("❌", "✅", "🔥", "👇", "👉", "☀️", "✨"):
        assert bad_icon not in fixed.threads_main_post
        assert bad_icon not in fixed.threads_reply_post
        assert bad_icon not in fixed.telegram_post

    assert "https://s.shopee.vn/REAL-AFF-LINK" in fixed.threads_reply_post
    assert "https://s.shopee.vn/REAL-AFF-LINK" in fixed.telegram_post
    assert "&amp;" in fixed.telegram_post


def test_offline_editor_composes_clean_threads_and_telegram_pack() -> None:
    editor = _make_editor()
    news = [
        NewsItem(
            item_id="n1",
            title="Gen Z chi tiêu thế nào dịp Tết 2027",
            url="https://vnexpress.net/gen-z-chi-tieu",
            source="VnExpress Đời sống",
            category="doi-song",
            summary="Nhiều bạn trẻ ưu tiên trải nghiệm du lịch và đồ thiết thực thay vì chạy theo hàng hiệu.",
        )
    ]
    deals = [
        DealItem(
            product_id="d1",
            source="curated_tiktokshop",
            title="Tai nghe Soundcore R50i NC",
            original_price=690_000,
            sale_price=399_000,
            discount_pct=42,
            affiliate_url="https://vt.tiktok.com/ZSMtest/",
        )
    ]

    pack = editor.create_content_pack(
        news_items=news,
        deals=deals,
        date_label="30/12/2026",
        topic="doi-song",
        offline_llm=True,
    )
    assert pack.topic_tag == "doi-song"
    assert "https://" not in pack.threads_main_post
    assert "https://vt.tiktok.com/ZSMtest/" in pack.threads_reply_post
    assert "https://vt.tiktok.com/ZSMtest/" in pack.telegram_post
    assert len(pack.threads_main_post) <= 500
    assert len(pack.threads_reply_post) <= 500
