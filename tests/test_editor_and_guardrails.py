from __future__ import annotations

from pathlib import Path

from niche_engine.agents.editor import EditorAgent
from niche_engine.config import AppSettings, NicheConfig, PersonaConfig, PublishingConfig, SponsorConfig
from niche_engine.llm import GeminiRouter
from niche_engine.models import ContentPack, DealItem, DealSpotlight, EmailNewsItem, NewsItem


def _make_editor(project_root: Path, sponsor_enabled: bool = False) -> EditorAgent:
    settings = AppSettings(_env_file=None)
    # Ensure templates resolve to repo templates dir
    niche = NicheConfig(
        persona=PersonaConfig(tone="Tự nhiên", audience="Dân tech VN"),
        publishing=PublishingConfig(
            threads_link_in_reply=True,
            sponsor=SponsorConfig(
                enabled=sponsor_enabled,
                title="CloudVN VPS",
                description="Giảm 30% cho bạn đọc bản tin sáng",
                cta_text="Nhận ưu đãi",
                url="https://sponsor.example.com/techpulse",
            ),
        ),
    )
    editor = EditorAgent(settings, niche, GeminiRouter(api_key=""))
    return editor


def test_guardrails_block_hallucinated_price_and_strip_threads_main_url(monkeypatch) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    monkeypatch.chdir(repo_root)
    editor = _make_editor(repo_root)

    news = [
        NewsItem(
            item_id="n1",
            title="Gemini Flash nâng tốc độ xử lý",
            url="https://real-news.example.com/gemini",
            source="TechCrunch AI",
            summary="Cập nhật mới giúp giảm độ trễ.",
        )
    ]
    deals = [
        DealItem(
            product_id="real-deal-1",
            source="shopee_api",
            title="Củ sạc UGREEN GaN 65W",
            original_price=890_000,
            sale_price=469_000,
            discount_pct=47,
            affiliate_url="https://s.shopee.vn/REAL-AFF-LINK",
        )
    ]

    # Simulate an LLM hallucinating wrong link, wrong price, and leaking a link into Threads main post
    hallucinated = ContentPack(
        newsletter_subject="Bản tin công nghệ sáng nay",
        email_intro="Chào buổi sáng!",
        email_news_items=[
            EmailNewsItem(
                title="Gemini Flash nâng tốc độ",
                url="https://invented-hallucinated-url.invalid/x",
                summary="Tóm tắt",
                why_it_matters="Giảm chi phí chạy agent.",
            )
        ],
        deal_spotlights=[
            DealSpotlight(
                product_id="real-deal-1",
                title="Tên bịa",
                sale_price_display="100.000đ",  # wrong hallucinated price!
                discount_pct=99,  # wrong hallucinated discount!
                review_note="Sạc mát và gọn.",
                affiliate_url="https://fake-phishing-link.invalid",  # hallucinated link!
            )
        ],
        telegram_digest="<b>Bản tin sáng</b> hôm nay quên chèn link deal.",
        threads_main_post="Điểm tin sáng siêu gọn! Mua ngay tại https://s.shopee.vn/leaked-url nhé mọi người.",
        threads_reply_post="Bình luận nhưng quên gắn link affiliate.",
        card_headline="Bản tin sáng",
        card_subheadline="Điểm tin công nghệ",
        card_highlights=["Tin 1", "Tin 2", "Tin 3"],
    )

    fixed = editor.enforce_guardrails(hallucinated, news_items=news, deals=deals)

    # Exact verified price, discount, and URL must be restored
    assert fixed.deal_spotlights[0].sale_price_display == "469.000đ"
    assert fixed.deal_spotlights[0].discount_pct == 47
    assert fixed.deal_spotlights[0].affiliate_url == "https://s.shopee.vn/REAL-AFF-LINK"
    assert fixed.email_news_items[0].url == "https://real-news.example.com/gemini"

    # Threads main post MUST NOT contain any http/https link or comment-bait phrase
    assert "http://" not in fixed.threads_main_post
    assert "https://" not in fixed.threads_main_post

    # Also test stripping "mình để ... ở bên dưới" / "link dưới bình luận" AND all emojis
    bait_pack = fixed.model_copy(
        update={
            "threads_main_post": (
                "❌ Mua điện thoại 30 triệu vì tính năng AI, chưa đầy 1 năm hãng âm thầm xóa sạch 🔥.\n"
                "✅ Thực tế vẫn phải tỉnh táo.\n\n"
                "Mình để kèo phím cơ giảm 50% ở bên dưới nhé.\n"
                "Link dưới bình luận nhé 👇"
            ),
            "threads_reply_post": "👉 Deal ngon đây 🔥: https://s.shopee.vn/REAL-AFF-LINK",
        }
    )
    cleaned_bait = editor.enforce_guardrails(bait_pack, news_items=news, deals=deals)
    assert "bên dưới" not in cleaned_bait.threads_main_post.lower()
    assert "bình luận" not in cleaned_bait.threads_main_post.lower()
    assert "30 triệu" in cleaned_bait.threads_main_post
    for bad_icon in ("❌", "✅", "🔥", "👇", "👉"):
        assert bad_icon not in cleaned_bait.threads_main_post
        assert bad_icon not in cleaned_bait.threads_reply_post

    # Verified affiliate URL MUST be present in Threads reply and Telegram digest
    assert "https://s.shopee.vn/REAL-AFF-LINK" in fixed.threads_reply_post
    assert "https://s.shopee.vn/REAL-AFF-LINK" in fixed.telegram_digest


def test_offline_editor_renders_html_with_sponsor(monkeypatch) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    monkeypatch.chdir(repo_root)
    editor = _make_editor(repo_root, sponsor_enabled=True)

    news = [
        NewsItem(
            item_id="n1",
            title="AI Agent tối ưu quy trình làm việc",
            url="https://vnexpress.net/ai-agent",
            source="VnExpress Số Hóa",
            summary="Các nhóm nhỏ đang tự động hóa công việc lặp lại.",
        )
    ]
    deals = [
        DealItem(
            product_id="d1",
            source="curated",
            title="Bàn phím cơ AULA F75",
            original_price=1_350_000,
            sale_price=899_000,
            discount_pct=33,
            affiliate_url="https://s.shopee.vn/aula-f75",
        )
    ]

    pack, html_out = editor.create_content_pack(
        news_items=news,
        deals=deals,
        date_label="30/12/2026",
        offline_llm=True,
    )
    assert "CloudVN VPS" in html_out
    assert "https://s.shopee.vn/aula-f75" in html_out
    assert "https://vnexpress.net/ai-agent" in html_out
    assert len(pack.threads_main_post) <= 500
    assert len(pack.threads_reply_post) <= 500
