from __future__ import annotations

from pathlib import Path

import httpx
import respx

from niche_engine.config import AppSettings
from niche_engine.integrations.link_inspector import inspect_affiliate_link
from niche_engine.pipeline import MorningPipeline


def test_link_inspector_extracts_jsonld_title_price_and_preserves_affiliate_url() -> None:
    short_url = "https://shorten.asia/demoCell1"
    dest_url = "https://cellphones.com.vn/tai-nghe-soundcore-r50i-nc.html"
    sample_html = """
    <html>
      <head>
        <title>Tai nghe Soundcore R50i NC chính hãng</title>
        <script type="application/ld+json">
        {
          "@type": "Product",
          "name": "Tai nghe Bluetooth Anker Soundcore R50i NC",
          "description": "Chống ồn chủ động 42dB, pin 45 giờ, giá đỡ điện thoại tích hợp trên hộp sạc.",
          "brand": {"@type": "Brand", "name": "Anker Soundcore"},
          "offers": {"@type": "Offer", "price": "399000", "highPrice": "690000"}
        }
        </script>
      </head>
      <body>Tai nghe Bluetooth Anker Soundcore R50i NC 399.000đ</body>
    </html>
    """
    with respx.mock:
        respx.get(short_url).mock(
            return_value=httpx.Response(302, headers={"Location": dest_url})
        )
        respx.get(dest_url).mock(return_value=httpx.Response(200, text=sample_html))

        deal, found = inspect_affiliate_link(short_url, llm=None)
        assert found is True
        assert deal.affiliate_url == short_url  # original tracked affiliate URL preserved!
        assert "Soundcore R50i NC" in deal.title
        assert deal.sale_price == 399000
        assert deal.original_price == 690000
        assert deal.discount_pct == 42
        assert "42dB" in deal.voucher_note


def test_telegram_menu_and_one_link_adddeal_workflow(tmp_path: Path, monkeypatch) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    monkeypatch.chdir(repo_root)

    settings = AppSettings(
        _env_file=None,
        database_path=str(tmp_path / "engine.db"),
        output_dir=str(tmp_path / "output"),
        telegram_bot_token="botXYZ",
        telegram_admin_chat_id="99999",
        telegram_channel_id="@PublicChannel",
    )
    pipeline = MorningPipeline(settings=settings)

    short_url = "https://vt.tiktok.com/ZSMtest999/"
    with respx.mock:
        respx.post("https://api.telegram.org/botbotXYZ/setMyCommands").mock(
            return_value=httpx.Response(200, json={"ok": True, "result": True})
        )
        respx.post("https://api.telegram.org/botbotXYZ/answerCallbackQuery").mock(
            return_value=httpx.Response(200, json={"ok": True})
        )
        respx.post("https://api.telegram.org/botbotXYZ/sendMessage").mock(
            return_value=httpx.Response(200, json={"ok": True, "result": {"message_id": 501}})
        )
        respx.get(short_url).mock(
            return_value=httpx.Response(
                200,
                text="<html><head><meta property='og:title' content='Chuột công thái học UGREEN Silent'/><meta property='og:description' content='Giảm tiếng click 90%, kết nối 2 mode Bluetooth + 2.4G'/></head><body>Giá ưu đãi 249.000đ</body></html>",
            )
        )

        with httpx.Client() as http:
            # 1. Register official '/' command menu
            assert pipeline.approval_bot.register_bot_commands(client=http) is True

            # 2. User opens /menu and taps "Thêm link Deal tự động"
            pipeline.approval_bot._handle_message(http, {"chat": {"id": 99999}, "text": "/menu"})
            pipeline.approval_bot._handle_callback(
                http,
                {"id": "cb_add", "data": "cmd:adddeal", "message": {"chat": {"id": 99999}}},
            )
            assert pipeline.approval_bot._awaiting_deal_link is True

            # 3. User pastes just ONE bare TikTok Shop link -> bot extracts title, price, note
            pipeline.approval_bot._handle_message(http, {"chat": {"id": 99999}, "text": short_url})
            assert pipeline.approval_bot._pending_deal is not None
            assert "UGREEN Silent" in pipeline.approval_bot._pending_deal.title
            assert pipeline.approval_bot._pending_deal.sale_price == 249000
            assert pipeline.approval_bot._pending_deal.source == "curated_tiktokshop"

            # 4. User edits price via inline button -> saves to DB
            pipeline.approval_bot._handle_callback(
                http,
                {"id": "cb_ep", "data": "deal_edit:sale_price", "message": {"chat": {"id": 99999}}},
            )
            pipeline.approval_bot._handle_message(http, {"chat": {"id": 99999}, "text": "219000"})
            assert pipeline.approval_bot._pending_deal.sale_price == 219000

            pipeline.approval_bot._handle_callback(
                http,
                {"id": "cb_sv", "data": "deal_save", "message": {"chat": {"id": 99999}}},
            )
            saved = pipeline.storage.list_curated_deals()
            assert len(saved) == 1
            assert saved[0].sale_price == 219000
            assert saved[0].affiliate_url == short_url
