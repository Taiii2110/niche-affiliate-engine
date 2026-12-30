"""Agent 2 (Editor): Crafts authentic, human-sounding VN Threads posts calibrated from 213 real Threads posts."""

from __future__ import annotations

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
    r"(?:mình|em|tôi|tui|ad)\s+(?:để|ghim|gắn|đặt)[^\n]*(?:bên dưới|dưới bình luận|dưới comment|phần bình luận)[^\n]*|"
    r"link[^\n]*(?:bên dưới|dưới bình luận|dưới comment|phần bình luận)[^\n]*",
    re.IGNORECASE,
)

# 6 công thức viết văn tự nhiên rút trực tiếp từ dữ liệu 213 bài Threads VN thật (median 95 ký tự, 77% < 200 ký tự, 91.5% không chấm cuối bài)
THREADS_VIRAL_ANGLES: list[dict[str, str]] = [
    {
        "id": "thac_mac_nguoc_doi",
        "name": "Kiểu 1: Thắc mắc cộc lốc kiểu 'Ủa...' / 'Có một chuyện chưa hiểu lắm...'",
        "guide": (
            "Nhảy thẳng vào 1 chuyện vô lý hoặc trớ trêu trong đời sống/công sở/xã hội từ tin gốc. "
            "Viết cực gọn 1-2 câu (70-180 ký tự), giọng như đang hỏi thiệt bạn bè ('Ủa...', 'có một chuyện mình chưa hiểu lắm là...'). "
            "Không rào trước đón sau, không giải thích dài dòng, có thể bỏ dấu chấm cuối hoặc chốt nhẹ bằng ':))' hay 'nhỉ'."
        ),
    },
    {
        "id": "ke_chuyen_ngan_doi_thuong",
        "name": "Kiểu 2: Kể 1 cảnh nhỏ đời thường 2-3 dòng cụt, nói xong là dừng",
        "guide": (
            "Chuyển ý từ tin gốc thành 1 tình huống cá nhân rất cụ thể (gắn con số, thời điểm, hoặc 1 chi tiết đời thật). "
            "Viết 2-3 dòng ngắn, mỗi dòng 1 ý cụt như người thật gõ vội trên điện thoại (80-200 ký tự). "
            "Nói xong ý chính hoặc tự cà khịa nhẹ 1 câu rồi DỪNG NGAY — tuyệt đối không viết câu kết kiểu 'Mọi người thấy sao?'."
        ),
    },
    {
        "id": "than_tho_dong_cam",
        "name": "Kiểu 3: Than nhẹ / cảm thán tự nhiên kiểu nhắn tin",
        "guide": (
            "Bắt đúng cảm xúc thật khi đọc tin gốc (ngán, bất ngờ, buồn cười, thấy mình trong đó). "
            "Cho phép viết thường chữ đầu nếu hợp giọng tâm sự, dùng xưng hô 'mình' hoặc 'tui', chêm 1-2 từ đệm tự nhiên ('kiểu', 'cơ mà', 'thật sự', 'á', 'chứ'). "
            "Độ dài 90-210 ký tự, không chấm câu cứng ở cuối."
        ),
    },
    {
        "id": "xin_kinh_nghiem_that",
        "name": "Kiểu 4: Hỏi kinh nghiệm thật / Nhờ cộng đồng Threads",
        "guide": (
            "Đặt 1 câu hỏi rất đời, rất cụ thể liên quan tới chuyện trong tin (chi tiêu, đi chơi, đi làm, học kỹ năng, tránh bẫy lừa đảo). "
            "Nêu rõ hoàn cảnh của bản thân trước rồi mới hỏi nhẹ ('mng cho mình hỏi thật...', 'ai từng gặp cảnh này chưa...'). "
            "Độ dài 100-220 ký tự, giọng thật như cần lời khuyên chứ không phải câu hỏi khảo sát."
        ),
    },
    {
        "id": "nhan_xet_thang_1_cu",
        "name": "Kiểu 5: Nhận xét thẳng tưng 1-2 câu sắc gọn",
        "guide": (
            "Tóm đúng 1 sự thật gai góc hoặc nghịch lý từ tin gốc bằng 1-2 câu nói thẳng không vòng vo (70-170 ký tự). "
            "Không giảng đạo, không tổng kết, không dùng cấu trúc 'A thì... còn B thì...' kiểu văn mẫu."
        ),
    },
    {
        "id": "canh_bao_review_thuc_te",
        "name": "Kiểu 6: Kể trải nghiệm 'ước gì biết sớm' / bóc sự thật ngắn",
        "guide": (
            "Đi từ góc nhìn người đã va phải hoặc vừa mới nhận ra 1 điều hay ho/cần né từ tin gốc (120-260 ký tự). "
            "Gạch tối đa 2 ý thật ngắn hoặc viết 2 đoạn 1-2 câu, giọng như nhắc bạn thân, có chi tiết cụ thể (giá tiền, thời gian, lỗi hay gặp)."
        ),
    },
]

