"""Agent 2 (Editor): Crafts viral Threads (main + natural affiliate reply) & Telegram posts for VN youth."""

from __future__ import annotations

import html
import logging
import re
from datetime import datetime

from pydantic import BaseModel

from niche_engine.config import AppSettings, NicheConfig
from niche_engine.llm import GeminiRouter
from niche_engine.models import ContentPack, DealItem, DealSpotlight, NewsItem, SourceStory

logger = logging.getLogger(__name__)
URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
EMOJI_RE = re.compile(
    "["
    "\U0001F1E0-\U0001F1FF"
    "\U0001F300-\U0001F5FF"
    "\U0001F600-\U0001F64F"
    "\U0001F680-\U0001F6FF"
    "\U0001F700-\U0001FAFF"
    "\u2300-\u23FF"
    "\u2600-\u27BF"
    "\u2B00-\u2BFF"
    "\ufe0e\ufe0f\u200d"
    "]+",
    flags=re.UNICODE,
)
THREADS_BAIT_LINE_RE = re.compile(
    r"(?:mình|em|tôi|ad)\s+(?:để|ghim|gắn|đặt)[^\n]*(?:bên dưới|dưới bình luận|dưới comment|phần bình luận)[^\n]*|"
    r"link[^\n]*(?:bên dưới|dưới bình luận|dưới comment|phần bình luận)[^\n]*",
    re.IGNORECASE,
)

# 4 công thức viral đa chủ đề chuẩn nhịp giới trẻ Việt Nam trên Threads
THREADS_VIRAL_ANGLES: list[dict[str, str]] = [
    {
        "id": "gioi_tre_trend",
        "name": "Góc Xu hướng giới trẻ / Giải trí / Cảnh báo thực tế",
        "guide": (
            "Bắt đúng chuyện đang khiến giới trẻ Việt bàn tán (đời sống, giải trí, mạng xã hội, lừa đảo, đi chơi). "
            "Mở bằng 1–2 câu đời thường cực tự nhiên như đang tám chuyện thật trên Threads, nêu 1 góc nhìn bất ngờ hoặc sự thật ít ai để ý, "
            "kết bằng câu hỏi mở khiến người đọc muốn nhảy vào kể trải nghiệm của chính họ."
        ),
    },
    {
        "id": "cong_so_ky_nang",
        "name": "Góc Công sở, Đi làm & Tiền bạc của người trẻ",
        "guide": (
            "Đánh thẳng vào tâm lý dân văn phòng trẻ, sinh viên mới ra trường hoặc freelancer "
            "(áp lực lương thưởng, kỹ năng mới, AI hỗ trợ công việc, cân bằng cuộc sống). "
            "Giọng thẳng thắn, thực tế như đồng nghiệp chia sẻ thật, kết bằng câu hỏi mở tạo tranh luận tự nhiên."
        ),
    },
    {
        "id": "doi_song_tieu_dung",
        "name": "Góc Đời sống & Tiêu dùng tỉnh táo (Đối lập)",
        "guide": (
            "Dùng cấu trúc đối lập sắc gọn kiểu 'Trên mạng nói: ... / Thực tế: ...' hoặc 'Tưởng đáng tiền vs Đáng tiền thật' "
            "(chỉ dùng chữ thuần và dấu gạch ngang '-', TUYỆT ĐỐI KHÔNG dùng icon). "
            "Giúp người trẻ nhìn tỉnh táo chuyện mua sắm, du lịch, học tập hay công nghệ, kết bằng 1 câu hỏi gọn."
        ),
    },
    {
        "id": "tinh_huong_thuc_te",
        "name": "Góc Tình huống đời thường + Ngân sách thật",
        "guide": (
            "Đi từ 1 tình huống nhỏ ai cũng từng gặp (đi làm, đi du lịch, sống một mình, tự học, chăm sóc góc sinh hoạt). "
            "Giọng gần gũi, chân thật, không rao giảng, không liệt kê thông số kỹ thuật, kết bằng câu hỏi xin góc nhìn cộng đồng Threads."
        ),
    },
]


