"""Inspects any affiliate URL to auto-extract product title, price, discount, and honest note."""

from __future__ import annotations

import html
import json
import logging
import re
from urllib.parse import unquote, urlparse

import httpx
from pydantic import BaseModel

from niche_engine.agents.editor import strip_emojis
from niche_engine.llm import GeminiRouter
from niche_engine.models import DealItem, detect_affiliate_platform, make_item_id

logger = logging.getLogger(__name__)

SCRIPT_STYLE_RE = re.compile(r"<(script|style|noscript)[^>]*>.*?</\1>", re.I | re.S)
TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")
JSONLD_RE = re.compile(
    r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.I | re.S,
)
TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
META_RE = re.compile(r"<meta\s+([^>]+)>", re.I)
ATTR_RE = re.compile(r'([a-zA-Z0-9_:-]+)\s*=\s*["\']([^"\']*)["\']')
VND_PRICE_RE = re.compile(r"(\d{1,3}(?:[.,]\d{3})+)\s*(?:đ|₫|vnđ|vnd)", re.I)


class ExtractedDealFields(BaseModel):
    title: str
    sale_price: int = 0
    original_price: int = 0
    discount_pct: int = 0
    shop_name: str = ""
    voucher_note: str = ""


def _parse_meta_tags(raw_html: str) -> dict[str, str]:
    meta: dict[str, str] = {}
    for match in META_RE.finditer(raw_html[:50000]):
        attrs = {k.lower(): html.unescape(v).strip() for k, v in ATTR_RE.findall(match.group(1))}
        key = (attrs.get("property") or attrs.get("name") or "").lower()
        val = attrs.get("content") or ""
        if key and val and key not in meta:
            meta[key] = val
    return meta


def _parse_jsonld_product(raw_html: str) -> dict[str, object]:
    """Extract Product name, price, currency, description from schema.org JSON-LD."""
    info: dict[str, object] = {}
    for m in JSONLD_RE.finditer(raw_html):
        try:
            data = json.loads(m.group(1).strip())
        except Exception:
            continue
        nodes = data if isinstance(data, list) else [data]
        expanded: list[dict] = []
        for n in nodes:
            if isinstance(n, dict):
                if isinstance(n.get("@graph"), list):
                    expanded.extend([g for g in n["@graph"] if isinstance(g, dict)])
                else:
                    expanded.append(n)
        for node in expanded:
            ntype = str(node.get("@type") or "").lower()
            if "product" not in ntype:
                continue
            if node.get("name") and not info.get("name"):
                info["name"] = str(node["name"]).strip()
            if node.get("description") and not info.get("description"):
                info["description"] = str(node["description"]).strip()[:300]
            brand = node.get("brand")
            if isinstance(brand, dict) and brand.get("name"):
                info["brand"] = str(brand["name"]).strip()
            elif isinstance(brand, str) and brand.strip():
                info["brand"] = brand.strip()
            offers = node.get("offers")
            offer = offers[0] if isinstance(offers, list) and offers else offers
            if isinstance(offer, dict):
                for pk in ("price", "lowPrice"):
                    val = offer.get(pk)
                    if val is not None:
                        digits = re.sub(r"[^\d]", "", str(val).split(".")[0])
                        if digits.isdigit() and int(digits) > 0:
                            info["sale_price"] = int(digits)
                            break
                high_val = offer.get("highPrice")
                if high_val is not None:
                    digits = re.sub(r"[^\d]", "", str(high_val).split(".")[0])
                    if digits.isdigit() and int(digits) > 0:
                        info["original_price"] = int(digits)
    return info


def _slug_hint_from_url(url: str) -> str:
    path = unquote(urlparse(url).path or "").strip("/")
    if not path:
        return ""
    seg = path.split("/")[-1]
    seg = re.sub(r"\.html?$", "", seg, flags=re.I)
    seg = re.sub(r"-p\d+$", "", seg)
    seg = re.sub(r"-i\.\d+\.\d+$", "", seg)
    if re.fullmatch(r"[\d/]+", seg) or len(seg) < 5:
        return ""
    return seg.replace("-", " ").replace("_", " ").strip()


def _parse_vnd_int(text: str) -> int:
    digits = re.sub(r"[^\d]", "", text)
    return int(digits) if digits.isdigit() else 0


