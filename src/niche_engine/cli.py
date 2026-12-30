"""CLI entrypoint for Threads-only youth content & multi-platform affiliate engine."""

from __future__ import annotations

import argparse
import logging
import sys

from niche_engine.pipeline import ThreadsPipeline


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
        description="Multi-Agent Threads Youth Content & Affiliate Engine (Gemini 4 Helium + Supabase)",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Bật log chi tiết")
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run-post", help="Chạy Agent 1 (Scout) + Agent 2 (Editor) tạo bài Threads")
    p_run.add_argument("--topic", default=None, help="Chọn chủ đề (gioi-tre, doi-song, cong-so, du-lich, giai-tri, cong-nghe)")
    p_run.add_argument("--dry-run", action="store_true", help="Chỉ xuất file preview local, không gửi Telegram")
    p_run.add_argument("--offline", action="store_true", help="Không gọi Gemini API, dùng mẫu offline để test")
    p_run.add_argument("--no-telegram", action="store_true", help="Không đẩy bản nháp về Telegram Admin")

    p_pub = sub.add_parser("publish", help="Xuất bản một Draft đã tạo lên Threads")
    p_pub.add_argument("draft_id", type=int, help="ID của draft trong DB")
    p_pub.add_argument(
        "--target",
        choices=["threads", "threads_clean"],
        default="threads",
        help="threads (bài chính + reply link) hoặc threads_clean (chỉ bài sạch 0 link)",
    )

    p_ref = sub.add_parser("refresh-threads-token", help="Tự động gia hạn Threads Access Token 60 ngày và lưu DB")
    p_ref.add_argument("--no-telegram", action="store_true", help="Không gửi thông báo kết quả về Telegram")

    sub.add_parser("serve-bot", help="Chạy Telegram Bot polling cục bộ (dự phòng khi không dùng Webhook Cloud)")
    sub.add_parser("stats", help="Xem thống kê bài viết, deal & lịch sử đăng")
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

    pipeline = ThreadsPipeline()

    if args.command == "check-config":
        s = pipeline.settings
        checks = [
            ("Niche Config", True, f"{pipeline.niche.brand.name} ({len(pipeline.niche.news.rss_feeds)} nguồn đa chủ đề)"),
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
                "Telegram Control Bot",
                pipeline.approval_bot.is_configured,
                f"admin_chat={s.telegram_admin_chat_id}" if pipeline.approval_bot.is_configured else "Chưa cấu hình",
            ),
            (
                "Threads Graph API",
                pipeline.publisher.threads.is_configured,
                f"user_id={s.threads_user_id} ({pipeline.niche.brand.threads_handle})"
                if pipeline.publisher.threads.is_configured
                else "Chưa cấu hình",
            ),
            (
                "AccessTrade VN API",
                pipeline.scout.accesstrade.is_configured,
                "Đã kết nối" if pipeline.scout.accesstrade.is_configured else "Chưa cấu hình",
            ),
            (
                "Shopee Affiliate API",
                pipeline.scout.shopee.is_configured,
                "Đã kết nối GraphQL API" if pipeline.scout.shopee.is_configured else "Chưa có (dùng kho deal đa nền tảng)",
            ),
        ]
        print("\n=== KIỂM TRA CẤU HÌNH HỆ THỐNG ===")
        for name, ok, detail in checks:
            mark = "[OK]  " if ok else "[MISS]"
            print(f" {mark} {name:<26} -> {detail}")
        return 0

    if args.command == "run-post":
        draft = pipeline.run_post(
            dry_run=args.dry_run,
            offline_llm=args.offline,
            send_to_admin=not args.no_telegram,
            topic=args.topic,
        )
        out_dir = pipeline.settings.resolve_path(pipeline.settings.output_dir) / draft.run_date
        print(f"\nĐã tạo Draft #{draft.id} ({draft.content_pack.topic_tag} | {draft.run_date})")
        print(f"  - LLM Calls : light={pipeline.llm.usage_stats['light_calls']} | smart={pipeline.llm.usage_stats['smart_calls']}")
        print(f"  - Chủ đề    : {draft.content_pack.topic_tag} | {draft.content_pack.post_title}")
        print(f"  - Deal chọn : {len(draft.content_pack.deal_spotlights)}")
        print(f"  - Preview   : {out_dir}")
        return 0

    if args.command == "publish":
        results = pipeline.publish_draft(args.draft_id, target=args.target)
        for r in results:
            mark = "[OK]" if r.success else "[FAIL]"
            print(f"{mark} [{r.target}] {r.detail}")
        return 0 if all(r.success for r in results) else 1

    if args.command == "refresh-threads-token":
        result = pipeline.refresh_threads_token(notify_telegram=not args.no_telegram)
        if result.get("refreshed"):
            print(f"[OK] Đã gia hạn Threads Access Token -> hạn mới: {result['expires_at']}")
            return 0
        print(f"[WARN] Chưa gia hạn được Threads Token: {result.get('error')}")
        return 1

    if args.command == "serve-bot":
        pipeline.approval_bot.serve_polling()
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