# Các mẫu văn thật (đã bỏ emoji) học từ 213 bài Threads VN tương tác cao để neo văn phong cho Gemini
REAL_THREADS_STYLE_FEWSHOTS = """
MẪU VĂN THẬT TRÊN THREADS VIỆT NAM (học nhịp câu, độ ngắn và cách nói, KHÔNG copy nội dung):
- Mẫu 1 (công sở, 6.4K likes):
  Ủa, nghỉ phép năm là quyền lợi của nhân viên mà sao mỗi lần xin nghỉ lại phải nghĩ ra một lý do đủ thuyết phục vậy :))
- Mẫu 2 (đời sống, 2.6K likes):
  có một cái văn hoá công sở tui chưa hiểu lắm là sao người nghỉ việc lại phải khao cả phòng
  cuối tháng này last day, mấy chị đã gửi menu trà sữa rồi trong khi tháng sau chính thức hết lương, cứu với
- Mẫu 3 (bắt trend ngắn, 558 replies):
  Mùng 1/1 người ta chúc nhau năm mới vui vẻ
  Kế toán chúc nhà cung cấp nhớ cập nhật VAT từ 8% lên 10%, đừng bắt nhau điều chỉnh hóa đơn đầu năm =))
- Mẫu 4 (nhận xét dịch vụ kèm chê nhẹ, 1.4K likes):
  Ra nhà in thì 350đ tờ A4, giá bên này mắc hơn chút nhưng bù lại gửi file online họ in xong giao tận nơi đỡ mất công chạy đi chạy lại
- Mẫu 5 (hỏi cộng đồng thật):
  mọi người từng mua món đồ nào dưới 500k mà dùng xong thấy đỡ cực hẳn ra, tiếc vì không chịu mua sớm hơn không
- Mẫu 6 (reply gắn link kiểu người thật, KHÔNG mùi seeding):
  tiện ai hay đi làm xa cần sạc dự phòng thì đợt rồi tui múc con GOOJODOQ 20.000mAh này săn mã còn 149k, sạc nhanh ổn mỗi tội cầm hơi nặng tay xíu, link shop Mall đây nha https://s.shopee.vn/...
"""

