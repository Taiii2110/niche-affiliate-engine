from __future__ import annotations

import hashlib

import httpx
import respx

from niche_engine.agents.publisher import ThreadsPublisher
from niche_engine.integrations.accesstrade import ACCESSTRADE_OFFERS_URL, AccessTradeClient
from niche_engine.integrations.shopee import SHOPEE_GRAPHQL_URL, ShopeeAffiliateClient
from niche_engine.models import ContentPack, DealSpotlight, DraftRecord


def _sample_draft() -> DraftRecord:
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
            threads_main_post="Cuối năm nhiều người trẻ chọn tiết kiệm đi chơi thay vì mua đồ theo trend. Mọi người thấy sao?",
            threads_reply_post="Tiện đi chơi cần sạc dự phòng giá mềm 149k Mall: https://s.shopee.vn/2VuT9USqL7",
        ),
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


def test_threads_clean_organic_publish_skips_reply_and_token_refresh() -> None:
    pub = ThreadsPublisher(user_id="u123", access_token="tok-old")
    draft = _sample_draft()

    with respx.mock:
        create_route = respx.post("https://graph.threads.net/v1.0/u123/threads").mock(
            return_value=httpx.Response(200, json={"id": "creation_clean"})
        )
        respx.post("https://graph.threads.net/v1.0/u123/threads_publish").mock(
            return_value=httpx.Response(200, json={"id": "post_clean_1"})
        )
        respx.get("https://graph.threads.net/refresh_access_token").mock(
            return_value=httpx.Response(
                200,
                json={"access_token": "tok-new-60d", "token_type": "bearer", "expires_in": 5184000},
            )
        )

        res = pub.publish(draft, include_reply=False, reply_delay_seconds=0, poll_interval_seconds=0)
        assert res.success is True
        assert res.target == "threads_clean"
        assert res.external_id == "post_clean_1"
        assert create_route.call_count == 1

        new_tok, exp = ThreadsPublisher.refresh_long_lived_token("tok-old")
        assert new_tok == "tok-new-60d"
        assert exp == 5184000
