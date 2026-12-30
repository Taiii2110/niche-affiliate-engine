"""Agent 2 (Editor): Crafts Telegram digest, Threads post+reply, and Email HTML with strict guardrails."""

from __future__ import annotations

import html
import logging
import re
from datetime import datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from pydantic import BaseModel

from niche_engine.config import AppSettings, NicheConfig
from niche_engine.llm import GeminiRouter
from niche_engine.models import ContentPack, DealItem, DealSpotlight, EmailNewsItem, NewsItem

logger = logging.getLogger(__name__)
URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
EMOJI_RE = re.compile(
    "["
    "\U0001F1E0-\U0001F1FF"  # flags
    "\U0001F300-\U0001F5FF"  # symbols & pictographs
    "\U0001F600-\U0001F64F"  # emoticons
    "\U0001F680-\U0001F6FF"  # transport & map
    "\U0001F700-\U0001FAFF"  # extended symbols & pictographs
    "\u2300-\u23FF"          # misc technical
    "\u2600-\u27BF"          # dingbats & misc symbols (incl. ❌ ✅ ☀️ ✨)
    "\u2B00-\u2BFF"          # arrows & shapes
    "\ufe0e\ufe0f\u200d"     # variation selectors & ZWJ
    "]+",
    flags=re.UNICODE,
)
THREADS_BAIT_LINE_RE = re.compile(
    r"(?:mình|em|tôi|ad)\s+(?:để|ghim|gắn|đặt)[^\n]*(?:bên dưới|dưới bình luận|dưới comment|phần bình luận)[^\n]*|"
    r"link[^\n]*(?:bên dưới|dưới bình luận|dưới comment|phần bình luận)[^\n]*",
    re.IGNORECASE,
)


def strip_emojis(text: str) -> str:
    """Remove all emojis/icons so published copy reads cleanly like human-written text."""
    cleaned = EMOJI_RE.sub("", text)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"(?m)^[ \t]+", "", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()

# 3 công thức viral đúng nhịp Threads Việt Nam (luân phiên tự động để kênh không bị một màu)
THREADS_VIRAL_ANGLES: list[dict[str, str]] = [
    {
        "id": "office_ai",
        "name": "Góc Công sở × AI",
        "guide": (
            "Đánh thẳng vào nỗi đau/tâm lý dân văn phòng trẻ & dev trước làn sóng AI "
            "(sợ bị thay thế, sếp đòi dùng AI làm nhanh gấp đôi, phụ thuộc AI cloud hay mất kiểm soát agent). "
            "Mở bằng 1–2 câu ngắn cực chạm, giọng thẳng thắn như kể chuyện công sở thật, "
            "kết bằng câu hỏi mở khiến anh em đi làm phải nhảy vào chia sẻ/tranh luận."
        ),
    },
    {
        "id": "worth_vs_regret",
        "name": "Góc Đáng tiền vs Tiền ngu (Đối lập)",
        "guide": (
            "Dùng cấu trúc đối lập sắc gọn kiểu 'Hãng hứa: ... / Thực tế: ...' hoặc 'Tổng kết đáng tiền vs phí tiền' / 'Không giấu nghề' (chỉ dùng chữ thuần và dấu gạch ngang '-', KHÔNG dùng icon). "
            "So sánh thứ bị thổi phồng/lời hứa rỗng trong giới tech với giá trị thực tế hàng ngày. "
            "Nhịp văn ngắn, thoáng, dùng ngôn ngữ đời thường tự nhiên (đáng từng đồng, tỉnh táo), "
            "kết bằng 1 câu hỏi mời mọi người kể trải nghiệm thật của họ."
        ),
    },
    {
        "id": "real_budget",
        "name": "Góc Tình huống thật + Ngân sách cụ thể",
        "guide": (
            "Kể từ 1 tình huống đời thường ai đi làm/đi học cũng gặp (đi làm cần gọn nhẹ, tối ưu góc bàn làm việc, "
            "chọn đồ công nghệ hợp túi tiền không mua theo trend). Giọng gần gũi như bạn bè hỏi/bàn chuyện thật trên Threads, "
            "tuyệt đối không liệt kê thông số kỹ thuật khô khan, kết bằng câu hỏi mở xin góc nhìn/kinh nghiệm thực tế."
        ),
    },
]