ANTI_AI_SLOP_RULES = """
QUY TẮC CHỐNG VĂN MẪU AI (BẮT BUỘC TUÂN THỦ):
1. ĐỘ DÀI CHUẨN NGƯỜI THẬT: threads_main_post lý tưởng chỉ từ **70 đến 220 ký tự** (tối đa tuyệt đối 280 ký tự — chỉ 1 đến 3 câu ngắn). Viết càng dài càng lộ mùi AI.
2. CẤM TUYỆT ĐỐI CÁC TỪ/CỤM TỪ VĂN MẪU AI SAU:
   "tâm lý người trẻ", "xu hướng hiện nay", "nhiều người trẻ hiện nay", "trải nghiệm thực tế", "người tiêu dùng tỉnh táo",
   "tiêu dùng thông minh", "cân bằng cuộc sống", "góc nhìn đa chiều", "đáng chú ý", "tối ưu hóa", "ngân sách cá nhân",
   "không chỉ... mà còn...", "tuy nhiên", "bên cạnh đó", "trong thời đại", "thực tế lại khác hẳn", "trên mạng nói / thực tế",
   "sản phẩm chất lượng", "ưu đãi hấp dẫn", "giá cực hời", "đáng đồng tiền bát gạo", "chân ái không thể bỏ qua".
3. CẤM KẾT BÀI GIÁO KHOA: KHÔNG ép đặt câu hỏi kiểu "Mọi người thấy sao?", "Bạn nghĩ sao về điều này?", "Còn bạn thì sao?", "Mọi người thường xử lý kiểu nào?" ở cuối bài. Nói xong ý là dừng ngay.
4. DẤU CÂU TỰ NHIÊN:
   - KHÔNG dùng dấu gạch ngang dài (—), dấu chấm phẩy (;), hay dấu hai chấm kiểu đề mục hành chính.
   - 90% bài Threads thật KHÔNG đặt dấu chấm (.) ở cuối câu cuối cùng; cứ kết bằng chữ trơn hoặc nhẹ nhàng 1 từ đệm (nhỉ, á, nha, chứ, cơ mà) hoặc '=))' / ':))' (tối đa 1 lần, không lạm dụng).
   - TUYỆT ĐỐI KHÔNG dùng bất kỳ emoji/icon Unicode nào.
5. REPLY GẮN LINK (threads_reply_post, 90-240 ký tự):
   - Viết như bạn tự bình luận bổ sung ngay dưới bài mình kiểu người thật chia sẻ kinh nghiệm mua/dùng đồ — KHÔNG mở đầu kiểu "Tiện nói chuyện chọn đồ đáng tiền, món này đang có giá ổn:".
   - Nói ngắn gọn 1-2 câu: tại sao thấy hợp với chuyện ở bài chính + giá thực trả (nếu có) + 1 điểm lấn cấn/lưu ý thật (kiểu "mỗi tội...", "cơ mà ai... thì khỏi mua") + Affiliate URL nguyên văn.
"""


