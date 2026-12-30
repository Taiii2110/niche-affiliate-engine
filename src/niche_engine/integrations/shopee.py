"""Official Shopee Affiliate Open API (GraphQL) client for Vietnam."""

from __future__ import annotations

import hashlib
import json
import logging
import time

import httpx

from niche_engine.models import DealItem

logger = logging.getLogger(__name__)

SHOPEE_GRAPHQL_URL = "https://open-api.affiliate.shopee.vn/graphql"

PRODUCT_OFFER_QUERY = """
query ProductOffer($keyword: String, $sortType: Int, $limit: Int, $page: Int) {
  productOfferV2(keyword: $keyword, sortType: $sortType, limit: $limit, page: $page) {
    nodes {
      itemId
      productName
      commissionRate
      priceMin
      priceMax
      priceDiscountRate
      ratingStar
      sales
      shopName
      shopType
      offerLink
      imageUrl
    }
  }
}
"""

SHORT_LINK_MUTATION = """
mutation ShortLink($originUrl: String!, $subIds: [String!]) {
  generateShortLink(input: {originUrl: $originUrl, subIds: $subIds}) {
    shortLink
  }
}
"""


class ShopeeAffiliateClient:
    """Authenticates with SHA256 signature per Shopee Affiliate Open API spec."""

    def __init__(
        self,
        app_id: str,
        secret: str,
        endpoint: str = SHOPEE_GRAPHQL_URL,
        timeout: float = 20.0,
    ) -> None:
        self.app_id = app_id.strip()
        self.secret = secret.strip()
        self.endpoint = endpoint
        self.timeout = timeout

    @property
    def is_configured(self) -> bool:
        return bool(self.app_id and self.secret)

    def build_auth_header(self, payload: str, timestamp: int | None = None) -> str:
        ts = timestamp if timestamp is not None else int(time.time())
        raw = f"{self.app_id}{ts}{payload}{self.secret}"
        signature = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        return f"SHA256 Credential={self.app_id}, Timestamp={ts}, Signature={signature}"

    def _post_graphql(
        self,
        query: str,
        variables: dict,
        client: httpx.Client | None = None,
    ) -> dict:
        payload = json.dumps({"query": query, "variables": variables}, separators=(",", ":"))
        headers = {
            "Content-Type": "application/json",
            "Authorization": self.build_auth_header(payload),
        }
        own_client = client is None
        http = client or httpx.Client(timeout=self.timeout)
        try:
            resp = http.post(self.endpoint, content=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json()
            if data.get("errors"):
                raise RuntimeError(f"Shopee GraphQL errors: {data['errors']}")
            return data.get("data") or {}
        finally:
            if own_client:
                http.close()

    def search_hot_deals(
        self,
        keywords: list[str],
        *,
        limit_per_keyword: int = 5,
        sort_type: int = 2,
        client: httpx.Client | None = None,
    ) -> list[DealItem]:
        """Fetch hot product offers (sort_type=2: highest commission, 5: top sales)."""
        if not self.is_configured:
            return []

        deals: list[DealItem] = []
        seen_ids: set[str] = set()

        for kw in keywords:
            try:
                data = self._post_graphql(
                    PRODUCT_OFFER_QUERY,
                    {
                        "keyword": kw,
                        "sortType": sort_type,
                        "limit": limit_per_keyword,
                        "page": 1,
                    },
                    client=client,
                )
            except Exception as exc:
                logger.warning("Shopee search failed for '%s': %s", kw, exc)
                continue

            nodes = ((data.get("productOfferV2") or {}).get("nodes")) or []
            for node in nodes:
                item_id = str(node.get("itemId") or "").strip()
                offer_link = (node.get("offerLink") or "").strip()
                if not item_id or not offer_link or item_id in seen_ids:
                    continue
                seen_ids.add(item_id)

                sale_price = _to_int(node.get("priceMin"))
                discount_pct = _to_int(node.get("priceDiscountRate"))
                original_price = _to_int(node.get("priceMax"))
                if original_price <= sale_price and 0 < discount_pct < 95 and sale_price > 0:
                    original_price = int(round(sale_price / (1 - discount_pct / 100.0)))

                comm_raw = _to_float(node.get("commissionRate"))
                commission_pct = round(comm_raw * 100, 2) if 0 < comm_raw < 1 else round(comm_raw, 2)
                shop_types = node.get("shopType") or []
                is_mall = 1 in shop_types if isinstance(shop_types, list) else False

                deals.append(
                    DealItem(
                        product_id=f"shopee:{item_id}",
                        source="shopee_api",
                        title=(node.get("productName") or "").strip(),
                        category=kw,
                        original_price=original_price,
                        sale_price=sale_price,
                        discount_pct=discount_pct,
                        commission_pct=commission_pct,
                        rating=_to_float(node.get("ratingStar")),
                        sold_count=_to_int(node.get("sales")),
                        shop_name=(node.get("shopName") or "").strip(),
                        is_mall=is_mall,
                        affiliate_url=offer_link,
                        image_url=(node.get("imageUrl") or "").strip(),
                    )
                )

        return deals

    def generate_short_link(
        self,
        origin_url: str,
        sub_ids: list[str] | None = None,
        client: httpx.Client | None = None,
    ) -> str:
        data = self._post_graphql(
            SHORT_LINK_MUTATION,
            {"originUrl": origin_url, "subIds": sub_ids or ["morning_brief"]},
            client=client,
        )
        return ((data.get("generateShortLink") or {}).get("shortLink")) or origin_url


def _to_int(value: object) -> int:
    try:
        return int(round(float(value or 0)))
    except (TypeError, ValueError):
        return 0


def _to_float(value: object) -> float:
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0
