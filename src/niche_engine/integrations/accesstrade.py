"""AccessTrade Vietnam Affiliate API client (offers & tracked deeplinks)."""

from __future__ import annotations

import logging
import re
import time

import httpx

from niche_engine.models import DealItem

logger = logging.getLogger(__name__)
PCT_RE = re.compile(r"(\d{1,2})\s*%")

ACCESSTRADE_OFFERS_URL = "https://api.accesstrade.vn/v1/offers_informations"
ACCESSTRADE_DATAFEEDS_URL = "https://api.accesstrade.vn/v1/datafeeds"
ACCESSTRADE_DEEPLINK_URL = "https://api.accesstrade.vn/v1/product_link/create"


class AccessTradeClient:
    def __init__(
        self,
        api_token: str,
        utm_source: str = "niche_morning_brief",
        timeout: float = 20.0,
    ) -> None:
        self.api_token = api_token.strip()
        self.utm_source = utm_source
        self.timeout = timeout

    @property
    def is_configured(self) -> bool:
        return bool(self.api_token)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Token {self.api_token}",
            "Content-Type": "application/json",
        }

    def fetch_datafeed_products(
        self,
        *,
        domains: list[str],
        categories: list[str],
        keywords: list[str] | None = None,
        limit: int = 50,
        client: httpx.Client | None = None,
    ) -> list[DealItem]:
        """Fetch real discounted product listings with tracked deep-links from AccessTrade Datafeeds."""
        if not self.is_configured:
            return []

        kw_lower = [k.lower() for k in (keywords or [])]
        deals: list[DealItem] = []
        seen_ids: set[str] = set()

        own_client = client is None
        http = client or httpx.Client(timeout=self.timeout)
        try:
            first_call = True
            for domain in domains:
                for cate in categories:
                    if not first_call:
                        time.sleep(1.1)
                    first_call = False
                    try:
                        resp = http.get(
                            ACCESSTRADE_DATAFEEDS_URL,
                            params={
                                "domain": domain,
                                "cate": cate,
                                "status_discount": 1,
                                "limit": limit,
                            },
                            headers=self._headers(),
                        )
                        resp.raise_for_status()
                        items = resp.json().get("data") or []
                    except Exception as exc:
                        logger.warning(
                            "AccessTrade datafeeds failed (%s/%s): %s", domain, cate, exc
                        )
                        continue

                    for item in items:
                        name = (item.get("name") or "").strip()
                        aff_link = (item.get("aff_link") or "").strip()
                        origin_url = (item.get("url") or "").strip()
                        if not name or not aff_link:
                            continue

                        if kw_lower and not any(k in name.lower() for k in kw_lower):
                            continue

                        orig_price = int(round(float(item.get("price") or 0)))
                        sale_price = int(round(float(item.get("discount") or 0)))
                        if sale_price <= 0 or (orig_price > 0 and sale_price > orig_price):
                            continue

                        rate_raw = float(item.get("discount_rate") or 0)
                        if 0 < rate_raw <= 1.0:
                            discount_pct = int(round(rate_raw * 100))
                        elif orig_price > sale_price > 0:
                            discount_pct = int(round((orig_price - sale_price) / orig_price * 100))
                        else:
                            discount_pct = int(round(rate_raw))

                        pid = str(item.get("product_id") or item.get("sku") or name[:28])
                        full_id = f"at_df:{domain}:{pid}"
                        if full_id in seen_ids:
                            continue
                        seen_ids.add(full_id)

                        deals.append(
                            DealItem(
                                product_id=full_id,
                                source="accesstrade_datafeed",
                                title=name,
                                category=cate,
                                original_price=orig_price,
                                sale_price=sale_price,
                                discount_pct=discount_pct,
                                rating=4.8,
                                sold_count=100,
                                shop_name=(item.get("shop_name") or domain).strip(),
                                is_mall=domain in ("tiki.vn", "fptshop.com.vn"),
                                affiliate_url=aff_link,
                                image_url=(item.get("image") or "").strip(),
                                voucher_note=(item.get("promotion") or "").strip(),
                                highlights=[f"Sản phẩm chính hãng trên {domain} giảm {discount_pct}%"],
                            )
                        )
        finally:
            if own_client:
                http.close()

        return deals

    def fetch_hot_offers(
        self,
        keywords: list[str] | None = None,
        *,
        limit: int = 50,
        client: httpx.Client | None = None,
    ) -> list[DealItem]:
        if not self.is_configured:
            return []

        own_client = client is None
        http = client or httpx.Client(timeout=self.timeout)
        try:
            resp = http.get(
                ACCESSTRADE_OFFERS_URL,
                params={"status": 1, "limit": limit},
                headers=self._headers(),
            )
            resp.raise_for_status()
            payload = resp.json()
        except Exception as exc:
            logger.warning("AccessTrade offers fetch failed: %s", exc)
            return []
        finally:
            if own_client:
                http.close()

        kw_lower = [k.lower() for k in (keywords or [])]
        deals: list[DealItem] = []

        for item in payload.get("data") or []:
            title = (item.get("name") or item.get("content") or "").strip()
            content = (item.get("content") or "").strip()
            aff_link = (item.get("aff_link") or item.get("link") or "").strip()
            if not title or not aff_link:
                continue

            categories_raw = item.get("categories") or []
            cat_text = " ".join(
                str(c.get("category_name") or c.get("category_name_show") or "")
                for c in categories_raw
                if isinstance(c, dict)
            )
            searchable = f"{title} {content} {cat_text}".lower()
            if kw_lower and not any(k in searchable for k in kw_lower):
                continue

            coupons = item.get("coupons") or []
            voucher_note = ""
            if coupons and isinstance(coupons, list):
                first = coupons[0]
                code = first.get("coupon_code") or ""
                desc = first.get("coupon_desc") or ""
                voucher_note = f"Mã {code}: {desc}".strip(": ")

            offer_id = str(item.get("id") or title[:24])
            raw_pct = item.get("discount_percentage")
            if raw_pct is not None:
                discount_pct = int(raw_pct)
            else:
                m = PCT_RE.search(f"{title} {content}")
                discount_pct = int(m.group(1)) if m else 15

            deals.append(
                DealItem(
                    product_id=f"at:{offer_id}",
                    source="accesstrade_api",
                    title=title,
                    category=(item.get("merchant") or "AccessTrade").strip(),
                    original_price=0,
                    sale_price=0,
                    discount_pct=discount_pct,
                    rating=4.8,
                    sold_count=100,
                    shop_name=(item.get("merchant") or "").strip(),
                    is_mall=True,
                    affiliate_url=aff_link,
                    image_url=(item.get("image") or "").strip(),
                    voucher_note=voucher_note,
                )
            )

        return deals

    def create_deeplink(
        self,
        campaign_id: str,
        product_url: str,
        client: httpx.Client | None = None,
    ) -> str:
        if not self.is_configured:
            return product_url
        own_client = client is None
        http = client or httpx.Client(timeout=self.timeout)
        try:
            resp = http.post(
                ACCESSTRADE_DEEPLINK_URL,
                headers=self._headers(),
                json={
                    "campaign_id": campaign_id,
                    "urls": [product_url],
                    "utm_source": self.utm_source,
                },
            )
            resp.raise_for_status()
            data = resp.json().get("data") or {}
            success_links = data.get("success_link") or []
            if success_links:
                return success_links[0].get("short_link") or success_links[0].get("aff_link") or product_url
            return product_url
        except Exception as exc:
            logger.warning("AccessTrade deeplink creation failed: %s", exc)
            return product_url
        finally:
            if own_client:
                http.close()
