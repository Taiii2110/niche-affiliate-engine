from __future__ import annotations

import hashlib
from pathlib import Path

import httpx
import respx
from PIL import Image

from niche_engine.agents.publisher import TelegramPublisher, ThreadsPublisher
from niche_engine.config import BrandConfig
from niche_engine.integrations.accesstrade import ACCESSTRADE_OFFERS_URL, AccessTradeClient
from niche_engine.integrations.shopee import SHOPEE_GRAPHQL_URL, ShopeeAffiliateClient
from niche_engine.media.card_generator import generate_morning_card
from niche_engine.models import ContentPack, DealSpotlight, DraftRecord


def _sample_draft(card_path: str = "") -> DraftRecord:
    return DraftRecord(
        id=1,
        run_date="2026-12-30",
        status="pending",
        content_pack=ContentPack(
            topic_tag="Đời sống",
            post_title="Chuyện chi tiêu của người trẻ cuối năm",
            deal_spotlights=[
                DealSpotlight(
                    product_id="p1",
                    title="Sạc dự phòng GOOJODOQ 20.000mAh",
                    sale_price_display="149.000đ",
                    original_price_display="",
                    discount_pct=0,
                    review_note="Gọn nhẹ cho đi chơi và đi làm",
                    affiliate_url="https://s.shopee.vn/2VuT9USqL7",
                )
            ],
            telegram_post="<b>Nhịp Trẻ Threads</b>\nDeal: https://s.shopee.vn/2VuT9USqL7",
            threads_main_post="Cuối năm nhiều người trẻ chọn tiết kiệm đi chơi thay vì mua đồ theo trend. Mọi người thấy sao?",
            threads_reply_post="Tiện đi chơi cần sạc dự phòng giá mềm 149k Mall: https://s.shopee.vn/2VuT9USqL7",
            card_headline="Chuyện chi tiêu người trẻ",
            card_subheadline="Nhịp Trẻ Threads — 30/12/2026",
            card_highlights=[
                "Ưu tiên trải nghiệm du lịch thay vì mua theo trend",
                "Cách giữ ngân sách cuối năm đỡ hụt ví",
                "Gợi ý sạc dự phòng 20.000mAh Mall 149k",
            ],
        ),
        card_path=card_path,
    )


def test_shopee_signature_and_offer_parsing() -> None:
    client = ShopeeAffiliateClient(app_id="12345", secret="topsecret")
    payload = '{"query":"q"}'
    header = client.build_auth_header(payload, timestamp=1700000000)
    expected_sig = hashlib.sha256(f"123451700000000{payload}topsecret".encode()).hexdigest()
    assert header == f"SHA256 Credential=12345, Timestamp=1700000000, Signature={expected_sig}"

    with respx.mock:
        respx.post(SHOPEE_GRAPHQL_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": {
                        "productOfferV2": {
                            "nodes": [
                                {
                                    "itemId": "998877",
                                    "productName": "Bàn phím cơ AULA F75",
                                    "commissionRate": "0.075",
                                    "priceMin": "899000",
                                    "priceMax": "1350000",
                                    "priceDiscountRate": 33,
                                    "ratingStar": "4.9",
                                    "sales": 2500,
                                    "shopName": "AULA Mall",
                                    "shopType": [1],
                                    "offerLink": "https://s.shopee.vn/aula",
                                    "imageUrl": "https://img.shopee.vn/a.jpg",
                                }
                            ]
                        }
                    }
                },
            )
        )
        deals = client.search_hot_deals(["bàn phím cơ"])
        assert len(deals) == 1
        assert deals[0].product_id == "shopee:998877"
        assert deals[0].commission_pct == 7.5
        assert deals[0].is_mall is True
        assert deals[0].sale_price == 899000


def test_accesstrade_offers_parsing() -> None:
    at = AccessTradeClient(api_token="at-token")
    with respx.mock:
        respx.get(ACCESSTRADE_OFFERS_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "555",
                            "name": "Sale bàn phím cơ giảm 40%",
                            "merchant": "Shopee",
                            "aff_link": "https://go.isclix.com/deep_link/123",
                            "discount_percentage": 40,
                            "coupons": [{"coupon_code": "TECH30K", "coupon_desc": "Giảm 30k"}],
                        }
                    ]
                },
            )
        )
        deals = at.fetch_hot_offers(keywords=["bàn phím"])
        assert len(deals) == 1
        assert deals[0].product_id == "at:555"
        assert "TECH30K" in deals[0].voucher_note


def test_threads_two_step_publish_attaches_reply() -> None:
    pub = ThreadsPublisher(user_id="u123", access_token="tok-xyz")
    draft = _sample_draft()

    with respx.mock:
        create_route = respx.post("https://graph.threads.net/v1.0/u123/threads").mock(
            side_effect=[
                httpx.Response(200, json={"id": "creation_main"}),
                httpx.Response(200, json={"id": "creation_reply"}),
            ]
        )
        respx.post("https://graph.threads.net/v1.0/u123/threads_publish").mock(
            side_effect=[
                httpx.Response(200, json={"id": "post_main_1"}),
                httpx.Response(200, json={"id": "post_reply_2"}),
            ]
        )

        res = pub.publish(draft, reply_delay_seconds=0, poll_interval_seconds=0)
        assert res.success is True
        assert res.external_id == "post_main_1"
        assert "post_reply_2" in res.detail
        assert create_route.call_count == 2
        second_body = create_route.calls[1].request.content.decode("utf-8")
        assert "reply_to_id=post_main_1" in second_body


def test_telegram_publisher_and_card_generation(tmp_path: Path) -> None:
    card_path = generate_morning_card(
        pack=_sample_draft().content_pack,
        brand=BrandConfig(),
        date_label="30/12/2026",
        output_path=tmp_path / "card.png",
    )
    assert card_path.exists()
    with Image.open(card_path) as im:
        assert im.size == (1080, 1080)

    draft = _sample_draft(card_path=str(card_path))

    tg = TelegramPublisher(bot_token="bot123", channel_id="@TestChannel")
    with respx.mock:
        respx.post("https://api.telegram.org/botbot123/sendPhoto").mock(
            return_value=httpx.Response(200, json={"ok": True, "result": {"message_id": 777}})
        )
        res = tg.publish(draft)
        assert res.success is True
        assert res.external_id == "777"
