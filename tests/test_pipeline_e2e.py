from __future__ import annotations

from pathlib import Path

import httpx
import respx

from niche_engine.config import AppSettings
from niche_engine.models import NewsItem
from niche_engine.pipeline import ThreadsPipeline, _parse_vnd_display


def test_end_to_end_threads_pipeline_and_approval_bot(tmp_path: Path, monkeypatch) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    monkeypatch.chdir(repo_root)

    fake_news = [
        NewsItem(
            item_id="e2e-1",
            title="Google cập nhật Gemini API Free Tier cho lập trình viên",
            url="https://ai.google.dev/news/1",
            source="TechCrunch AI",
            summary="Giúp xây dựng các agent tự động tiết kiệm chi phí.",
        ),
        NewsItem(
            item_id="e2e-2",
            title="Xu hướng bàn làm việc tối giản 2026",
            url="https://vnexpress.net/setup-2026",
            source="VnExpress Số Hóa",
            summary="Góc setup gọn nhẹ kết hợp đèn màn hình và sạc GaN.",
        ),
    ]
    monkeypatch.setattr("niche_engine.agents.scout.fetch_rss_feed", lambda *a, **kw: fake_news)

    settings = AppSettings(
        _env_file=None,
        database_path=str(tmp_path / "engine.db"),
        output_dir=str(tmp_path / "output"),
        telegram_bot_token="botXYZ",
        telegram_admin_chat_id="99999",
        threads_user_id="u123",
        threads_access_token="tok-xyz",
    )
    pipeline = ThreadsPipeline(settings=settings)
    draft = pipeline.run_post(dry_run=True, offline_llm=True)

    assert draft.id == 1
    assert draft.status == "pending"

    out_dir = tmp_path / "output" / draft.run_date
    assert not (out_dir / "newsletter_preview.html").exists()
    assert not (out_dir / "telegram_preview.html").exists()
    assert (out_dir / "threads_preview.txt").exists()
    assert (out_dir / "content_pack.json").exists()

    # Simulate Admin clicking 'pub:threads:1' on private Telegram control bot
    with respx.mock:
        respx.post("https://api.telegram.org/botbotXYZ/answerCallbackQuery").mock(
            return_value=httpx.Response(200, json={"ok": True})
        )
        respx.post("https://api.telegram.org/botbotXYZ/sendMessage").mock(
            return_value=httpx.Response(200, json={"ok": True, "result": {"message_id": 889}})
        )
        respx.post("https://graph.threads.net/v1.0/u123/threads").mock(
            side_effect=[
                httpx.Response(200, json={"id": "creation_main"}),
                httpx.Response(200, json={"id": "creation_reply"}),
            ]
        )
        respx.get("https://graph.threads.net/v1.0/creation_main").mock(
            return_value=httpx.Response(200, json={"status": "FINISHED"})
        )
        respx.get("https://graph.threads.net/v1.0/creation_reply").mock(
            return_value=httpx.Response(200, json={"status": "FINISHED"})
        )
        respx.post("https://graph.threads.net/v1.0/u123/threads_publish").mock(
            side_effect=[
                httpx.Response(200, json={"id": "post_main_1"}),
                httpx.Response(200, json={"id": "post_reply_2"}),
            ]
        )
        monkeypatch.setattr("niche_engine.agents.publisher.time.sleep", lambda *_a, **_kw: None)

        with httpx.Client() as http:
            # Unauthorized user must be blocked
            pipeline.approval_bot._handle_callback(
                http,
                {
                    "id": "cb_bad",
                    "data": "pub:threads:1",
                    "message": {"chat": {"id": 11111}},
                },
            )
            assert pipeline.storage.get_draft(1).status == "pending"  # type: ignore[union-attr]

            # Authorized admin approves Threads publish
            pipeline.approval_bot._handle_callback(
                http,
                {
                    "id": "cb_ok",
                    "data": "pub:threads:1",
                    "message": {"chat": {"id": 99999}},
                },
            )

    updated = pipeline.storage.get_draft(1)
    assert updated is not None
    assert updated.status == "published"
    assert "threads" in updated.published_targets
    assert pipeline.storage.is_news_published("e2e-1") is True