def strip_emojis(text: str) -> str:
    """Remove all Unicode emojis/icons and AI-telltale em-dashes while keeping clean human punctuation."""
    cleaned = EMOJI_RE.sub("", text)
    cleaned = cleaned.replace("—", " - ").replace("–", "-")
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
    """Agent 2: Uses Gemini Helium + real VN Threads linguistic DNA to craft human-like posts."""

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
            f"Bạn là một người Việt trẻ bình thường (~24-27 tuổi) đang tự gõ bài trên tài khoản Threads cá nhân ({self.niche.brand.threads_handle}), KHÔNG phải copywriter hay AI.\n"
            f"Phong cách: {self.niche.persona.tone}\n"
            f"{REAL_THREADS_STYLE_FEWSHOTS}\n"
            f"{ANTI_AI_SLOP_RULES}\n"
            "YÊU CẦU KỸ THUẬT:\n"
            "1. Tuyệt đối không bịa giá, thông số, hay URL. Mọi URL phải giữ nguyên chính xác từ dữ liệu đầu vào.\n"
            "2. KHÔNG viết kiểu tóm tắt tin báo, KHÔNG nhắc Telegram hay kênh khác.\n"
            f"3. threads_main_post (70-220 ký tự, tối đa 280 ký tự — áp dụng [{angle['name']}]):\n"
            f"   - Cách triển khai: {angle['guide']}\n"
            "   - TUYỆT ĐỐI CẤM nhắc deal/sản phẩm/link hay bất kỳ câu nào dạng 'mình để ... ở bên dưới', 'link dưới bình luận', 'xem dưới comment'.\n"
            "   - TUYỆT ĐỐI KHÔNG chứa http/https.\n"
            "4. threads_reply_post (90-240 ký tự, tối đa 300 ký tự):\n"
            "   - Từ KHO DEAL, chọn đúng 1 món KHỚP NGỮ CẢNH NHẤT với bài chính.\n"
            "   - Viết cực tự nhiên như tự comment bổ sung (nêu giá thật nếu có + 1 nhược điểm/lưu ý nhỏ thật lòng + Affiliate URL nguyên văn)."
        )

        prompt = (
            f"Ngày: {date_label}\n{topic_note}\n"
            f"=== GỢI Ý CHỦ ĐỀ TỪ TIN TỨC HÔM NAY (chỉ lấy 1 ý hay nhất để chém tự nhiên, đừng tóm tắt báo) ===\n{news_block or '(Không có tin mới)'}\n\n"
            f"=== KHO DEAL ĐA NỀN TẢNG (chọn 1 món khớp mạch chuyện nhất) ===\n{deals_block or '(Không có deal)'}\n\n"
            "Hãy tạo ContentPack theo đúng JSON schema."
        )

        return self.llm.generate_structured(
            tier="smart",
            system_instruction=system_instruction,
            prompt=prompt,
            response_model=ContentPack,
            temperature=0.72,
        )

    def regenerate_threads_only(
        self,
        *,
        existing_pack: ContentPack,
        deals: list[DealItem],
        angle_index: int | None = None,
    ) -> tuple[str, str]:
        """Rewrite a shorter, more human VN Threads post using a rotating real-Threads formula."""
        angle = pick_threads_angle(angle_index)
        news_context = "\n".join(
            f"- {item.title}: {item.summary}"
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
            f"Bạn là người Việt trẻ (~25 tuổi) đang tự gõ bài trên Threads ({self.niche.brand.threads_handle}), KHÔNG phải AI hay nhà báo.\n"
            f"{REAL_THREADS_STYLE_FEWSHOTS}\n"
            f"{ANTI_AI_SLOP_RULES}\n"
            f"KIỂU VIẾT LẦN NÀY — [{angle['name']}]:\n{angle['guide']}\n\n"
            "YÊU CẦU:\n"
            "1. threads_main_post (70-220 ký tự, tối đa 280 ký tự): viết khác hẳn bản cũ, đời và ngắn hơn bản cũ rõ rệt, 0 icon, 0 link, 0 câu 'mình để bên dưới'.\n"
            "2. threads_reply_post (90-240 ký tự): tự bình luận ngắn gọn tự nhiên sang 1 deal khớp nhất, giữ nguyên giá thật + 1 lưu ý/điểm trừ nhỏ + Affiliate URL nguyên văn."
        )
        prompt = (
            f"Bản cũ (đang hơi dài/mùi AI, hãy viết lại ngắn và giống người thật gõ tay hơn hẳn):\n{existing_pack.threads_main_post}\n\n"
            f"Chủ đề gốc:\n{news_context or existing_pack.post_title}\n\n"
            f"Deal có sẵn:\n{deals_context}"
        )

        rewritten = self.llm.generate_structured(
            tier="smart",
            system_instruction=system_instruction,
            prompt=prompt,
            response_model=ThreadsRewritePack,
            temperature=0.82,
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
        stories = [
            SourceStory(
                title=n.title,
                url=n.url,
                summary=n.summary or f"Ghi nhận từ {n.source}.",
                angle_note=n.why_selected or f"Chủ đề {n.category} từ {n.source}.",
            )
            for n in news_items
        ]
        spotlights = [
            DealSpotlight(
                product_id=d.product_id,
                title=d.title,
                sale_price_display=d.sale_price_display or "Xem ưu đãi",
                original_price_display=d.original_price_display,
                discount_pct=d.discount_pct,
                review_note=(
                    " - ".join(d.highlights[:2])
                    if d.highlights
                    else d.voucher_note or f"Tại {d.shop_name or d.source}."
                ),
                affiliate_url=d.affiliate_url,
            )
            for d in deals[:2]
        ]

        lead_story = news_items[0] if news_items else None
        lead_title = lead_story.title if lead_story else f"Chuyện hôm nay {date_label}"
        topic_tag = lead_story.category if lead_story else "Đời sống"
        lead_deal = spotlights[0] if spotlights else None

        threads_main = (
            f"nay đọc vụ {_truncate_clean(lead_title, 110).lower()} mà thấy quen ngang\n"
            "nhiều lúc ngoài đời toàn mấy chuyện nhỏ xíu vậy mà tốn bao nhiêu sức"
        )

        if lead_deal:
            price_txt = f" tầm {lead_deal.sale_price_display}" if lead_deal.sale_price_display else ""
            threads_reply = (
                f"tiện ai đang kiếm {_truncate_clean(lead_deal.title, 70)} thì chỗ này đang để{price_txt}, "
                f"xem kỹ phân loại trước khi bấm nha {lead_deal.affiliate_url}"
            )
        else:
            threads_reply = "ai gặp cảnh giống vậy kể nghe chơi với"

        return ContentPack(
            topic_tag=topic_tag,
            post_title=_truncate_clean(lead_title, 115),
            source_stories=stories,
            deal_spotlights=spotlights,
            threads_main_post=threads_main,
            threads_reply_post=threads_reply,
        )

    def enforce_guardrails(
        self,
        pack: ContentPack,
        *,
        news_items: list[NewsItem],
        deals: list[DealItem],
    ) -> ContentPack:
        """Prevent hallucinated prices/links, strip emojis/em-dashes & comment-bait, protect organic reach."""
        deal_map = {d.product_id: d for d in deals}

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

        valid_news_urls = {n.url for n in news_items}
        for idx, st in enumerate(pack.source_stories):
            if valid_news_urls and st.url not in valid_news_urls and idx < len(news_items):
                st.url = news_items[idx].url
            st.title = strip_emojis(st.title)
            st.summary = strip_emojis(st.summary)
            st.angle_note = strip_emojis(st.angle_note)

        # Strip emojis, em-dashes, external URLs & comment-bait lines from Threads main post
        cleaned_main = strip_emojis(THREADS_BAIT_LINE_RE.sub("", pack.threads_main_post))
        if self.niche.publishing.threads_link_in_reply:
            cleaned_main = URL_RE.sub("", cleaned_main)
        cleaned_main = re.sub(r"[ \t]{2,}", " ", cleaned_main)
        cleaned_main = re.sub(r"\n{3,}", "\n\n", cleaned_main).strip()
        pack.threads_main_post = _truncate_clean(cleaned_main, 495)

        # Strip emojis & guarantee at least one verified deal affiliate link appears verbatim in Threads reply
        reply = strip_emojis(pack.threads_reply_post)
        if deals and not any(d.affiliate_url in reply for d in deals):
            lead = verified_spotlights[0] if verified_spotlights else deals[0]
            suffix = f"\n{lead.affiliate_url}"
            reply = _truncate_clean(reply, 495 - len(suffix)) + suffix
        pack.threads_reply_post = _truncate_clean(reply, 495)

        pack.topic_tag = strip_emojis(pack.topic_tag) or "Đời sống"
        pack.post_title = _truncate_clean(strip_emojis(pack.post_title), 130)
        return pack


def _truncate_clean(text: str, max_len: int) -> str:
    text = text.strip()
    if len(text) <= max_len:
        return text
    clipped = text[: max_len - 1]
    if " " in clipped:
        clipped = clipped.rsplit(" ", 1)[0]
    return clipped.rstrip(" ,.;:-") + "…"
