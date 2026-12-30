"""SQLite state store for news deduplication, price history, drafts, curated deals, and runtime tokens."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from niche_engine.models import ContentPack, DealItem, DraftRecord, NewsItem


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class EngineStorage:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS seen_news (
                    item_id TEXT PRIMARY KEY,
                    url TEXT NOT NULL,
                    title TEXT NOT NULL,
                    source TEXT NOT NULL,
                    first_seen_at TEXT NOT NULL,
                    published_at TEXT,
                    status TEXT NOT NULL DEFAULT 'seen'
                );

                CREATE TABLE IF NOT EXISTS price_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    product_id TEXT NOT NULL,
                    source TEXT NOT NULL,
                    sale_price INTEGER NOT NULL,
                    original_price INTEGER NOT NULL,
                    recorded_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_price_history_product
                    ON price_history(product_id, recorded_at);

                CREATE TABLE IF NOT EXISTS published_deals (
                    product_id TEXT PRIMARY KEY,
                    source TEXT NOT NULL,
                    title TEXT NOT NULL,
                    last_published_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS drafts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_date TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    content_json TEXT NOT NULL,
                    news_ids_json TEXT NOT NULL DEFAULT '[]',
                    deal_ids_json TEXT NOT NULL DEFAULT '[]',
                    admin_message_id INTEGER,
                    published_targets_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS publish_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    draft_id INTEGER NOT NULL,
                    target TEXT NOT NULL,
                    external_id TEXT NOT NULL DEFAULT '',
                    success INTEGER NOT NULL,
                    detail TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS curated_deals (
                    product_id TEXT PRIMARY KEY,
                    platform TEXT NOT NULL DEFAULT 'direct',
                    title TEXT NOT NULL,
                    sale_price INTEGER NOT NULL DEFAULT 0,
                    original_price INTEGER NOT NULL DEFAULT 0,
                    discount_pct INTEGER NOT NULL DEFAULT 0,
                    shop_name TEXT NOT NULL DEFAULT '',
                    voucher_note TEXT NOT NULL DEFAULT '',
                    affiliate_url TEXT NOT NULL,
                    active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS runtime_config (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    expires_at TEXT,
                    updated_at TEXT NOT NULL
                );
                """
            )

    # --- News deduplication ---

    def is_news_published(self, item_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT status FROM seen_news WHERE item_id = ?",
                (item_id,),
            ).fetchone()
            return bool(row and row["status"] == "published")

    def filter_unpublished_news_ids(self, item_ids: list[str]) -> set[str]:
        if not item_ids:
            return set()
        placeholders = ",".join("?" for _ in item_ids)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT item_id FROM seen_news WHERE status = 'published' AND item_id IN ({placeholders})",
                tuple(item_ids),
            ).fetchall()
        published = {str(r["item_id"]) for r in rows}
        return {iid for iid in item_ids if iid not in published}

    def record_seen_news(self, items: list[NewsItem]) -> None:
        now = utc_now_iso()
        with self._connect() as conn:
            for item in items:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO seen_news (item_id, url, title, source, first_seen_at, status)
                    VALUES (?, ?, ?, ?, ?, 'seen')
                    """,
                    (item.item_id, item.url, item.title, item.source, now),
                )

    def mark_news_published(self, item_ids: list[str]) -> None:
        now = utc_now_iso()
        with self._connect() as conn:
            for item_id in item_ids:
                conn.execute(
                    "UPDATE seen_news SET status = 'published', published_at = ? WHERE item_id = ?",
                    (now, item_id),
                )

    # --- Price history & fake-discount detection ---

    def record_deal_price(self, deal: DealItem) -> tuple[int | None, bool]:
        """Record price snapshot and return (real_discount_pct, is_fake_discount_risk)."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT sale_price FROM price_history
                WHERE product_id = ?
                ORDER BY recorded_at DESC
                LIMIT 30
                """,
                (deal.product_id,),
            ).fetchall()

            past_prices = [int(r["sale_price"]) for r in rows if int(r["sale_price"]) > 0]
            conn.execute(
                """
                INSERT INTO price_history (product_id, source, sale_price, original_price, recorded_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (deal.product_id, deal.source, deal.sale_price, deal.original_price, utc_now_iso()),
            )

        if not past_prices or deal.sale_price <= 0:
            return deal.discount_pct, False

        sorted_prices = sorted(past_prices)
        median_price = sorted_prices[len(sorted_prices) // 2]
        min_past = sorted_prices[0]

        real_discount_pct = (
            max(0, round((median_price - deal.sale_price) / median_price * 100))
            if median_price > 0
            else deal.discount_pct
        )
        is_fake_risk = bool(deal.discount_pct >= 25 and deal.sale_price > int(min_past * 1.05))
        return real_discount_pct, is_fake_risk

    def is_deal_in_cooldown(self, product_id: str, cooldown_days: int) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT last_published_at FROM published_deals WHERE product_id = ?",
                (product_id,),
            ).fetchone()
            if not row:
                return False
            last_dt = datetime.fromisoformat(row["last_published_at"])
            return datetime.now(timezone.utc) - last_dt < timedelta(days=cooldown_days)

    def mark_deals_published(self, deals: list[tuple[str, str, str]]) -> None:
        now = utc_now_iso()
        with self._connect() as conn:
            for product_id, source, title in deals:
                conn.execute(
                    """
                    INSERT INTO published_deals (product_id, source, title, last_published_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(product_id) DO UPDATE SET
                        last_published_at = excluded.last_published_at,
                        title = excluded.title
                    """,
                    (product_id, source, title, now),
                )

    # --- Drafts & Approval workflow ---

    def save_draft(
        self,
        run_date: str,
        content_pack: ContentPack,
        news_ids: list[str],
        deal_ids: list[str],
    ) -> DraftRecord:
        now = utc_now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO drafts (
                    run_date, status, content_json,
                    news_ids_json, deal_ids_json, published_targets_json,
                    created_at, updated_at
                )
                VALUES (?, 'pending', ?, ?, ?, '[]', ?, ?)
                """,
                (
                    run_date,
                    content_pack.model_dump_json(),
                    json.dumps(news_ids),
                    json.dumps(deal_ids),
                    now,
                    now,
                ),
            )
            draft_id = int(cur.lastrowid)
        return self.get_draft(draft_id)  # type: ignore[return-value]

    def get_draft(self, draft_id: int) -> DraftRecord | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM drafts WHERE id = ?", (draft_id,)).fetchone()
            if not row:
                return None
            return self._row_to_draft(row)

    def get_latest_draft(self) -> DraftRecord | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM drafts ORDER BY id DESC LIMIT 1").fetchone()
            return self._row_to_draft(row) if row else None

    def set_draft_admin_message_id(self, draft_id: int, message_id: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE drafts SET admin_message_id = ?, updated_at = ? WHERE id = ?",
                (message_id, utc_now_iso(), draft_id),
            )

    def update_draft_content(
        self,
        draft_id: int,
        content_pack: ContentPack,
    ) -> DraftRecord | None:
        draft = self.get_draft(draft_id)
        if not draft:
            return None
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE drafts
                SET content_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (content_pack.model_dump_json(), utc_now_iso(), draft_id),
            )
        return self.get_draft(draft_id)

    def update_draft_status(
        self,
        draft_id: int,
        status: str,
        add_target: str | None = None,
    ) -> DraftRecord | None:
        draft = self.get_draft(draft_id)
        if not draft:
            return None
        targets = list(draft.published_targets)
        if add_target and add_target not in targets:
            targets.append(add_target)
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE drafts
                SET status = ?, published_targets_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (status, json.dumps(targets), utc_now_iso(), draft_id),
            )
        return self.get_draft(draft_id)

    def log_publish(
        self,
        draft_id: int,
        target: str,
        success: bool,
        external_id: str = "",
        detail: str = "",
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO publish_logs (draft_id, target, external_id, success, detail, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (draft_id, target, external_id, 1 if success else 0, detail, utc_now_iso()),
            )

    # --- Multi-platform custom deals ---

    def add_curated_deal(self, deal: DealItem) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO curated_deals (
                    product_id, platform, title, sale_price, original_price,
                    discount_pct, shop_name, voucher_note, affiliate_url, active, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                ON CONFLICT(product_id) DO UPDATE SET
                    platform = excluded.platform,
                    title = excluded.title,
                    sale_price = excluded.sale_price,
                    original_price = excluded.original_price,
                    discount_pct = excluded.discount_pct,
                    shop_name = excluded.shop_name,
                    voucher_note = excluded.voucher_note,
                    affiliate_url = excluded.affiliate_url,
                    active = 1
                """,
                (
                    deal.product_id,
                    deal.source,
                    deal.title,
                    deal.sale_price,
                    deal.original_price,
                    deal.discount_pct,
                    deal.shop_name,
                    deal.voucher_note,
                    deal.affiliate_url,
                    utc_now_iso(),
                ),
            )

    def list_curated_deals(self) -> list[DealItem]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM curated_deals WHERE active = 1 ORDER BY created_at DESC"
            ).fetchall()
        return [
            DealItem(
                product_id=r["product_id"],
                source=r["platform"],
                title=r["title"],
                sale_price=int(r["sale_price"]),
                original_price=int(r["original_price"]),
                discount_pct=int(r["discount_pct"]),
                rating=4.8,
                sold_count=100,
                shop_name=r["shop_name"],
                voucher_note=r["voucher_note"],
                affiliate_url=r["affiliate_url"],
            )
            for r in rows
        ]

    def deactivate_curated_deal(self, product_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE curated_deals SET active = 0 WHERE product_id = ?",
                (product_id,),
            )
            return cur.rowcount > 0

    # --- Runtime config / auto-refreshed tokens ---

    def get_runtime_config(self, key: str) -> tuple[str, str | None] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value, expires_at FROM runtime_config WHERE key = ?",
                (key,),
            ).fetchone()
            if not row:
                return None
            return str(row["value"]), (str(row["expires_at"]) if row["expires_at"] else None)

    def set_runtime_config(self, key: str, value: str, expires_at: str | None = None) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO runtime_config (key, value, expires_at, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    expires_at = excluded.expires_at,
                    updated_at = excluded.updated_at
                """,
                (key, value, expires_at, utc_now_iso()),
            )

    def get_stats(self) -> dict[str, Any]:
        with self._connect() as conn:
            return {
                "seen_news": conn.execute("SELECT COUNT(*) FROM seen_news").fetchone()[0],
                "published_news": conn.execute(
                    "SELECT COUNT(*) FROM seen_news WHERE status = 'published'"
                ).fetchone()[0],
                "tracked_price_points": conn.execute("SELECT COUNT(*) FROM price_history").fetchone()[0],
                "published_deals": conn.execute("SELECT COUNT(*) FROM published_deals").fetchone()[0],
                "curated_deals_active": conn.execute(
                    "SELECT COUNT(*) FROM curated_deals WHERE active = 1"
                ).fetchone()[0],
                "drafts_total": conn.execute("SELECT COUNT(*) FROM drafts").fetchone()[0],
                "drafts_pending": conn.execute(
                    "SELECT COUNT(*) FROM drafts WHERE status = 'pending'"
                ).fetchone()[0],
                "publish_success": conn.execute(
                    "SELECT COUNT(*) FROM publish_logs WHERE success = 1"
                ).fetchone()[0],
            }

    @staticmethod
    def _row_to_draft(row: sqlite3.Row) -> DraftRecord:
        return DraftRecord(
            id=int(row["id"]),
            run_date=str(row["run_date"]),
            status=str(row["status"]),  # type: ignore[arg-type]
            content_pack=ContentPack.model_validate_json(row["content_json"]),
            news_ids=json.loads(row["news_ids_json"] or "[]"),
            deal_ids=json.loads(row["deal_ids_json"] or "[]"),
            admin_message_id=row["admin_message_id"],
            published_targets=json.loads(row["published_targets_json"] or "[]"),
            created_at=str(row["created_at"]),
        )
