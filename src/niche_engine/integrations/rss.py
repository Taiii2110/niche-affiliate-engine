"""RSS/Atom news fetcher with freshness filtering and clean text extraction."""

from __future__ import annotations

import calendar
import html
import logging
import re
from datetime import datetime, timedelta, timezone

import feedparser
import httpx

from niche_engine.config import RSSFeedConfig
from niche_engine.models import NewsItem, make_item_id, normalize_url

logger = logging.getLogger(__name__)
HTML_TAG_RE = re.compile(r"<[^>]+>")
WHITESPACE_RE = re.compile(r"\s+")


def clean_html_text(raw: str, max_len: int = 380) -> str:
    if not raw:
        return ""
    text = HTML_TAG_RE.sub(" ", raw)
    text = html.unescape(text)
    text = WHITESPACE_RE.sub(" ", text).strip()
    if len(text) > max_len:
        return text[: max_len - 1].rstrip() + "…"
    return text


def _parse_entry_time(entry: dict) -> datetime:
    struct_time = entry.get("published_parsed") or entry.get("updated_parsed")
    if struct_time:
        return datetime.fromtimestamp(calendar.timegm(struct_time), tz=timezone.utc)
    return datetime.now(timezone.utc)


def fetch_rss_feed(
    feed_cfg: RSSFeedConfig,
    *,
    max_age_hours: int = 48,
    max_items: int = 8,
    timeout: float = 15.0,
    client: httpx.Client | None = None,
) -> list[NewsItem]:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=max_age_hours)
    headers = {
        "User-Agent": "NicheAffiliateEngine/0.1 (+https://github.com/niche-affiliate-engine)",
        "Accept": "application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
    }

    own_client = client is None
    http = client or httpx.Client(timeout=timeout, follow_redirects=True, headers=headers)
    try:
        resp = http.get(feed_cfg.url, headers=headers)
        resp.raise_for_status()
        parsed = feedparser.parse(resp.text)
    except Exception as exc:
        logger.warning("Failed to fetch RSS '%s' (%s): %s", feed_cfg.name, feed_cfg.url, exc)
        return []
    finally:
        if own_client:
            http.close()

    items: list[NewsItem] = []
    for entry in parsed.entries[: max_items * 2]:
        link = (entry.get("link") or "").strip()
        title = clean_html_text(entry.get("title") or "", max_len=200)
        if not link or not title:
            continue

        published_at = _parse_entry_time(entry)
        if published_at < cutoff:
            continue

        raw_summary = entry.get("summary") or entry.get("description") or ""
        summary = clean_html_text(raw_summary, max_len=360)
        clean_link = normalize_url(link)
        items.append(
            NewsItem(
                item_id=make_item_id(clean_link),
                title=title,
                url=clean_link,
                source=feed_cfg.name,
                category=feed_cfg.category,
                summary=summary,
                lang=feed_cfg.lang,
                published_at=published_at,
                score=feed_cfg.weight,
            )
        )
        if len(items) >= max_items:
            break

    return items
