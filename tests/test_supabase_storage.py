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
        supabase_service_role_key="sb_secret_demo_key",
    )
    assert isinstance(create_storage(sb_settings), SupabaseStorage)


def test_supabase_storage_draft_crud_batch_filter_and_secret_headers() -> None:
    base = "https://demo-proj.supabase.co/rest/v1"
    pack = ContentPack(
        topic_tag="Đời sống",
        post_title="Chuyện tiêu dùng của người trẻ",
        threads_main_post="Góc nhìn đời sống hôm nay.",
        threads_reply_post="Deal ngon: https://s.shopee.vn/2VuT9USqL7",
    )

    with respx.mock:
        draft_route = respx.post(f"{base}/drafts").mock(
            return_value=httpx.Response(
                201,
                json=[
                    {
                        "id": 42,
                        "run_date": "2026-12-30",
                        "status": "pending",
                        "content_json": pack.model_dump(mode="json"),
                        "news_ids_json": ["n1"],
                        "deal_ids_json": ["d1"],
                        "admin_message_id": None,
                        "published_targets_json": [],
                        "created_at": "2026-12-30T00:00:00+00:00",
                    }
                ],
            )
        )
        batch_route = respx.get(f"{base}/seen_news").mock(
            return_value=httpx.Response(200, json=[{"item_id": "n2"}])
        )
        respx.get(f"{base}/price_history").mock(
            return_value=httpx.Response(200, json=[{"sale_price": 400000}])
        )
        respx.post(f"{base}/price_history").mock(return_value=httpx.Response(201))

        storage = SupabaseStorage("https://demo-proj.supabase.co", "sb_secret_demo")
        try:
            draft = storage.save_draft("2026-12-30", pack, ["n1"], ["d1"])
            assert draft.id == 42
            assert draft.content_pack.threads_main_post == "Góc nhìn đời sống hôm nay."
            # Modern sb_secret_* keys authenticate via apikey header without Bearer JWT
            req_headers = draft_route.calls[0].request.headers
            assert req_headers.get("apikey") == "sb_secret_demo"
            assert "authorization" not in {k.lower() for k in req_headers.keys()}

            unpub = storage.filter_unpublished_news_ids(["n1", "n2", "n3"])
            assert unpub == {"n1", "n3"}
            assert batch_route.call_count == 1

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
        finally:
            storage.close()
