from __future__ import annotations

import httpx
import respx

from niche_engine.config import AppSettings
from niche_engine.models import ContentPack, DealItem
from niche_engine.pipeline import create_storage
from niche_engine.storage import EngineStorage
from niche_engine.supabase_storage import SupabaseStorage


def test_create_storage_switches_between_sqlite_and_supabase(tmp_path) -> None:
    local_settings = AppSettings(_env_file=None, database_path=str(tmp_path / "local.db"))
    assert isinstance(create_storage(local_settings), EngineStorage)

    sb_settings = AppSettings(
        _env_file=None,
        supabase_url="https://demo-proj.supabase.co",
        supabase_service_role_key="sb-secret-key",
    )
    assert isinstance(create_storage(sb_settings), SupabaseStorage)


def test_supabase_storage_draft_crud_and_fake_discount() -> None:
    base = "https://demo-proj.supabase.co/rest/v1"
    pack = ContentPack(
        newsletter_subject="Bản tin sáng",
        email_intro="Chào sáng",
        telegram_digest="<b>Tin sáng</b>",
        threads_main_post="Góc nhìn AI sáng nay.",
        threads_reply_post="Deal ngon: https://s.shopee.vn/2VuT9USqL7",
        card_headline="Bản tin sáng",
        card_subheadline="Điểm tin công nghệ",
        card_highlights=["Tin 1"],
    )

    with respx.mock:
        respx.post(f"{base}/drafts").mock(
            return_value=httpx.Response(
                201,
                json=[
                    {
                        "id": 42,
                        "run_date": "2026-12-30",
                        "status": "pending",
                        "content_json": pack.model_dump(mode="json"),
                        "email_html": "<html>ok</html>",
                        "card_path": "",
                        "news_ids_json": ["n1"],
                        "deal_ids_json": ["d1"],
                        "admin_message_id": None,
                        "published_targets_json": [],
                        "created_at": "2026-12-30T00:00:00+00:00",
                    }
                ],
            )
        )
        respx.get(f"{base}/price_history").mock(
            return_value=httpx.Response(200, json=[{"sale_price": 400000}])
        )
        respx.post(f"{base}/price_history").mock(return_value=httpx.Response(201))

        storage = SupabaseStorage("https://demo-proj.supabase.co", "sb-secret")
        draft = storage.save_draft("2026-12-30", pack, "<html>ok</html>", "", ["n1"], ["d1"])
        assert draft.id == 42
        assert draft.content_pack.threads_main_post == "Góc nhìn AI sáng nay."

        inflated = DealItem(
            product_id="p1",
            source="shopee",
            title="Sạc GaN",
            original_price=750000,
            sale_price=500000,
            discount_pct=33,
            affiliate_url="https://s.shopee.vn/p1",
        )
        real_pct, is_fake = storage.record_deal_price(inflated)
        assert real_pct == 0
        assert is_fake is True