def test_telegram_manual_edit_flow_and_validation(tmp_path: Path, monkeypatch) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    monkeypatch.chdir(repo_root)

    fake_news = [
        NewsItem(
            item_id="edit-1",
            title="Tin AI mới sáng nay",
            url="https://ai.google.dev/news/edit-1",
            source="TechCrunch AI",
            summary="Tóm tắt ngắn.",
        )
    ]
    monkeypatch.setattr("niche_engine.agents.scout.fetch_rss_feed", lambda *a, **kw: fake_news)

    settings = AppSettings(
        _env_file=None,
        database_path=str(tmp_path / "engine.db"),
        output_dir=str(tmp_path / "output"),
        telegram_bot_token="botXYZ",
        telegram_admin_chat_id="99999",
    )
    pipeline = ThreadsPipeline(settings=settings)
    draft = pipeline.run_post(dry_run=True, offline_llm=True)

    with respx.mock:
        respx.post("https://api.telegram.org/botbotXYZ/answerCallbackQuery").mock(
            return_value=httpx.Response(200, json={"ok": True})
        )
        respx.post("https://api.telegram.org/botbotXYZ/sendMessage").mock(
            return_value=httpx.Response(200, json={"ok": True, "result": {"message_id": 902}})
        )

        with httpx.Client() as http:
            # 1. Admin clicks "Sửa Threads Main"
            pipeline.approval_bot._handle_callback(
                http,
                {"id": "cb2", "data": f"edit:threads_main_post:{draft.id}", "message": {"chat": {"id": 99999}}},
            )
            assert pipeline.approval_bot._pending_edit == {
                "draft_id": draft.id,
                "field": "threads_main_post",
            }

            # 2. Over-limit message (>500 chars) is rejected and keeps edit session open
            pipeline.approval_bot._handle_message(
                http,
                {"chat": {"id": 99999}, "text": "a" * 520},
            )
            assert pipeline.approval_bot._pending_edit is not None

            # 3. Valid manual edit saves to SQLite, updates preview file, and clears edit state
            new_threads = "Bản Threads tự chỉnh tay siêu gọn, đúng gu sáng nay!"
            pipeline.approval_bot._handle_message(
                http,
                {"chat": {"id": 99999}, "text": new_threads},
            )
            assert pipeline.approval_bot._pending_edit is None

            refreshed = pipeline.storage.get_draft(draft.id)
            assert refreshed is not None
            assert refreshed.content_pack.threads_main_post == new_threads
            assert new_threads in (tmp_path / "output" / draft.run_date / "threads_preview.txt").read_text(
                encoding="utf-8"
            )

            # 4. /cancel exits an active edit cleanly
            pipeline.approval_bot._handle_callback(
                http,
                {"id": "cb3", "data": f"edit:threads_reply_post:{draft.id}", "message": {"chat": {"id": 99999}}},
            )
            assert pipeline.approval_bot._pending_edit is not None
            pipeline.approval_bot._handle_message(http, {"chat": {"id": 99999}, "text": "/cancel"})
            assert pipeline.approval_bot._pending_edit is None

            # 5. /adddeal -> /deals -> /deldeal supports TikTok Shop & multi-platform affiliate links
            pipeline.approval_bot._handle_message(
                http,
                {
                    "chat": {"id": 99999},
                    "text": "/adddeal https://vt.tiktok.com/ZSMdemo123/ | Tai nghe Soundcore R50i NC | 399000 | Giảm 40% TikTok Shop Mall",
                },
            )
            saved_deals = pipeline.storage.list_curated_deals()
            assert len(saved_deals) == 1
            assert saved_deals[0].source == "curated_tiktokshop"
            assert saved_deals[0].shop_name == "TikTok Shop"
            assert saved_deals[0].sale_price == 399000
            assert saved_deals[0].discount_pct == 40

            pipeline.approval_bot._handle_message(http, {"chat": {"id": 99999}, "text": "/deals"})
            pipeline.approval_bot._handle_message(
                http,
                {"chat": {"id": 99999}, "text": f"/deldeal {saved_deals[0].product_id}"},
            )
            assert pipeline.storage.list_curated_deals() == []

            # 6. _trigger_post_run catches exceptions and sends error message to admin cleanly
            pipeline.approval_bot.on_trigger_post = lambda _t: (_ for _ in ()).throw(RuntimeError("Gemini 503"))
            pipeline.approval_bot._handle_message(http, {"chat": {"id": 99999}, "text": "/run du-lich"})

    # 7. Price display parser preserves real VND amounts during rewrite
    assert _parse_vnd_display("149.000đ") == 149000
    assert _parse_vnd_display("Xem ưu đãi") == 0