def inspect_affiliate_link(
    affiliate_url: str,
    llm: GeminiRouter | None = None,
    *,
    timeout: float = 15.0,
    client: httpx.Client | None = None,
) -> tuple[DealItem, bool]:
    """Fetch destination page metadata and extract DealItem (returns (deal, metadata_found))."""
    url = affiliate_url.strip()
    source_code, platform_name = detect_affiliate_platform(url)

    final_url = url
    raw_html = ""
    http_status = 0

    own_client = client is None
    http = client or httpx.Client(timeout=timeout, follow_redirects=True)
    try:
        resp = http.get(
            url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                ),
                "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8",
            },
        )
        http_status = resp.status_code
        final_url = str(resp.url)
        if resp.status_code < 400:
            raw_html = resp.text[:250_000]
    except Exception as exc:
        logger.warning("Could not fetch affiliate URL %s: %s", url, exc)
    finally:
        if own_client:
            http.close()

    # Refine platform name using final resolved host if original was a shortener (shorten.asia / isclix)
    if source_code in ("curated_accesstrade", "curated_direct"):
        dest_code, dest_name = detect_affiliate_platform(final_url)
        if dest_name and dest_name != "Web":
            platform_name = f"{dest_name} (AccessTrade)" if source_code == "curated_accesstrade" else dest_name

    meta = _parse_meta_tags(raw_html) if raw_html else {}
    jsonld = _parse_jsonld_product(raw_html) if raw_html else {}

    title_match = TITLE_RE.search(raw_html[:30000]) if raw_html else None
    page_title = html.unescape(WS_RE.sub(" ", title_match.group(1))).strip() if title_match else ""
    og_title = meta.get("og:title") or meta.get("twitter:title") or ""
    og_desc = meta.get("og:description") or meta.get("description") or meta.get("twitter:description") or ""
    slug_hint = _slug_hint_from_url(final_url)

    # Clean visible text excerpt for price & promo signals
    body_text = ""
    if raw_html:
        stripped = SCRIPT_STYLE_RE.sub(" ", raw_html)
        stripped = TAG_RE.sub(" ", stripped)
        body_text = WS_RE.sub(" ", html.unescape(stripped)).strip()[:2400]

    # Heuristic baseline extraction
    raw_title = str(jsonld.get("name") or og_title or page_title or slug_hint or "").strip()
    # Filter out generic login/bot-wall titles (e.g. "Shopee Việt Nam | Mua và Bán...")
    generic_titles = ("shopee việt nam", "tiktok", "log in", "đăng nhập", "access denied", "just a moment", "404")
    if any(g in raw_title.lower() for g in generic_titles) and len(raw_title) < 60:
        raw_title = slug_hint or ""

    sale_price = int(jsonld.get("sale_price") or 0)
    original_price = int(jsonld.get("original_price") or 0)
    if sale_price == 0:
        meta_price = meta.get("product:price:amount") or meta.get("og:price:amount") or ""
        if meta_price:
            sale_price = _parse_vnd_int(meta_price.split(".")[0])
    if sale_price == 0 and body_text:
        found_prices = [_parse_vnd_int(m.group(1)) for m in VND_PRICE_RE.finditer(body_text)]
        valid_prices = [p for p in found_prices if 10_000 <= p <= 200_000_000]
        if valid_prices:
            sale_price = valid_prices[0]
            if len(valid_prices) > 1 and valid_prices[1] > sale_price:
                original_price = valid_prices[1]

    discount_pct = 0
    if original_price > sale_price > 0:
        discount_pct = round((original_price - sale_price) / original_price * 100)

    note = str(jsonld.get("description") or og_desc or "").strip()[:220]
    shop_name = str(jsonld.get("brand") or platform_name).strip()

    has_rich_signal = bool(raw_title or og_desc or len(body_text) > 120)

    # Use Gemini (fast LOW thinking) to clean up title, price, and write a concise honest Vietnamese note
    if llm and llm.is_enabled and has_rich_signal:
        try:
            prompt = (
                f"URL đích: {final_url}\n"
                f"Nền tảng: {platform_name}\n"
                f"JSON-LD: {json.dumps(jsonld, ensure_ascii=False)}\n"
                f"Page Title: {page_title}\n"
                f"OG Title: {og_title}\n"
                f"OG Desc: {og_desc}\n"
                f"URL Slug: {slug_hint}\n"
                f"Đoạn nội dung trang:\n{body_text[:1800]}"
            )
            extracted = llm.generate_structured(
                tier="light",
                thinking_level_override="LOW",
                system_instruction=(
                    "Bạn là trợ lý trích xuất thông tin sản phẩm Affiliate Việt Nam. "
                    "QUY TẮC CỨNG:\n"
                    "1. CHỈ dùng thông tin có thật trong dữ liệu đầu vào — TUYỆT ĐỐI KHÔNG bịa giá hay thông số.\n"
                    "2. Nếu trang không có giá rõ ràng, đặt sale_price=0, original_price=0, discount_pct=0.\n"
                    "3. title: tên sản phẩm gọn rõ (tối đa 110 ký tự), bỏ rác SEO dư thừa.\n"
                    "4. voucher_note: 1–2 câu tiếng Việt tự nhiên, KHÔNG dùng emoji/icon, tóm tắt điểm đáng chú ý/ưu đãi (và lưu ý thực tế nếu có).\n"
                    "5. Nếu dữ liệu chỉ là trang chặn bot/đăng nhập không có tên sản phẩm thật, trả title=''."
                ),
                prompt=prompt,
                response_model=ExtractedDealFields,
                temperature=0.1,
            )
            if extracted.title.strip():
                raw_title = strip_emojis(extracted.title)
            if extracted.sale_price > 0:
                sale_price = extracted.sale_price
            if extracted.original_price > sale_price > 0:
                original_price = extracted.original_price
            if extracted.discount_pct > 0:
                discount_pct = extracted.discount_pct
            elif original_price > sale_price > 0:
                discount_pct = round((original_price - sale_price) / original_price * 100)
            if extracted.voucher_note.strip():
                note = strip_emojis(extracted.voucher_note)
            if extracted.shop_name.strip():
                shop_name = strip_emojis(extracted.shop_name)
        except Exception as exc:
            logger.warning("LLM link extraction failed, using heuristic values: %s", exc)

    metadata_found = bool(raw_title)
    if not raw_title:
        raw_title = f"Sản phẩm {platform_name} (bấm Sửa tên để cập nhật)"
    if not note:
        note = (
            f"Link {platform_name} đã kiểm tra ({http_status or 'redirect'}); bổ sung giá/ghi chú nếu sàn ẩn thông tin."
            if not metadata_found
            else f"Ưu đãi trên {platform_name}."
        )

    pid = f"{source_code.replace('curated_', '')}-{make_item_id(url)[:10]}"
    deal = DealItem(
        product_id=pid,
        source=source_code,
        title=strip_emojis(raw_title)[:150],
        sale_price=sale_price,
        original_price=original_price,
        discount_pct=discount_pct,
        rating=4.8,
        sold_count=100,
        shop_name=strip_emojis(shop_name or platform_name)[:80],
        voucher_note=strip_emojis(note)[:300],
        affiliate_url=url,
    )
    return deal, metadata_found
