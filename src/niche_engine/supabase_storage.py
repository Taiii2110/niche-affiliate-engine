"""Supabase (PostgREST HTTPS) shared cloud storage with persistent HTTP pooling & batch queries."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from niche_engine.models import ContentPack, DealItem, DraftRecord, NewsItem
from niche_engine.storage import utc_now_iso


class SupabaseStorage:
    """Drop-in cloud database backend using Supabase PostgREST with connection reuse."""

    def __init__(
        self,
        supabase_url: str,
        service_role_key: str,
        timeout: float = 20.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.base_url = supabase_url.strip().rstrip("/") + "/rest/v1"
        self.api_key = service_role_key.strip()
        self.timeout = timeout
        self._owns_client = client is None
        self._http = client or httpx.Client(timeout=self.timeout)

    def close(self) -> None:
        if self._owns_client:
            self._http.close()

    def _headers(self, prefer: str | None = None) -> dict[str, str]:
        headers = {
            "apikey": self.api_key,
            "Content-Type": "application/json",
        }
        # Modern sb_secret_* keys authenticate via `apikey` only; legacy JWT keys also use Bearer.
        if not self.api_key.startswith("sb_"):
            headers["Authorization"] = f"Bearer {self.api_key}"
        if prefer:
            headers["Prefer"] = prefer
        return headers

    def _request(
        self,
        method: str,
        table: str,
        *,
        params: dict[str, str] | None = None,
        json_body: Any = None,
        prefer: str | None = None,
    ) -> httpx.Response:
        resp = self._http.request(
            method,
            f"{self.base_url}/{table}",
            params=params,
            json=json_body,
            headers=self._headers(prefer),
        )
        resp.raise_for_status()
        return resp

    def _count(self, table: str, filters: dict[str, str] | None = None) -> int:
        params = {"select": "*", **(filters or {})}
        resp = self._request("HEAD", table, params=params, prefer="count=exact")
        content_range = resp.headers.get("content-range") or ""
        if "/" in content_range:
            total = content_range.split("/")[-1]
            if total.isdigit():
                return int(total)
        return 0

    # --- News deduplication ---

    def is_news_published(self, item_id: str) -> bool:
        resp = self._request(
            "GET",
            "seen_news",
            params={"select": "status", "item_id": f"eq.{item_id}", "limit": "1"},
        )
        rows = resp.json() or []
        return bool(rows and rows[0].get("status") == "published")

    def filter_unpublished_news_ids(self, item_ids: list[str]) -> set[str]:
        """Check dozens of news IDs in ONE PostgREST query instead of N separate HTTP calls."""
        if not item_ids:
            return set()
        unique_ids = list(dict.fromkeys(item_ids))
        in_list = ",".join(unique_ids)
        resp = self._request(
            "GET",
            "seen_news",
            params={
                "select": "item_id",
                "status": "eq.published",
                "item_id": f"in.({in_list})",
            },
        )
        published = {str(r["item_id"]) for r in (resp.json() or [])}
        return {iid for iid in unique_ids if iid not in published}

    def record_seen_news(self, items: list[NewsItem]) -> None:
        if not items:
            return
        now = utc_now_iso()
        payload = [
            {
                "item_id": it.item_id,
                "url": it.url,
                "title": it.title,
                "source": it.source,
                "first_seen_at": now,
                "status": "seen",
            }
            for it in items
        ]
        self._request(
            "POST",
            "seen_news",
            params={"on_conflict": "item_id"},
            json_body=payload,
            prefer="resolution=ignore-duplicates,return=minimal",
        )

    def mark_news_published(self, item_ids: list[str]) -> None:
        if not item_ids:
            return
        in_list = ",".join(dict.fromkeys(item_ids))
        self._request(
            "PATCH",
            "seen_news",
            params={"item_id": f"in.({in_list})"},
            json_body={"status": "published", "published_at": utc_now_iso()},
            prefer="return=minimal",
        )

    # --- Price history & fake-discount detection ---

    def record_deal_price(self, deal: DealItem) -> tuple[int | None, bool]:
        resp = self._request(
            "GET",
            "price_history",
            params={
                "select": "sale_price",
                "product_id": f"eq.{deal.product_id}",
                "order": "recorded_at.desc",
                "limit": "30",
            },
        )
        rows = resp.json() or []
        past_prices = [int(r["sale_price"]) for r in rows if int(r.get("sale_price") or 0) > 0]

        self._request(
            "POST",
            "price_history",
            json_body={
                "product_id": deal.product_id,
                "source": deal.source,
                "sale_price": deal.sale_price,
                "original_price": deal.original_price,
                "recorded_at": utc_now_iso(),
            },
            prefer="return=minimal",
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
        resp = self._request(
            "GET",
            "published_deals",
            params={"select": "last_published_at", "product_id": f"eq.{product_id}", "limit": "1"},
        )
        rows = resp.json() or []
        if not rows:
            return False
        raw_ts = str(rows[0]["last_published_at"]).replace("Z", "+00:00")
        last_dt = datetime.fromisoformat(raw_ts)
        if last_dt.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) - last_dt < timedelta(days=cooldown_days)

    def mark_deals_published(self, deals: list[tuple[str, str, str]]) -> None:
        if not deals:
            return
        now = utc_now_iso()
        payload = [
            {
                "product_id": product_id,
                "source": source,
                "title": title,
                "last_published_at": now,
            }
            for product_id, source, title in deals
        ]
        self._request(
            "POST",
            "published_deals",
            params={"on_conflict": "product_id"},
            json_body=payload,
            prefer="resolution=merge-duplicates,return=minimal",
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
        resp = self._request(
            "POST",
            "drafts",
            json_body={
                "run_date": run_date,
                "status": "pending",
                "content_json": content_pack.model_dump(mode="json"),
                "news_ids_json": news_ids,
                "deal_ids_json": deal_ids,
                "published_targets_json": [],
                "created_at": now,
                "updated_at": now,
            },
            prefer="return=representation",
        )
        rows = resp.json()
        return self._row_to_draft(rows[0])

    def get_draft(self, draft_id: int) -> DraftRecord | None:
        resp = self._request(
            "GET",
            "drafts",
            params={"select": "*", "id": f"eq.{draft_id}", "limit": "1"},
        )
        rows = resp.json() or []
        return self._row_to_draft(rows[0]) if rows else None

    def get_latest_draft(self) -> DraftRecord | None:
        resp = self._request(
            "GET",
            "drafts",
            params={"select": "*", "order": "id.desc", "limit": "1"},
        )
        rows = resp.json() or []
        return self._row_to_draft(rows[0]) if rows else None

    def set_draft_admin_message_id(self, draft_id: int, message_id: int) -> None:
        self._request(
            "PATCH",
            "drafts",
            params={"id": f"eq.{draft_id}"},
            json_body={"admin_message_id": message_id, "updated_at": utc_now_iso()},
            prefer="return=minimal",
        )

    def update_draft_content(
        self,
        draft_id: int,
        content_pack: ContentPack,
    ) -> DraftRecord | None:
        resp = self._request(
            "PATCH",
            "drafts",
            params={"id": f"eq.{draft_id}"},
            json_body={
                "content_json": content_pack.model_dump(mode="json"),
                "updated_at": utc_now_iso(),
            },
            prefer="return=representation",
        )
        rows = resp.json() or []
        return self._row_to_draft(rows[0]) if rows else None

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
        resp = self._request(
            "PATCH",
            "drafts",
            params={"id": f"eq.{draft_id}"},
            json_body={
                "status": status,
                "published_targets_json": targets,
                "updated_at": utc_now_iso(),
            },
            prefer="return=representation",
        )
        rows = resp.json() or []
        return self._row_to_draft(rows[0]) if rows else None

    def log_publish(
        self,
        draft_id: int,
        target: str,
        success: bool,
        external_id: str = "",
        detail: str = "",
    ) -> None:
        self._request(
            "POST",
            "publish_logs",
            json_body={
                "draft_id": draft_id,
                "target": target,
                "external_id": external_id,
                "success": success,
                "detail": detail,
                "created_at": utc_now_iso(),
            },
            prefer="return=minimal",
        )

    # --- Multi-platform custom deals ---

    def add_curated_deal(self, deal: DealItem) -> None:
        self._request(
            "POST",
            "curated_deals",
            params={"on_conflict": "product_id"},
            json_body={
                "product_id": deal.product_id,
                "platform": deal.source,
                "title": deal.title,
                "sale_price": deal.sale_price,
                "original_price": deal.original_price,
                "discount_pct": deal.discount_pct,
                "shop_name": deal.shop_name,
                "voucher_note": deal.voucher_note,
                "affiliate_url": deal.affiliate_url,
                "active": True,
                "created_at": utc_now_iso(),
            },
            prefer="resolution=merge-duplicates,return=minimal",
        )

    def list_curated_deals(self) -> list[DealItem]:
        resp = self._request(
            "GET",
            "curated_deals",
            params={"select": "*", "active": "eq.true", "order": "created_at.desc"},
        )
        return [
            DealItem(
                product_id=str(r["product_id"]),
                source=str(r.get("platform") or "curated_direct"),
                title=str(r["title"]),
                sale_price=int(r.get("sale_price") or 0),
                original_price=int(r.get("original_price") or 0),
                discount_pct=int(r.get("discount_pct") or 0),
                rating=4.8,
                sold_count=100,
                shop_name=str(r.get("shop_name") or ""),
                voucher_note=str(r.get("voucher_note") or ""),
                affiliate_url=str(r["affiliate_url"]),
            )
            for r in (resp.json() or [])
        ]

    def deactivate_curated_deal(self, product_id: str) -> bool:
        resp = self._request(
            "PATCH",
            "curated_deals",
            params={"product_id": f"eq.{product_id}"},
            json_body={"active": False},
            prefer="return=representation",
        )
        return bool(resp.json())

    # --- Runtime config / auto-refreshed tokens ---

    def get_runtime_config(self, key: str) -> tuple[str, str | None] | None:
        resp = self._request(
            "GET",
            "runtime_config",
            params={"select": "value,expires_at", "key": f"eq.{key}", "limit": "1"},
        )
        rows = resp.json() or []
        if not rows:
            return None
        return str(rows[0]["value"]), (str(rows[0]["expires_at"]) if rows[0].get("expires_at") else None)

    def set_runtime_config(self, key: str, value: str, expires_at: str | None = None) -> None:
        self._request(
            "POST",
            "runtime_config",
            params={"on_conflict": "key"},
            json_body={
                "key": key,
                "value": value,
                "expires_at": expires_at,
                "updated_at": utc_now_iso(),
            },
            prefer="resolution=merge-duplicates,return=minimal",
        )

    def get_stats(self) -> dict[str, Any]:
        return {
            "seen_news": self._count("seen_news"),
            "published_news": self._count("seen_news", {"status": "eq.published"}),
            "tracked_price_points": self._count("price_history"),
            "published_deals": self._count("published_deals"),
            "curated_deals_active": self._count("curated_deals", {"active": "eq.true"}),
            "drafts_total": self._count("drafts"),
            "drafts_pending": self._count("drafts", {"status": "eq.pending"}),
            "publish_success": self._count("publish_logs", {"success": "eq.true"}),
        }

    @staticmethod
    def _row_to_draft(row: dict[str, Any]) -> DraftRecord:
        content_raw = row["content_json"]
        content_pack = (
            ContentPack.model_validate_json(content_raw)
            if isinstance(content_raw, str)
            else ContentPack.model_validate(content_raw)
        )
        news_ids = row.get("news_ids_json") or []
        deal_ids = row.get("deal_ids_json") or []
        pub_targets = row.get("published_targets_json") or []
        return DraftRecord(
            id=int(row["id"]),
            run_date=str(row["run_date"]),
            status=str(row["status"]),  # type: ignore[arg-type]
            content_pack=content_pack,
            news_ids=json.loads(news_ids) if isinstance(news_ids, str) else list(news_ids),
            deal_ids=json.loads(deal_ids) if isinstance(deal_ids, str) else list(deal_ids),
            admin_message_id=row.get("admin_message_id"),
            published_targets=(
                json.loads(pub_targets) if isinstance(pub_targets, str) else list(pub_targets)
            ),
            created_at=str(row.get("created_at") or ""),
        )