def pick_threads_angle(seed: int | None = None) -> dict[str, str]:
    idx = (seed if seed is not None else datetime.now().timetuple().tm_yday) % len(THREADS_VIRAL_ANGLES)
    return THREADS_VIRAL_ANGLES[idx]


class ThreadsRewritePack(BaseModel):
    threads_main_post: str
    threads_reply_post: str


class EditorAgent:
    """Agent 2: Uses Smart LLM tier + deterministic price/link anti-hallucination guardrails."""

    def __init__(
        self,
        settings: AppSettings,
        niche: NicheConfig,
        llm: GeminiRouter,
    ) -> None:
        self.settings = settings
        self.niche = niche
        self.llm = llm
        templates_dir = self.settings.resolve_path("templates")
        self.jinja = Environment(
            loader=FileSystemLoader(str(templates_dir)),
            autoescape=select_autoescape(["html", "xml"]),
        )

    def create_content_pack(
        self,
        *,
        news_items: list[NewsItem],
        deals: list[DealItem],
        date_label: str,
        offline_llm: bool = False,
    ) -> tuple[ContentPack, str]:
        if self.llm.is_enabled and not offline_llm:
            try:
                pack = self._generate_with_smart_llm(news_items, deals, date_label)
            except Exception as exc:
                logger.warning("Smart LLM Editor failed, falling back to offline composer: %s", exc)
                pack = self._compose_offline_pack(news_items, deals, date_label)
        else:
            pack = self._compose_offline_pack(news_items, deals, date_label)

        pack = self.enforce_guardrails(pack, news_items=news_items, deals=deals)
        email_html = self.render_email_html(pack, date_label=date_label)
        return pack, email_html

    def _generate_with_smart_llm(
        self,
        news_items: list[NewsItem],
        deals: list[DealItem],
        date_label: str,
    ) -> ContentPack:
        news_block = "\n".join(
            f"{idx}. [{n.source}] {n.title}\n   URL: {n.url}\n   Tóm tắt gốc: {n.summary}"
            for idx, n in enumerate(news_items, start=1)
        )
        deals_block = "\n".join(
            (
                f"{idx}. product_id={d.product_id} | Nền tảng/Nguồn: {d.source} | {d.title}\n"
                f"   Giá sale: {d.sale_price_display or 'Xem ưu đãi'} | Giá gốc: {d.original_price_display or 'N/A'} | "
                f"Giảm: {d.discount_pct}% | Rating: {d.rating} | Đã bán: {d.sold_count}\n"
                f"   Shop/Brand: {d.shop_name} | Voucher/Ghi chú: {d.voucher_note}\n"
                f"   Highlights: {'; '.join(d.highlights) if d.highlights else 'N/A'}\n"
                f"   Affiliate URL: {d.affiliate_url}"
            )
            for idx, d in enumerate(deals, start=1)
        )

        angle = pick_threads_angle()
        system_instruction = (
            f"Bạn là tổng biên tập của thương hiệu '{self.niche.brand.name}' "
            f"({self.niche.brand.tagline}).\n"
            f"Phong cách viết: {self.niche.persona.tone}\n"
            f"Đối tượng độc giả: {self.niche.persona.audience}\n"
            "QUY TẮC BẮT BUỘC:\n"
            "1. Viết tiếng Việt tự nhiên, gọn gàng, tuyệt đối không bịa giá/thông số/link. TUYỆT ĐỐI KHÔNG dùng bất kỳ emoji hay icon nào trong tất cả các trường nội dung.\n"
            "2. Mọi URL phải giữ nguyên chính xác từ dữ liệu đầu vào.\n"
            "3. telegram_digest dùng định dạng HTML cơ bản của Telegram (chỉ dùng <b>, <i>, <a href=\"...\">), "
            "PHẢI xuống dòng rõ ràng bằng ký tự \\n giữa tiêu đề, từng tin và mục deal để dễ đọc lướt trên điện thoại, "
            "dài tối đa 2200 ký tự, escape ký tự & thành &amp;.\n"
            f"4. threads_main_post (ƯU TIÊN CAO NHẤT — tối đa 420 ký tự, áp dụng công thức [{angle['name']}]):\n"
            f"   - Hướng triển khai hôm nay: {angle['guide']}\n"
            "   - CHỈ bám 1 (tối đa 2) chi tiết đắt giá nhất từ tin tức — KHÔNG liệt kê tin khô khan.\n"
            "   - 1–3 dòng đầu cực cuốn khiến người đọc dừng lướt; viết như người thật trên Threads VN (có thể xuống dòng thoáng, tuyệt đối không văn mẫu AI).\n"
            "   - TUYỆT ĐỐI CẤM nhắc đến deal, sản phẩm, link, hay bất kỳ câu nào dạng 'mình để ... ở bên dưới', 'link dưới bình luận', 'xem dưới comment', 'ghim bên dưới'.\n"
            "   - TUYỆT ĐỐI KHÔNG chèn bất kỳ đường link http/https nào trong threads_main_post.\n"
            "5. threads_reply_post (tối đa 450 ký tự — chuẩn chống mùi seeding / 'check var' trên Threads VN):\n"
            "   - Chuyển mạch cực tự nhiên từ ý bài chính sang 1 deal đồ tech/setup hợp ngữ cảnh nhất.\n"
            "   - KHÔNG chép thông số kiểu mô tả sàn. Hãy nêu: bối cảnh dùng thật + giá thực trả sau voucher + **ít nhất 1 nhược điểm thật hoặc ai KHÔNG nên mua** để người đọc tin tưởng.\n"
            "   - Gắn Affiliate URL chính xác từ dữ liệu đầu vào và 1 câu ngắn tự nhiên mời vào Telegram "
            f"{self.niche.brand.telegram_invite_url}.\n"
            "6. card_headline <= 60 ký tự, card_subheadline <= 90 ký tự, card_highlights gồm đúng 3 gạch đầu dòng ngắn (mỗi dòng <= 70 ký tự)."
        )

        prompt = (
            f"Ngày bản tin: {date_label}\n\n"
            f"=== TIN TỨC ĐÃ CHỌN ===\n{news_block or '(Không có tin mới)'}\n\n"
            f"=== DEAL ĐÃ LỌC ===\n{deals_block or '(Không có deal hôm nay)'}\n\n"
            "Hãy tạo trọn bộ ContentPack theo đúng JSON schema."
        )

        return self.llm.generate_structured(
            tier="smart",
            system_instruction=system_instruction,
            prompt=prompt,
            response_model=ContentPack,
            temperature=0.45,
        )

    def regenerate_threads_only(
        self,
        *,
        existing_pack: ContentPack,
        deals: list[DealItem],
        angle_index: int | None = None,
    ) -> tuple[str, str]:
        """Use Gemini Helium to rewrite a fresher, spicier Threads main + reply using a rotating VN viral angle."""
        angle = pick_threads_angle(angle_index)
        news_context = "\n".join(
            f"- {item.title}: {item.summary} ({item.why_it_matters})"
            for item in existing_pack.email_news_items
        )
        deals_context = "\n".join(
            f"- {d.title} | Giá: {d.sale_price_display} | Giảm: {d.discount_pct}% | Voucher: {d.voucher_note} | Link: {d.affiliate_url}"
            for d in deals
        ) or "\n".join(
            f"- {sp.title} | Giá: {sp.sale_price_display} | Note: {sp.review_note} | Link: {sp.affiliate_url}"
            for sp in existing_pack.deal_spotlights
        )

        system_instruction = (
            f"Bạn là người sáng tạo nội dung công nghệ có gu sắc sảo trên Threads Việt Nam ({self.niche.brand.threads_handle}).\n"
            f"Phong cách: {self.niche.persona.tone}\n"
            f"CÔNG THỨC ÁP DỤNG LẦN NÀY — [{angle['name']}]:\n{angle['guide']}\n\n"
            "YÊU CẦU BẮT BUỘC:\n"
            "1. threads_main_post (<= 420 ký tự): viết khác hẳn bản cũ, bám chặt công thức phía trên. "
            "1–2 dòng đầu đánh thẳng tâm lý/nghịch lý để người đọc khựng lại, ngôn ngữ đời thường tự nhiên, TUYỆT ĐỐI KHÔNG dùng bất kỳ emoji/icon nào, kết bằng câu hỏi mở kéo reply.\n"
            "2. TUYỆT ĐỐI CẤM câu kiểu 'mình để ... ở bên dưới', 'dưới bình luận', 'dưới comment', không nhắc tới deal/link, không chứa http/https.\n"
            "3. threads_reply_post (<= 450 ký tự — không có mùi seeding): chuyển mạch tự nhiên từ bài chính sang 1 deal hợp ngữ cảnh nhất, "
            "nêu rõ **giá thực trả sau voucher** + **1 nhược điểm thật hoặc ai KHÔNG nên mua** + Affiliate URL chính xác "
            f"+ 1 câu nhẹ mời vào Telegram {self.niche.brand.telegram_invite_url}."
        )
        prompt = (
            f"Bản Threads cũ (hãy đổi góc viết mới hoàn toàn, cuốn và đời hơn bản này):\n{existing_pack.threads_main_post}\n\n"
            f"Tin gốc:\n{news_context}\n\n"
            f"Deal có sẵn:\n{deals_context}"
        )

        rewritten = self.llm.generate_structured(
            tier="smart",
            system_instruction=system_instruction,
            prompt=prompt,
            response_model=ThreadsRewritePack,
            temperature=0.78,
        )
        temp_pack = existing_pack.model_copy(
            update={
                "threads_main_post": rewritten.threads_main_post,
                "threads_reply_post": rewritten.threads_reply_post,
            }
        )
        enforced = self.enforce_guardrails(temp_pack, news_items=[], deals=deals)
        return enforced.threads_main_post, enforced.threads_reply_post

    def _compose_offline_pack(
        self,
        news_items: list[NewsItem],
        deals: list[DealItem],
        date_label: str,
    ) -> ContentPack:
        brand = self.niche.brand
        email_news = [
            EmailNewsItem(
                title=n.title,
                url=n.url,
                summary=n.summary or f"Cập nhật mới từ {n.source}.",
                why_it_matters=n.why_selected or f"Tin nổi bật trong nhóm chủ đề {brand.name} từ {n.source}.",
            )
            for n in news_items
        ]
        spotlights = [
            DealSpotlight(
                product_id=d.product_id,
                title=d.title,
                sale_price_display=d.sale_price_display or "Xem giá ưu đãi",
                original_price_display=d.original_price_display,
                discount_pct=d.discount_pct,
                review_note=(
                    " • ".join(d.highlights[:2])
                    if d.highlights
                    else f"Đánh giá {d.rating}/5 ({d.sold_count} lượt bán) tại {d.shop_name or 'shop uy tín'}."
                )
                + (f" ({d.voucher_note})" if d.voucher_note else ""),
                affiliate_url=d.affiliate_url,
            )
            for d in deals
        ]

        # Build crisp Telegram HTML digest (zero emojis)
        tg_lines = [
            f"<b>{html.escape(brand.name)} — {html.escape(date_label)}</b>",
            f"<i>{html.escape(brand.tagline)}</i>",
            "",
            "<b>Tin đáng chú ý sáng nay</b>",
        ]
        for idx, n in enumerate(email_news, start=1):
            tg_lines.append(
                f"{idx}. <a href=\"{html.escape(n.url)}\"><b>{html.escape(n.title)}</b></a>\n"
                f"{html.escape(_truncate_clean(n.summary, 160))}"
            )

        if spotlights:
            tg_lines.extend(["", "<b>Deal lọc kỹ hôm nay</b>"])
            for sp in spotlights:
                price_txt = f"<b>{html.escape(sp.sale_price_display)}</b>"
                if sp.original_price_display:
                    price_txt += f" <s>{html.escape(sp.original_price_display)}</s>"
                disc_part = f" (-{sp.discount_pct}%)" if sp.discount_pct > 0 else ""
                tg_lines.append(
                    f"- <b>{html.escape(sp.title)}</b>\n"
                    f"Giá: {price_txt}{disc_part} — <a href=\"{html.escape(sp.affiliate_url)}\">Xem sản phẩm</a>"
                )

        tg_lines.extend(
            [
                "",
                f"Lưu kênh {html.escape(brand.telegram_handle)} để đọc bản tin ngắn mỗi sáng.",
            ]
        )

        lead_news = news_items[0].title if news_items else f"Điểm tin công nghệ {date_label}"
        lead_deal = spotlights[0] if spotlights else None

        threads_main_lines = [f"Sáng {date_label} đọc tin tech mà thấy đáng suy ngẫm thật:"]
        for item in news_items[:2]:
            threads_main_lines.append(f"- {_truncate_clean(item.title, 110)}")
        threads_main_lines.append("\nAnh em làm tech thấy xu hướng này đáng mừng hay đáng lo hơn?")
        threads_main = "\n".join(threads_main_lines)

        if lead_deal:
            disc_txt = f", -{lead_deal.discount_pct}%" if lead_deal.discount_pct > 0 else ""
            threads_reply = (
                f"Tiện chuyện đồ setup, hôm nay có {_truncate_clean(lead_deal.title, 82)} "
                f"giá {lead_deal.sale_price_display}{disc_txt}:\n"
                f"{lead_deal.affiliate_url}\n\n"
                f"Đọc bản tin công nghệ và kèo lọc mỗi sáng tại Telegram: {brand.telegram_invite_url}"
            )
        else:
            threads_reply = (
                f"Đọc trọn bộ bản tin sáng mỗi ngày tại Telegram {brand.telegram_handle}: "
                f"{brand.telegram_invite_url}"
            )

        subject = f"{brand.name} ({date_label}): {_truncate_clean(lead_news, 60)}"
        highlights = [_truncate_clean(n.title, 72) for n in news_items[:3]] or [_truncate_clean(brand.tagline, 72)]

        return ContentPack(
            newsletter_subject=subject[:115],
            email_intro=(
                f"Chào buổi sáng! Đây là tóm tắt nhanh {len(email_news)} chuyển động đáng chú ý nhất "
                f"và {len(spotlights)} deal công nghệ đã được lọc kỹ hôm nay."
            ),
            email_news_items=email_news,
            deal_spotlights=spotlights,
            telegram_digest="\n".join(tg_lines),
            threads_main_post=threads_main,
            threads_reply_post=threads_reply,
            card_headline=f"Bản tin sáng {date_label}",
            card_subheadline=lead_news[:88],
            card_highlights=highlights,
        )

    def enforce_guardrails(
        self,
        pack: ContentPack,
        *,
        news_items: list[NewsItem],
        deals: list[DealItem],
    ) -> ContentPack:
        """Prevent LLM hallucinated prices/links and protect Threads organic reach."""
        deal_map = {d.product_id: d for d in deals}

        # 1. Force verified affiliate URLs & exact prices on all DealSpotlights
        verified_spotlights: list[DealSpotlight] = []
        for idx, sp in enumerate(pack.deal_spotlights):
            matched = deal_map.get(sp.product_id)
            if not matched and idx < len(deals):
                matched = deals[idx]
            if not matched:
                continue
            verified_spotlights.append(
                DealSpotlight(
                    product_id=matched.product_id,
                    title=matched.title,
                    sale_price_display=matched.sale_price_display or sp.sale_price_display,
                    original_price_display=matched.original_price_display,
                    discount_pct=matched.discount_pct,
                    review_note=sp.review_note,
                    affiliate_url=matched.affiliate_url,
                )
            )
        if not verified_spotlights and deals:
            for d in deals:
                verified_spotlights.append(
                    DealSpotlight(
                        product_id=d.product_id,
                        title=d.title,
                        sale_price_display=d.sale_price_display or "Xem giá ưu đãi",
                        original_price_display=d.original_price_display,
                        discount_pct=d.discount_pct,
                        review_note=" • ".join(d.highlights[:2]) or d.voucher_note or d.shop_name,
                        affiliate_url=d.affiliate_url,
                    )
                )
        pack.deal_spotlights = verified_spotlights

        # 2. Verify news URLs match scouted sources
        valid_news_urls = {n.url for n in news_items}
        for idx, en in enumerate(pack.email_news_items):
            if en.url not in valid_news_urls and idx < len(news_items):
                en.url = news_items[idx].url

        # 3. Strip emojis, external URLs & comment-bait lines from Threads main post
        cleaned_main = strip_emojis(THREADS_BAIT_LINE_RE.sub("", pack.threads_main_post))
        if self.niche.publishing.threads_link_in_reply:
            cleaned_main = URL_RE.sub("", cleaned_main)
        cleaned_main = re.sub(r"[ \t]{2,}", " ", cleaned_main)
        cleaned_main = re.sub(r"\n{3,}", "\n\n", cleaned_main).strip()
        pack.threads_main_post = _truncate_clean(cleaned_main, 495)

        # 4. Strip emojis & guarantee at least one verified deal affiliate link appears verbatim in Threads reply
        reply = strip_emojis(pack.threads_reply_post)
        if deals and not any(d.affiliate_url in reply for d in deals):
            suffix = f"\n{deals[0].affiliate_url}"
            reply = _truncate_clean(reply, 495 - len(suffix)) + suffix
        pack.threads_reply_post = _truncate_clean(reply, 495)

        # 5. Strip emojis across Telegram, Email & Card text, escape bare &, and guarantee deal links exist
        pack.telegram_digest = strip_emojis(pack.telegram_digest)
        pack.newsletter_subject = _truncate_clean(strip_emojis(pack.newsletter_subject), 115)
        pack.email_intro = strip_emojis(pack.email_intro)
        pack.card_headline = strip_emojis(pack.card_headline)
        pack.card_subheadline = strip_emojis(pack.card_subheadline)
        pack.card_highlights = [strip_emojis(h) for h in pack.card_highlights]
        for en in pack.email_news_items:
            en.title = strip_emojis(en.title)
            en.summary = strip_emojis(en.summary)
            en.why_it_matters = strip_emojis(en.why_it_matters)
        for sp in pack.deal_spotlights:
            sp.review_note = strip_emojis(sp.review_note)

        pack.telegram_digest = re.sub(r"&(?!amp;|lt;|gt;|quot;|#\d+;|#x[0-9a-fA-F]+;)", "&amp;", pack.telegram_digest)
        for d in deals:
            if d.affiliate_url not in pack.telegram_digest:
                pack.telegram_digest += (
                    f"\n- <a href=\"{html.escape(d.affiliate_url)}\">"
                    f"{html.escape(d.title[:65])} ({html.escape(d.sale_price_display)})</a>"
                )

        return pack

    def render_email_html(self, pack: ContentPack, *, date_label: str) -> str:
        template = self.jinja.get_template("newsletter.html")
        return template.render(
            subject=pack.newsletter_subject,
            date_label=date_label,
            brand=self.niche.brand,
            sponsor=self.niche.publishing.sponsor,
            pack=pack,
        )


def _truncate_clean(text: str, max_len: int) -> str:
    text = text.strip()
    if len(text) <= max_len:
        return text
    clipped = text[: max_len - 1]
    if " " in clipped:
        clipped = clipped.rsplit(" ", 1)[0]
    return clipped.rstrip(" ,.;:-") + "…"