def strip_emojis(text: str) -> str:
    """Remove all emojis/icons so published copy reads cleanly like human-written text."""
    cleaned = EMOJI_RE.sub("", text)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"(?m)^[ \t]+", "", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def pick_threads_angle(seed: int | None = None) -> dict[str, str]:
    idx = (seed if seed is not None else datetime.now().timetuple().tm_yday) % len(THREADS_VIRAL_ANGLES)
    return THREADS_VIRAL_ANGLES[idx]


class ThreadsRewritePack(BaseModel):
    threads_main_post: str
    threads_reply_post: str


class EditorAgent:
    """Agent 2: Uses Gemini Helium + strict guardrails to craft diverse Threads & Telegram posts."""

    def __init__(
        self,
        settings: AppSettings,
        niche: NicheConfig,
        llm: GeminiRouter,
    ) -> None:
        self.settings = settings
        self.niche = niche
        self.llm = llm

    def create_content_pack(
        self,
        *,
        news_items: list[NewsItem],
        deals: list[DealItem],
        date_label: str,
        topic: str | None = None,
        offline_llm: bool = False,
    ) -> ContentPack:
        if self.llm.is_enabled and not offline_llm:
            try:
                pack = self._generate_with_smart_llm(news_items, deals, date_label, topic=topic)
            except Exception as exc:
                logger.warning("Smart LLM Editor failed, falling back to offline composer: %s", exc)
                pack = self._compose_offline_pack(news_items, deals, date_label)
        else:
            pack = self._compose_offline_pack(news_items, deals, date_label)

        return self.enforce_guardrails(pack, news_items=news_items, deals=deals)

    def _generate_with_smart_llm(
        self,
        news_items: list[NewsItem],
        deals: list[DealItem],
        date_label: str,
        *,
        topic: str | None = None,
    ) -> ContentPack:
        news_block = "\n".join(
            f"{idx}. [{n.category} | {n.source}] {n.title}\n   URL: {n.url}\n   Tóm tắt gốc: {n.summary}"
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
        topic_note = f"Chủ đề ưu tiên lần này: {topic}.\n" if topic else ""

        system_instruction = (
            f"Bạn là người sáng tạo nội dung cho giới trẻ Việt Nam trên Threads ({self.niche.brand.threads_handle}) "
            f"và kênh Telegram ({self.niche.brand.telegram_handle}).\n"
            f"Phong cách viết: {self.niche.persona.tone}\n"
            f"Đối tượng độc giả: {self.niche.persona.audience}\n"
            "QUY TẮC BẮT BUỘC:\n"
            "1. Viết tiếng Việt tự nhiên như người trẻ thật đang chia sẻ trên Threads, tuyệt đối không bịa giá/thông số/link. "
            "TUYỆT ĐỐI KHÔNG dùng bất kỳ emoji hay icon nào trong toàn bộ các trường nội dung.\n"
            "2. Mọi URL phải giữ nguyên chính xác từ dữ liệu đầu vào.\n"
            "3. KHÔNG viết kiểu 'bản tin sáng' hay bản tin tổng hợp báo chí khô khan. Chỉ tập trung khai thác 1 câu chuyện/góc nhìn đắt giá nhất.\n"
            f"4. threads_main_post (ƯU TIÊN CAO NHẤT — tối đa 420 ký tự, công thức [{angle['name']}]):\n"
            f"   - Hướng triển khai: {angle['guide']}\n"
            "   - 1–2 dòng đầu đánh thẳng tâm lý khiến người đọc dừng lướt; viết thoáng, đời thường, không văn mẫu AI.\n"
            "   - TUYỆT ĐỐI CẤM nhắc đến deal, sản phẩm, link, hay bất kỳ câu nào dạng 'mình để ... ở bên dưới', 'link dưới bình luận', 'xem dưới comment', 'ghim bên dưới'.\n"
            "   - TUYỆT ĐỐI KHÔNG chèn bất kỳ đường link http/https nào trong threads_main_post.\n"
            "5. threads_reply_post (tối đa 450 ký tự — chuẩn chống mùi seeding trên Threads VN):\n"
            "   - Từ danh sách DEAL ĐÃ LỌC, hãy CHỌN ĐÚNG 1 (tối đa 2) deal KHỚP NGỮ CẢNH NHẤT với câu chuyện ở bài chính "
            "(VD: bài công sở/học tập thì chọn GITIHO/ELSA/phím cơ; bài đi chơi/đời sống thì chọn sạc dự phòng/khăn giấy/du lịch).\n"
            "   - Chuyển mạch tự nhiên từ bài chính sang deal đó, nêu rõ giá thực trả + ít nhất 1 điểm trừ thật hoặc ai KHÔNG nên mua.\n"
            f"   - Gắn Affiliate URL chính xác và 1 câu ngắn mời nhẹ vào kênh Telegram {self.niche.brand.telegram_invite_url}.\n"
            "6. telegram_post: phiên bản ngắn gọn súc tích để đăng kênh Telegram (chỉ dùng HTML cơ bản <b>, <i>, <a href=\"...\">, "
            "xuống dòng rõ ràng bằng \\n, tối đa 1500 ký tự, escape & thành &amp;), gồm câu chuyện chính + nguồn tham khảo + 1–2 deal phù hợp nhất.\n"
            "7. card_headline <= 60 ký tự, card_subheadline <= 90 ký tự, card_highlights gồm 3 gạch đầu dòng ngắn (<= 70 ký tự/dòng)."
        )

        prompt = (
            f"Ngày: {date_label}\n{topic_note}\n"
            f"=== NGUỒN CHỦ ĐỀ / TIN TỨC ===\n{news_block or '(Không có tin mới)'}\n\n"
            f"=== KHO DEAL ĐA NỀN TẢNG (chọn 1–2 món khớp chủ đề nhất) ===\n{deals_block or '(Không có deal)'}\n\n"
            "Hãy tạo ContentPack theo đúng JSON schema."
        )

        return self.llm.generate_structured(
            tier="smart",
            system_instruction=system_instruction,
            prompt=prompt,
            response_model=ContentPack,
            temperature=0.55,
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
            f"- {item.title}: {item.summary} ({item.angle_note})"
            for item in existing_pack.source_stories
        )
        deals_context = "\n".join(
            f"- {d.title} | Nền tảng: {d.shop_name or d.source} | Giá: {d.sale_price_display or 'Ưu đãi'} | Giảm: {d.discount_pct}% | Ghi chú: {d.voucher_note} | Link: {d.affiliate_url}"
            for d in deals
        ) or "\n".join(
            f"- {sp.title} | Giá: {sp.sale_price_display} | Note: {sp.review_note} | Link: {sp.affiliate_url}"
            for sp in existing_pack.deal_spotlights
        )

        system_instruction = (
            f"Bạn là người sáng tạo nội dung trẻ trung, sắc sảo trên Threads Việt Nam ({self.niche.brand.threads_handle}).\n"
            f"Phong cách: {self.niche.persona.tone}\n"
            f"CÔNG THỨC ÁP DỤNG LẦN NÀY — [{angle['name']}]:\n{angle['guide']}\n\n"
            "YÊU CẦU BẮT BUỘC:\n"
            "1. threads_main_post (<= 420 ký tự): viết khác hẳn bản cũ, bám chặt công thức phía trên. "
            "1–2 dòng đầu đánh thẳng tâm lý/nghịch lý để người đọc khựng lại, ngôn ngữ đời thường tự nhiên, TUYỆT ĐỐI KHÔNG dùng bất kỳ emoji/icon nào, kết bằng câu hỏi mở kéo reply.\n"
            "2. TUYỆT ĐỐI CẤM câu kiểu 'mình để ... ở bên dưới', 'dưới bình luận', 'dưới comment', không nhắc tới deal/link, không chứa http/https.\n"
            "3. threads_reply_post (<= 450 ký tự — không có mùi seeding): chuyển mạch tự nhiên từ bài chính sang 1 deal hợp ngữ cảnh nhất, "
            "nêu rõ giá thực trả + 1 nhược điểm thật hoặc ai KHÔNG nên mua + Affiliate URL chính xác "
            f"+ 1 câu nhẹ mời vào Telegram {self.niche.brand.telegram_invite_url}."
        )
        prompt = (
            f"Bản Threads cũ (hãy đổi góc viết mới hoàn toàn, cuốn và đời hơn bản này):\n{existing_pack.threads_main_post}\n\n"
            f"Chủ đề / tin gốc:\n{news_context or existing_pack.post_title}\n\n"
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
        stories = [
            SourceStory(
                title=n.title,
                url=n.url,
                summary=n.summary or f"Ghi nhận từ {n.source}.",
                angle_note=n.why_selected or f"Chủ đề {n.category} đáng chú ý từ {n.source}.",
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
                    " - ".join(d.highlights[:2])
                    if d.highlights
                    else d.voucher_note or f"Đánh giá {d.rating}/5 tại {d.shop_name or d.source}."
                ),
                affiliate_url=d.affiliate_url,
            )
            for d in deals[:2]
        ]

        lead_story = news_items[0] if news_items else None
        lead_title = lead_story.title if lead_story else f"Chuyện đáng chú ý ngày {date_label}"
        topic_tag = lead_story.category if lead_story else "Đời sống"
        lead_deal = spotlights[0] if spotlights else None

        threads_main = (
            f"Đọc chuyện '{_truncate_clean(lead_title, 120)}' mà thấy đúng tâm lý nhiều người trẻ bây giờ.\n\n"
            f"{_truncate_clean(lead_story.summary, 180) if lead_story and lead_story.summary else 'Nhiều thứ trên mạng nghe rất hay nhưng trải nghiệm thực tế lại khác hẳn.'}\n\n"
            "Mọi người gặp tình huống tương tự ngoài đời thường xử lý kiểu nào?"
        )

        if lead_deal:
            disc_txt = f", -{lead_deal.discount_pct}%" if lead_deal.discount_pct > 0 else ""
            threads_reply = (
                f"Tiện nói chuyện chọn đồ đáng tiền, món này đang có giá ổn: {_truncate_clean(lead_deal.title, 85)} "
                f"({lead_deal.sale_price_display}{disc_txt}).\n"
                f"{lead_deal.affiliate_url}\n\n"
                f"Kênh tổng hợp deal chọn lọc và góc nhìn đời sống: {brand.telegram_invite_url}"
            )
        else:
            threads_reply = f"Xem thêm các chủ đề và deal chọn lọc tại Telegram: {brand.telegram_invite_url}"

        tg_lines = [
            f"<b>{html.escape(brand.name)} — {html.escape(date_label)}</b>",
            "",
        ]
        for idx, s in enumerate(stories[:3], start=1):
            tg_lines.append(
                f"{idx}. <a href=\"{html.escape(s.url)}\"><b>{html.escape(s.title)}</b></a>\n"
                f"{html.escape(_truncate_clean(s.summary, 150))}"
            )
        if spotlights:
            tg_lines.extend(["", "<b>Gợi ý đáng tiền hôm nay</b>"])
            for sp in spotlights:
                price_txt = f"<b>{html.escape(sp.sale_price_display)}</b>"
                if sp.original_price_display:
                    price_txt += f" <s>{html.escape(sp.original_price_display)}</s>"
                disc_part = f" (-{sp.discount_pct}%)" if sp.discount_pct > 0 else ""
                tg_lines.append(
                    f"- <b>{html.escape(sp.title)}</b>\n"
                    f"Giá: {price_txt}{disc_part} — <a href=\"{html.escape(sp.affiliate_url)}\">Xem chi tiết</a>"
                )

        highlights = [_truncate_clean(n.title, 70) for n in news_items[:3]] or [_truncate_clean(brand.tagline, 70)]
        return ContentPack(
            topic_tag=topic_tag,
            post_title=_truncate_clean(lead_title, 115),
            source_stories=stories,
            deal_spotlights=spotlights,
            threads_main_post=threads_main,
            threads_reply_post=threads_reply,
            telegram_post="\n".join(tg_lines),
            card_headline=_truncate_clean(lead_title, 58),
            card_subheadline=f"{brand.name} — {date_label}",
            card_highlights=highlights,
        )

    def enforce_guardrails(
        self,
        pack: ContentPack,
        *,
        news_items: list[NewsItem],
        deals: list[DealItem],
    ) -> ContentPack:
        """Prevent hallucinated prices/links, strip emojis & comment-bait, protect Threads organic reach."""
        deal_map = {d.product_id: d for d in deals}

        # 1. Force verified affiliate URLs & exact prices on DealSpotlights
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
                    sale_price_display=matched.sale_price_display or sp.sale_price_display or "Xem ưu đãi",
                    original_price_display=matched.original_price_display,
                    discount_pct=matched.discount_pct,
                    review_note=strip_emojis(sp.review_note),
                    affiliate_url=matched.affiliate_url,
                )
            )
        if not verified_spotlights and deals:
            for d in deals[:2]:
                verified_spotlights.append(
                    DealSpotlight(
                        product_id=d.product_id,
                        title=d.title,
                        sale_price_display=d.sale_price_display or "Xem ưu đãi",
                        original_price_display=d.original_price_display,
                        discount_pct=d.discount_pct,
                        review_note=strip_emojis(" - ".join(d.highlights[:2]) or d.voucher_note or d.shop_name),
                        affiliate_url=d.affiliate_url,
                    )
                )
        pack.deal_spotlights = verified_spotlights

        # 2. Verify source URLs match scouted sources
        valid_news_urls = {n.url for n in news_items}
        for idx, st in enumerate(pack.source_stories):
            if valid_news_urls and st.url not in valid_news_urls and idx < len(news_items):
                st.url = news_items[idx].url
            st.title = strip_emojis(st.title)
            st.summary = strip_emojis(st.summary)
            st.angle_note = strip_emojis(st.angle_note)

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
            lead = verified_spotlights[0] if verified_spotlights else deals[0]
            suffix = f"\n{lead.affiliate_url}"
            reply = _truncate_clean(reply, 495 - len(suffix)) + suffix
        pack.threads_reply_post = _truncate_clean(reply, 495)

        # 5. Strip emojis across Telegram & Card text, escape bare &, and ensure at least 1 deal link exists
        pack.topic_tag = strip_emojis(pack.topic_tag) or "Đời sống"
        pack.post_title = _truncate_clean(strip_emojis(pack.post_title or pack.card_headline), 130)
        pack.telegram_post = strip_emojis(pack.telegram_post)
        pack.card_headline = strip_emojis(pack.card_headline)
        pack.card_subheadline = strip_emojis(pack.card_subheadline)
        pack.card_highlights = [strip_emojis(h) for h in pack.card_highlights]

        pack.telegram_post = re.sub(r"&(?!amp;|lt;|gt;|quot;|#\d+;|#x[0-9a-fA-F]+;)", "&amp;", pack.telegram_post)
        featured_deals = verified_spotlights or []
        if featured_deals and not any(sp.affiliate_url in pack.telegram_post for sp in featured_deals):
            sp = featured_deals[0]
            pack.telegram_post += (
                f"\n\n- <a href=\"{html.escape(sp.affiliate_url)}\">"
                f"{html.escape(sp.title[:70])} ({html.escape(sp.sale_price_display)})</a>"
            )

        return pack


def _truncate_clean(text: str, max_len: int) -> str:
    text = text.strip()
    if len(text) <= max_len:
        return text
    clipped = text[: max_len - 1]
    if " " in clipped:
        clipped = clipped.rsplit(" ", 1)[0]
    return clipped.rstrip(" ,.;:-") + "…"
