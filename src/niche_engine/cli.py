"""CLI entrypoint for running morning digests, Telegram HITL bot, and publishing."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from niche_engine.pipeline import MorningPipeline


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except Exception:
                pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="niche-engine",
        description="Multi-Agent Niche Newsletter & Affiliate Engine (Gemini Free Tier + Telegram HITL)",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Bật log chi tiết")
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run-morning", help="Chạy Agent 1 (Scout) + Agent 2 (Editor) tạo bản tin sáng")
    p_run.add_argument("--dry-run", action="store_true", help="Chỉ xuất file preview local, không gửi Telegram")
    p_run.add_argument("--offline", action="store_true", help="Không gọi Gemini API, dùng mẫu offline để test")
    p_run.add_argument("--no-telegram", action="store_true", help="Không đẩy bản nháp về Telegram Admin")

    p_pub = sub.add_parser("publish", help="Xuất bản một Draft đã tạo ra kênh đích")
    p_pub.add_argument("draft_id", type=int, help="ID của draft trong SQLite")
    p_pub.add_argument(
        "--target",
        choices=["all", "telegram", "threads", "email"],
        default="all",
        help="Kênh xuất bản",
    )

    sub.add_parser("serve-bot", help="Chạy Telegram Approval Bot (chờ bấm nút Duyệt trên điện thoại)")

    p_sub = sub.add_parser("add-subscriber", help="Thêm email nhận bản tin sáng")
    p_sub.add_argument("email", help="Địa chỉ email")
    p_sub.add_argument("--name", default="", help="Tên người nhận (tùy chọn)")

    sub.add_parser("stats", help="Xem thống kê tin, deal, giá lịch sử và bản nháp")
    sub.add_parser("check-config", help="Kiểm tra trạng thái kết nối API trong .env và niche.yaml")
    return parser


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(message)s",
        datefmt="%H:%M:%S",
    )

    pipeline = MorningPipeline()

    if args.command == "check-config":
        s = pipeline.settings
        checks = [
            ("Niche Config", True, f"{pipeline.niche.brand.name} ({len(pipeline.niche.news.rss_feeds)} RSS feeds)"),
            (
                "Database Backend",
                True,
                f"Supabase Cloud ({s.supabase_url.strip()})"
                if (s.supabase_url.strip() and s.supabase_service_role_key.strip())
                else f"SQLite Local ({s.database_path})",
            ),
            (
                "Gemini API (Model Router)",
                pipeline.llm.is_enabled,
                f"lọc tin={s.gemini_light_model} ({s.gemini_light_thinking_level}) | viết bài={s.gemini_smart_model} ({s.gemini_smart_thinking_level})"
                if pipeline.llm.is_enabled
                else "Chưa điền GEMINI_API_KEY (sẽ chạy offline composer)",
            ),
            (
                "Telegram Admin HITL",
                pipeline.approval_bot.is_configured,
                f"admin_chat={s.telegram_admin_chat_id}" if pipeline.approval_bot.is_configured else "Chưa cấu hình",
            ),
            (
                "Telegram Channel",
                pipeline.publisher.telegram.is_configured,
                s.telegram_channel_id if pipeline.publisher.telegram.is_configured else "Chưa cấu hình",
            ),
            (
                "Shopee Affiliate API",
                pipeline.scout.shopee.is_configured,
                "Đã kết nối GraphQL API" if pipeline.scout.shopee.is_configured else "Chưa có (dùng curated_deals.json)",
            ),
            (
                "AccessTrade VN API",
                pipeline.scout.accesstrade.is_configured,
                "Đã kết nối" if pipeline.scout.accesstrade.is_configured else "Chưa cấu hình",
            ),
            (
                "Threads Graph API",
                pipeline.publisher.threads.is_configured,
                f"user_id={s.threads_user_id}" if pipeline.publisher.threads.is_configured else "Chưa cấu hình",
            ),
            (
                f"Email ({s.email_provider})",
                pipeline.publisher.email.is_configured,
                s.email_from if pipeline.publisher.email.is_configured else "Chưa cấu hình",
            ),
        ]
        print("\n=== KIỂM TRA CẤU HÌNH HỆ THỐNG ===")
        for name, ok, detail in checks:
            mark = "[OK]  " if ok else "[MISS]"
            print(f" {mark} {name:<26} -> {detail}")
        return 0

    if args.command == "run-morning":
        draft = pipeline.run_morning(
            dry_run=args.dry_run,
            offline_llm=args.offline,
            send_to_admin=not args.no_telegram,
        )
        out_dir = pipeline.settings.resolve_path(pipeline.settings.output_dir) / draft.run_date
        print(f"\n✅ Đã tạo Draft #{draft.id} ({draft.run_date})")
        print(f"   • LLM Calls : light={pipeline.llm.usage_stats['light_calls']} | smart={pipeline.llm.usage_stats['smart_calls']}")
        print(f"   • Tin chọn  : {len(draft.content_pack.email_news_items)} | Deal lọc: {len(draft.content_pack.deal_spotlights)}")
        print(f"   • Subject   : {draft.content_pack.newsletter_subject}")
        print(f"   • Preview   : {out_dir}")
        if draft.card_path:
            print(f"   • Card PNG  : {Path(draft.card_path)}")
        return 0

    if args.command == "publish":
        results = pipeline.publish_draft(args.draft_id, target=args.target)
        for r in results:
            mark = "✅" if r.success else "❌"
            print(f"{mark} [{r.target}] {r.detail}")
        return 0 if all(r.success for r in results) else 1

    if args.command == "serve-bot":
        pipeline.approval_bot.serve_polling()
        return 0

    if args.command == "add-subscriber":
        pipeline.storage.add_subscriber(args.email, args.name)
        print(f"✅ Đã thêm subscriber: {args.email}")
        return 0

    if args.command == "stats":
        st = pipeline.storage.get_stats()
        print("\n=== THỐNG KÊ HỆ THỐNG ===")
        for k, v in st.items():
            print(f" - {k}: {v}")
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
