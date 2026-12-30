import "jsr:@supabase/functions-js/edge-runtime.d.ts";

// 24/7 Cloud Telegram Control Bot for Nhịp Trẻ Threads Affiliate Engine (v0.5.0)
// Deployed with verify_jwt = false; authenticated via Telegram X-Telegram-Bot-Api-Secret-Token + TELEGRAM_ADMIN_CHAT_ID.

interface RuntimeConfig {
  telegram_bot_token: string;
  telegram_admin_chat_id: string;
  telegram_webhook_secret: string;
  gemini_api_key: string;
  threads_user_id: string;
  threads_access_token: string;
  threads_token_expires_at: string;
}

interface DealItem {
  product_id: string;
  source: string;
  title: string;
  sale_price: number;
  original_price: number;
  discount_pct: number;
  shop_name: string;
  voucher_note: string;
  affiliate_url: string;
  score?: number;
}

interface NewsItem {
  item_id: string;
  title: string;
  url: string;
  source: string;
  category: string;
  summary: string;
  score: number;
  why_selected: string;
}

interface ContentPack {
  topic_tag: string;
  post_title: string;
  source_stories: Array<{ title: string; url: string; summary: string; angle_note: string }>;
  deal_spotlights: Array<{
    product_id: string;
    title: string;
    sale_price_display: string;
    original_price_display: string;
    discount_pct: number;
    review_note: string;
    affiliate_url: string;
  }>;
  threads_main_post: string;
  threads_reply_post: string;
}

interface DraftRow {
  id: number;
  run_date: string;
  status: string;
  content_json: ContentPack;
  news_ids_json: string[];
  deal_ids_json: string[];
  admin_message_id: number | null;
  published_targets_json: string[];
  created_at: string;
}

interface BotState {
  pending_edit?: { draft_id: number; field: "threads_main_post" | "threads_reply_post" } | null;
  awaiting_deal_link?: boolean;
  pending_deal?: DealItem | null;
  pending_deal_edit_field?: "title" | "sale_price" | "voucher_note" | null;
  rewrite_counter?: number;
}

const TOPIC_LABELS: Record<string, string> = {
  "gioi-tre": "Giới trẻ / Trend",
  "doi-song": "Đời sống / Tiêu dùng",
  "cong-so": "Công sở / Kỹ năng",
  "du-lich": "Du lịch / Ăn chơi",
  "giai-tri": "Giải trí / Phim nhạc",
  "cong-nghe": "Công nghệ / AI",
};

const RSS_FEEDS = [
  { name: "Kenh14", url: "https://kenh14.vn/rss/home.rss", category: "gioi-tre", weight: 1.4 },
  { name: "VnExpress Đời sống", url: "https://vnexpress.net/rss/doi-song.rss", category: "doi-song", weight: 1.3 },
  { name: "Tuổi Trẻ Nhịp sống trẻ", url: "https://tuoitre.vn/rss/nhip-song-tre.rss", category: "cong-so", weight: 1.25 },
  { name: "VnExpress Du lịch", url: "https://vnexpress.net/rss/du-lich.rss", category: "du-lich", weight: 1.2 },
  { name: "VnExpress Giải trí", url: "https://vnexpress.net/rss/giai-tri.rss", category: "giai-tri", weight: 1.15 },
  { name: "VnExpress Công nghệ", url: "https://vnexpress.net/rss/khoa-hoc-cong-nghe.rss", category: "cong-nghe", weight: 1.2 },
];

const KEYWORDS_BOOST = [
  "gen z", "công sở", "đi làm", "lương", "thưởng", "ai", "lừa đảo", "chi tiêu",
  "tiết kiệm", "mua sắm", "du lịch", "phim", "nhạc", "concert", "ăn uống",
  "học", "tiếng anh", "điện thoại", "laptop", "bàn phím", "sức khỏe", "khởi nghiệp",
];

const TOPIC_DEAL_KEYWORDS: Record<string, string[]> = {
  "du-lich": ["du lịch", "klook", "trip", "vé máy bay", "khách sạn", "sim", "esim", "sạc dự phòng", "balo", "bình giữ nhiệt"],
  "cong-so": ["excel", "power bi", "gitiho", "elsa", "tiếng anh", "bàn phím", "chuột", "công sở", "văn phòng", "kỹ năng", "khóa học", "khăn giấy"],
  "cong-nghe": ["cellphones", "sạc", "bàn phím", "chuột", "tai nghe", "cáp", "điện thoại", "laptop", "ai", "elsa", "gitiho"],
  "doi-song": ["khăn giấy", "gia dụng", "tiện ích", "bình giữ nhiệt", "sạc dự phòng", "topgia", "top gia"],
  "gioi-tre": ["tai nghe", "sạc dự phòng", "bàn phím", "klook", "elsa", "khăn giấy", "tiktok"],
  "giai-tri": ["klook", "vé", "tai nghe", "sạc dự phòng", "trip", "khăn giấy"],
};

const THREADS_VIRAL_ANGLES = [
  {
    name: "Kiểu 1: Thắc mắc cộc lốc kiểu 'Ủa...' / 'Có một chuyện chưa hiểu lắm...'",
    guide: "Nhảy thẳng vào 1 chuyện vô lý hoặc trớ trêu từ tin gốc. Viết cực gọn 1-2 câu (70-180 ký tự), giọng như đang hỏi thiệt bạn bè ('Ủa...', 'có một chuyện mình chưa hiểu lắm là...'). Không rào trước đón sau, bỏ dấu chấm cuối hoặc chốt nhẹ bằng ':))' hay 'nhỉ'.",
  },
  {
    name: "Kiểu 2: Kể 1 cảnh nhỏ đời thường 2-3 dòng cụt, nói xong là dừng",
    guide: "Chuyển ý từ tin gốc thành 1 tình huống cá nhân rất cụ thể (gắn con số, thời điểm, chi tiết đời thật). Viết 2-3 dòng ngắn, mỗi dòng 1 ý cụt như gõ vội trên điện thoại (80-200 ký tự). Nói xong ý là DỪNG NGAY — cấm kết kiểu 'Mọi người thấy sao?'.",
  },
  {
    name: "Kiểu 3: Than nhẹ / cảm thán tự nhiên kiểu nhắn tin",
    guide: "Bắt đúng cảm xúc thật khi đọc tin gốc (ngán, bất ngờ, buồn cười, thấy mình trong đó). Có thể viết thường chữ đầu, xưng 'mình'/'tui', chêm 1-2 từ đệm tự nhiên ('kiểu', 'cơ mà', 'thật sự', 'á', 'chứ'). Độ dài 90-210 ký tự, không chấm câu cứng ở cuối.",
  },
  {
    name: "Kiểu 4: Hỏi kinh nghiệm thật / Nhờ cộng đồng Threads",
    guide: "Đặt 1 câu hỏi rất đời, rất cụ thể liên quan tới chuyện trong tin. Nêu hoàn cảnh bản thân trước rồi mới hỏi nhẹ ('mng cho mình hỏi thật...', 'ai từng gặp cảnh này chưa...'). Độ dài 100-220 ký tự.",
  },
  {
    name: "Kiểu 5: Nhận xét thẳng tưng 1-2 câu sắc gọn",
    guide: "Tóm đúng 1 sự thật gai góc hoặc nghịch lý từ tin gốc bằng 1-2 câu nói thẳng không vòng vo (70-170 ký tự). Không giảng đạo, không tổng kết, không cấu trúc 'A thì... còn B thì...'.",
  },
  {
    name: "Kiểu 6: Kể trải nghiệm 'ước gì biết sớm' / bóc sự thật ngắn",
    guide: "Đi từ góc nhìn người đã va phải hoặc vừa nhận ra 1 điều hay ho/cần né từ tin gốc (120-260 ký tự), giọng như nhắc bạn thân, có chi tiết cụ thể (giá tiền, thời gian, lỗi hay gặp).",
  },
];

const REAL_THREADS_FEWSHOTS =
  "MẪU VĂN THẬT TRÊN THREADS VN (học nhịp câu ngắn & đời, KHÔNG copy nội dung):\n" +
  "- Ủa, nghỉ phép năm là quyền lợi của nhân viên mà sao mỗi lần xin nghỉ lại phải nghĩ ra một lý do đủ thuyết phục vậy :))\n" +
  "- có một cái văn hoá công sở tui chưa hiểu lắm là sao người nghỉ việc lại phải khao cả phòng\n" +
  "  cuối tháng này last day, mấy chị đã gửi menu trà sữa rồi trong khi tháng sau chính thức hết lương, cứu với\n" +
  "- Mùng 1/1 người ta chúc nhau năm mới vui vẻ\n" +
  "  Kế toán chúc nhà cung cấp nhớ cập nhật VAT từ 8% lên 10%, đừng bắt nhau điều chỉnh hóa đơn đầu năm =))\n" +
  "- mọi người từng mua món đồ nào dưới 500k mà dùng xong thấy đỡ cực hẳn ra, tiếc vì không chịu mua sớm hơn không\n" +
  "- (Reply gắn link kiểu người thật): tiện ai hay đi làm xa cần sạc dự phòng thì đợt rồi tui múc con GOOJODOQ 20.000mAh này săn mã còn 149k, sạc nhanh ổn mỗi tội cầm hơi nặng tay xíu, link shop Mall đây nha https://s.shopee.vn/...\n";

const ANTI_AI_SLOP_RULES =
  "QUY TẮC CHỐNG VĂN MẪU AI:\n" +
  "1. ĐỘ DÀI CHUẨN NGƯỜI THẬT: threads_main_post chỉ **70-220 ký tự** (tối đa 280 ký tự, 1-3 câu ngắn). Càng dài càng lộ mùi AI.\n" +
  "2. CẤM TUYỆT ĐỐI TỪ NGỮ AI: 'tâm lý người trẻ', 'xu hướng hiện nay', 'nhiều người trẻ hiện nay', 'trải nghiệm thực tế', 'người tiêu dùng tỉnh táo', 'cân bằng cuộc sống', 'góc nhìn đa chiều', 'đáng chú ý', 'tối ưu hóa', 'ngân sách cá nhân', 'không chỉ... mà còn...', 'tuy nhiên', 'bên cạnh đó', 'trên mạng nói / thực tế', 'sản phẩm chất lượng', 'ưu đãi hấp dẫn', 'giá cực hời'.\n" +
  "3. CẤM KẾT BÀI GIÁO KHOA: KHÔNG ép hỏi 'Mọi người thấy sao?', 'Bạn nghĩ sao?', 'Còn bạn thì sao?'. Nói xong ý là dừng ngay.\n" +
  "4. DẤU CÂU TỰ NHIÊN: KHÔNG dùng gạch ngang dài (—), chấm phẩy (;). 90% bài thật KHÔNG chấm câu cuối bài. TUYỆT ĐỐI 0 emoji/icon Unicode.\n" +
  "5. REPLY GẮN LINK (90-240 ký tự): viết như tự comment bổ sung thật lòng (1-2 câu + giá thật nếu có + 1 điểm lấn cấn nhỏ kiểu 'mỗi tội...'/'cơ mà...' + Affiliate URL nguyên văn).\n";

const EDITABLE_FIELDS = {
  threads_main_post: {
    label: "Threads Main (bài chính)",
    max_len: 500,
    hint: "Tối đa 500 ký tự. Không link, không icon, không câu 'mình để bên dưới'.",
  },
  threads_reply_post: {
    label: "Threads Reply (bình luận gắn link)",
    max_len: 500,
    hint: "Tối đa 500 ký tự. Chuyển mạch tự nhiên sang deal + link affiliate.",
  },
};

const DEAL_EDIT_FIELDS: Record<string, string> = {
  title: "Tên sản phẩm",
  sale_price: "Giá bán (VNĐ, chỉ nhập số — VD: 399000)",
  voucher_note: "Ghi chú ưu đãi / điểm trừ",
};

const URL_RE = /https?:\/\/\S+/gi;
const EMOJI_RE = /[\u{1F1E0}-\u{1F1FF}\u{1F300}-\u{1F5FF}\u{1F600}-\u{1F64F}\u{1F680}-\u{1F6FF}\u{1F700}-\u{1FAFF}\u2300-\u23FF\u2600-\u27BF\u2B00-\u2BFF\uFE0E\uFE0F\u200D]+/gu;
const BAIT_LINE_RE = /(?:mình|em|tôi|ad)\s+(?:để|ghim|gắn|đặt)[^\n]*(?:bên dưới|dưới bình luận|dưới comment|phần bình luận)[^\n]*|link[^\n]*(?:bên dưới|dưới bình luận|dưới comment|phần bình luận)[^\n]*/gi;

// ---------------- Utilities ----------------

function getSupabaseCreds(): { url: string; key: string; isSecret: boolean } {
  const url = (Deno.env.get("SUPABASE_URL") ?? "").replace(/\/+$/, "");
  let key = "";
  const secretKeysRaw = Deno.env.get("SUPABASE_SECRET_KEYS");
  if (secretKeysRaw) {
    try {
      const parsed = JSON.parse(secretKeysRaw);
      key = String(parsed?.default ?? "");
    } catch {
      // ignore
    }
  }
  if (!key) key = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ?? "";
  return { url, key, isSecret: key.startsWith("sb_") };
}

async function sbReq(
  method: string,
  table: string,
  opts: { params?: Record<string, string>; body?: unknown; prefer?: string } = {},
): Promise<Response> {
  const { url, key, isSecret } = getSupabaseCreds();
  const q = opts.params ? "?" + new URLSearchParams(opts.params).toString() : "";
  const headers: Record<string, string> = {
    apikey: key,
    "Content-Type": "application/json",
  };
  if (!isSecret) headers["Authorization"] = `Bearer ${key}`;
  if (opts.prefer) headers["Prefer"] = opts.prefer;

  const resp = await fetch(`${url}/rest/v1/${table}${q}`, {
    method,
    headers,
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
  });
  if (!resp.ok) {
    const txt = await resp.text();
    throw new Error(`Supabase ${method} ${table} HTTP ${resp.status}: ${txt.slice(0, 220)}`);
  }
  return resp;
}

async function sbCount(table: string, filters: Record<string, string> = {}): Promise<number> {
  const resp = await sbReq("HEAD", table, {
    params: { select: "*", ...filters },
    prefer: "count=exact",
  });
  const cr = resp.headers.get("content-range") ?? "";
  const total = cr.split("/").pop() ?? "0";
  return /^\d+$/.test(total) ? Number(total) : 0;
}

async function loadRuntimeConfig(): Promise<RuntimeConfig> {
  const resp = await sbReq("GET", "runtime_config", { params: { select: "key,value,expires_at" } });
  const rows = (await resp.json()) as Array<{ key: string; value: string; expires_at: string | null }>;
  const map: Record<string, { value: string; expires_at: string | null }> = {};
  for (const r of rows) map[r.key] = { value: r.value, expires_at: r.expires_at };
  return {
    telegram_bot_token: map["telegram_bot_token"]?.value ?? Deno.env.get("TELEGRAM_BOT_TOKEN") ?? "",
    telegram_admin_chat_id: map["telegram_admin_chat_id"]?.value ?? Deno.env.get("TELEGRAM_ADMIN_CHAT_ID") ?? "",
    telegram_webhook_secret: map["telegram_webhook_secret"]?.value ?? Deno.env.get("TELEGRAM_WEBHOOK_SECRET") ?? "",
    gemini_api_key: map["gemini_api_key"]?.value ?? Deno.env.get("GEMINI_API_KEY") ?? "",
    threads_user_id: map["threads_user_id"]?.value ?? Deno.env.get("THREADS_USER_ID") ?? "",
    threads_access_token: map["threads_access_token"]?.value ?? Deno.env.get("THREADS_ACCESS_TOKEN") ?? "",
    threads_token_expires_at: map["threads_access_token"]?.expires_at ?? "",
  };
}

async function loadBotState(chatId: string): Promise<BotState> {
  const resp = await sbReq("GET", "bot_state", {
    params: { select: "state_json", chat_id: `eq.${chatId}`, limit: "1" },
  });
  const rows = (await resp.json()) as Array<{ state_json: BotState }>;
  return rows[0]?.state_json ?? {};
}

async function saveBotState(chatId: string, state: BotState): Promise<void> {
  await sbReq("POST", "bot_state", {
    params: { on_conflict: "chat_id" },
    body: { chat_id: chatId, state_json: state, updated_at: new Date().toISOString() },
    prefer: "resolution=merge-duplicates,return=minimal",
  });
}

function escapeHtml(s: string): string {
  return (s ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function unescapeHtml(s: string): string {
  return (s ?? "")
    .replace(/<!\[CDATA\[([\s\S]*?)\]\]>/g, "$1")
    .replaceAll("&amp;", "&")
    .replaceAll("&lt;", "<")
    .replaceAll("&gt;", ">")
    .replaceAll("&quot;", '"')
    .replaceAll("&#39;", "'")
    .replaceAll("&apos;", "'")
    .replace(/&#(\d+);/g, (_, n) => String.fromCharCode(Number(n)))
    .replace(/&#x([0-9a-f]+);/gi, (_, h) => String.fromCharCode(parseInt(h, 16)));
}

function stripEmojis(text: string): string {
  return (text ?? "")
    .replace(EMOJI_RE, "")
    .replaceAll("—", " - ")
    .replaceAll("–", "-")
    .replace(/[ \t]{2,}/g, " ")
    .replace(/^[ \t]+/gm, "")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

function truncateClean(text: string, maxLen: number): string {
  const s = (text ?? "").trim();
  if (s.length <= maxLen) return s;
  let clipped = s.slice(0, maxLen - 1);
  if (clipped.includes(" ")) clipped = clipped.slice(0, clipped.lastIndexOf(" "));
  return clipped.replace(/[ ,.;:-]+$/, "") + "…";
}

function formatVnd(amount: number): string {
  if (!amount || amount <= 0) return "";
  return Math.round(amount).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ".") + "đ";
}

function parseVndDisplay(display: string): number {
  const digits = (display ?? "").replace(/[^\d]/g, "");
  return digits ? Number(digits) : 0;
}

function normalizeUrl(raw: string): string {
  try {
    const u = new URL(raw.trim());
    const kept = [...u.searchParams.entries()].filter(([k]) => {
      const kl = k.toLowerCase();
      return !kl.startsWith("utm_") && kl !== "fbclid" && kl !== "gclid" && kl !== "ref";
    });
    u.search = kept.length ? "?" + new URLSearchParams(kept).toString() : "";
    u.hash = "";
    u.pathname = u.pathname.replace(/\/+$/, "") || "/";
    return u.toString();
  } catch {
    return raw.trim();
  }
}

async function makeItemId(url: string): Promise<string> {
  const data = new TextEncoder().encode(normalizeUrl(url));
  const hash = await crypto.subtle.digest("SHA-256", data);
  return [...new Uint8Array(hash)].map((b) => b.toString(16).padStart(2, "0")).join("").slice(0, 16);
}

function detectPlatform(url: string): [string, string] {
  try {
    const host = new URL(url.trim()).hostname.toLowerCase();
    if (host.includes("tiktok.com")) return ["curated_tiktokshop", "TikTok Shop"];
    if (host.includes("shopee.vn")) return ["curated_shopee", "Shopee"];
    if (host.includes("lazada.vn")) return ["curated_lazada", "Lazada"];
    if (host.includes("tiki.vn")) return ["curated_tiki", "Tiki"];
    if (host.includes("isclix.com") || host.includes("shorten.asia") || host.includes("accesstrade")) {
      return ["curated_accesstrade", "AccessTrade"];
    }
    return ["curated_direct", host.replace(/^www\./, "") || "Web"];
  } catch {
    return ["curated_direct", "Web"];
  }
}

function todayVnLabels(): { runDate: string; dateLabel: string; dayOfYear: number } {
  const vnNow = new Date(Date.now() + 7 * 3600 * 1000);
  const y = vnNow.getUTCFullYear();
  const m = String(vnNow.getUTCMonth() + 1).padStart(2, "0");
  const d = String(vnNow.getUTCDate()).padStart(2, "0");
  const start = Date.UTC(y, 0, 0);
  const dayOfYear = Math.floor((vnNow.getTime() - start) / 86400000);
  return { runDate: `${y}-${m}-${d}`, dateLabel: `${d}/${m}/${y}`, dayOfYear };
}

// ---------------- Telegram API ----------------

async function tgCall(cfg: RuntimeConfig, method: string, body: Record<string, unknown>): Promise<Record<string, unknown>> {
  const resp = await fetch(`https://api.telegram.org/bot${cfg.telegram_bot_token}/${method}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = (await resp.json()) as Record<string, unknown>;
  if (!resp.ok || data.ok === false) {
    console.warn(`Telegram ${method} error:`, data);
  }
  return data;
}

async function sendAdminText(cfg: RuntimeConfig, htmlText: string, replyMarkup?: unknown): Promise<number | null> {
  const payload: Record<string, unknown> = {
    chat_id: cfg.telegram_admin_chat_id,
    text: htmlText.slice(0, 4096),
    parse_mode: "HTML",
    disable_web_page_preview: true,
  };
  if (replyMarkup) payload.reply_markup = replyMarkup;
  const res = await tgCall(cfg, "sendMessage", payload);
  const result = res.result as { message_id?: number } | undefined;
  return result?.message_id ?? null;
}

async function answerCb(cfg: RuntimeConfig, cbId: string, text: string): Promise<void> {
  await tgCall(cfg, "answerCallbackQuery", { callback_query_id: cbId, text: text.slice(0, 190) });
}

function mainMenuKeyboard() {
  return {
    inline_keyboard: [
      [
        { text: "Tạo bài Threads tự động", callback_data: "cmd:run" },
        { text: "Bản nháp mới nhất", callback_data: "cmd:latest" },
      ],
      [
        { text: "Chủ đề: Giới trẻ", callback_data: "runtopic:gioi-tre" },
        { text: "Chủ đề: Đời sống", callback_data: "runtopic:doi-song" },
      ],
      [
        { text: "Chủ đề: Công sở", callback_data: "runtopic:cong-so" },
        { text: "Chủ đề: Du lịch", callback_data: "runtopic:du-lich" },
      ],
      [
        { text: "Chủ đề: Giải trí", callback_data: "runtopic:giai-tri" },
        { text: "Chủ đề: Công nghệ", callback_data: "runtopic:cong-nghe" },
      ],
      [
        { text: "Thêm link Deal tự động", callback_data: "cmd:adddeal" },
        { text: "Kho Deal đang bật", callback_data: "cmd:deals" },
      ],
      [
        { text: "Chỉnh sửa thủ công", callback_data: "cmd:edit" },
        { text: "Thống kê hệ thống", callback_data: "cmd:stats" },
      ],
    ],
  };
}

function approvalKeyboard(draftId: number) {
  return {
    inline_keyboard: [
      [
        { text: "Đăng Threads + Reply", callback_data: `pub:threads:${draftId}` },
        { text: "Đăng bài sạch (0 link)", callback_data: `pub:threads_clean:${draftId}` },
      ],
      [
        { text: "Viết lại góc khác", callback_data: `regen_threads:${draftId}` },
        { text: "Bỏ qua", callback_data: `reject:${draftId}` },
      ],
      [
        { text: "Sửa Threads Main", callback_data: `edit:threads_main_post:${draftId}` },
        { text: "Sửa Threads Reply", callback_data: `edit:threads_reply_post:${draftId}` },
      ],
      [
        { text: "Menu chính", callback_data: "cmd:menu" },
      ],
    ],
  };
}

function editMenuKeyboard(draftId: number) {
  return {
    inline_keyboard: [
      [
        { text: "Sửa Threads Main", callback_data: `edit:threads_main_post:${draftId}` },
        { text: "Sửa Threads Reply", callback_data: `edit:threads_reply_post:${draftId}` },
      ],
      [{ text: "Quay lại duyệt đăng", callback_data: `back:${draftId}` }],
    ],
  };
}

function dealPreviewKeyboard() {
  return {
    inline_keyboard: [
      [
        { text: "Lưu vào kho Deal", callback_data: "deal_save" },
        { text: "Hủy", callback_data: "deal_cancel" },
      ],
      [
        { text: "Sửa tên", callback_data: "deal_edit:title" },
        { text: "Sửa giá", callback_data: "deal_edit:sale_price" },
        { text: "Sửa ghi chú", callback_data: "deal_edit:voucher_note" },
      ],
    ],
  };
}

async function sendMainMenu(cfg: RuntimeConfig): Promise<void> {
  await sendAdminText(
    cfg,
    "<b>BẢNG ĐIỀU KHIỂN THREADS AFFILIATE (CLOUD 24/7)</b>\n\n" +
      "Chọn chủ đề tạo bài nhanh bên dưới hoặc dùng nút <b>Menu (/)</b> góc trái:\n" +
      "- <code>/run</code> — Tự chọn trend hot nhất hôm nay để viết bài Threads\n" +
      "- <code>/run du-lich</code> (hoặc <code>gioi-tre</code>, <code>doi-song</code>, <code>cong-so</code>, <code>giai-tri</code>, <code>cong-nghe</code>)\n" +
      "- <code>/latest</code> — Xem bản nháp mới nhất để duyệt đăng lên Threads\n" +
      "- <code>/adddeal &lt;link&gt;</code> — Dán link bất kỳ để tự trích tên, giá &amp; ghi chú\n" +
      "- <code>/deals</code> / <code>/deldeal &lt;ID&gt;</code> — Quản lý kho deal đa nền tảng\n" +
      "- <code>/edit</code> — Sửa thủ công Threads Main / Reply\n" +
      "- <code>/stats</code> — Thống kê hoạt động",
    mainMenuKeyboard(),
  );
}

async function sendDraftPreview(cfg: RuntimeConfig, draft: DraftRow): Promise<void> {
  const pack = draft.content_json;
  const mainPost = pack.threads_main_post ?? "";
  const replyPost = pack.threads_reply_post ?? "";
  const text =
    `<b>[THREADS DRAFT #${draft.id} | Chủ đề: ${escapeHtml(pack.topic_tag ?? "Đời sống")}]</b>\n\n` +
    `<b>Threads Main (${mainPost.length} ký tự):</b>\n${escapeHtml(mainPost)}\n\n` +
    `<b>Threads Reply (${replyPost.length} ký tự):</b>\n${escapeHtml(replyPost)}\n\n` +
    `<b>Chọn hành động bên dưới:</b>`;
  const mid = await sendAdminText(cfg, text, approvalKeyboard(draft.id));
  if (mid) {
    await sbReq("PATCH", "drafts", {
      params: { id: `eq.${draft.id}` },
      body: { admin_message_id: mid, updated_at: new Date().toISOString() },
      prefer: "return=minimal",
    });
  }
}

// ---------------- Gemini REST Client (with thinking & fallback) ----------------

async function geminiJson<T>(
  apiKey: string,
  opts: {
    systemInstruction: string;
    prompt: string;
    thinkingLevel: "HIGH" | "MEDIUM" | "LOW";
    temperature: number;
  },
): Promise<T> {
  if (!apiKey) throw new Error("Thiếu GEMINI_API_KEY trong runtime_config.");
  const candidates: Array<{ model: string; thinking: string }> = [
    { model: "gemini-4-helium", thinking: opts.thinkingLevel },
    { model: "gemini-3.5-flash", thinking: "" },
    { model: "gemini-3.5-flash-lite", thinking: "" },
  ];

  let lastErr = "Gemini call failed";
  for (const cand of candidates) {
    for (let attempt = 0; attempt < 2; attempt++) {
      try {
        const genConfig: Record<string, unknown> = {
          temperature: opts.temperature,
          responseMimeType: "application/json",
        };
        if (cand.thinking) {
          genConfig.thinkingConfig = { thinkingLevel: cand.thinking };
        }
        const resp = await fetch(
          `https://generativelanguage.googleapis.com/v1beta/models/${cand.model}:generateContent?key=${encodeURIComponent(apiKey)}`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              systemInstruction: { parts: [{ text: opts.systemInstruction }] },
              contents: [{ role: "user", parts: [{ text: opts.prompt }] }],
              generationConfig: genConfig,
            }),
          },
        );
        if (!resp.ok) {
          const errTxt = await resp.text();
          lastErr = `${cand.model} HTTP ${resp.status}: ${errTxt.slice(0, 180)}`;
          if ((resp.status === 503 || resp.status === 429) && attempt === 0) {
            await new Promise((r) => setTimeout(r, 2000));
            continue;
          }
          break;
        }
        const data = (await resp.json()) as {
          candidates?: Array<{ content?: { parts?: Array<{ text?: string; thought?: boolean }> } }>;
        };
        const parts = data.candidates?.[0]?.content?.parts ?? [];
        const raw = parts.filter((p) => !p.thought && p.text).map((p) => p.text).join("").trim();
        const cleaned = raw.replace(/^```(?:json)?\s*|\s*```$/gi, "").trim();
        try {
          return JSON.parse(cleaned) as T;
        } catch {
          const m = cleaned.match(/\{[\s\S]*\}/);
          if (!m) throw new Error("Gemini không trả về JSON hợp lệ.");
          return JSON.parse(m[0]) as T;
        }
      } catch (e) {
        lastErr = e instanceof Error ? e.message : String(e);
        if (attempt === 0 && (lastErr.includes("503") || lastErr.includes("429"))) {
          await new Promise((r) => setTimeout(r, 2000));
          continue;
        }
        break;
      }
    }
  }
  throw new Error(lastErr);
}

// ---------------- RSS Scout + Topic-Matched Deals + Editor ----------------

async function fetchRssFeed(feed: (typeof RSS_FEEDS)[number], maxItems = 6): Promise<NewsItem[]> {
  try {
    const resp = await fetch(feed.url, {
      headers: {
        "User-Agent": "NicheAffiliateEngine/0.4 (+https://github.com/Taiii2110/niche-affiliate-engine)",
        Accept: "application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
      },
    });
    if (!resp.ok) return [];
    const xml = await resp.text();
    const items: NewsItem[] = [];
    const cutoff = Date.now() - 48 * 3600 * 1000;
    const itemRegex = /<item\b[^>]*>([\s\S]*?)<\/item>/gi;
    let m: RegExpExecArray | null;
    while ((m = itemRegex.exec(xml)) !== null && items.length < maxItems) {
      const block = m[1];
      const getTag = (tag: string): string => {
        const tm = block.match(new RegExp(`<${tag}[^>]*>([\\s\\S]*?)<\\/${tag}>`, "i"));
        return tm ? unescapeHtml(tm[1]).replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim() : "";
      };
      const title = truncateClean(getTag("title"), 200);
      const link = getTag("link");
      if (!title || !link) continue;
      const pubRaw = getTag("pubDate");
      if (pubRaw) {
        const ts = Date.parse(pubRaw);
        if (!Number.isNaN(ts) && ts < cutoff) continue;
      }
      const summary = truncateClean(getTag("description"), 340);
      const cleanUrl = normalizeUrl(link);
      const itemId = await makeItemId(cleanUrl);
      const textLow = `${title} ${summary}`.toLowerCase();
      let score = feed.weight + (summary.length >= 80 ? 0.3 : 0);
      for (const kw of KEYWORDS_BOOST) {
        if (textLow.includes(kw)) score += 0.6;
      }
      items.push({
        item_id: itemId,
        title,
        url: cleanUrl,
        source: feed.name,
        category: feed.category,
        summary,
        score: Math.round(score * 1000) / 1000,
        why_selected: "",
      });
    }
    return items;
  } catch {
    return [];
  }
}

function enforceGuardrails(pack: ContentPack, news: NewsItem[], deals: DealItem[]): ContentPack {
  const dealMap = new Map(deals.map((d) => [d.product_id, d]));
  const verifiedSpotlights: ContentPack["deal_spotlights"] = [];

  for (let i = 0; i < (pack.deal_spotlights ?? []).length; i++) {
    const sp = pack.deal_spotlights[i];
    const matched = dealMap.get(sp.product_id) ?? deals[i];
    if (!matched) continue;
    verifiedSpotlights.push({
      product_id: matched.product_id,
      title: matched.title,
      sale_price_display: formatVnd(matched.sale_price) || sp.sale_price_display || "Xem ưu đãi",
      original_price_display: matched.original_price > matched.sale_price ? formatVnd(matched.original_price) : "",
      discount_pct: matched.discount_pct,
      review_note: stripEmojis(sp.review_note ?? ""),
      affiliate_url: matched.affiliate_url,
    });
  }
  if (!verifiedSpotlights.length && deals.length) {
    for (const d of deals.slice(0, 2)) {
      verifiedSpotlights.push({
        product_id: d.product_id,
        title: d.title,
        sale_price_display: formatVnd(d.sale_price) || "Xem ưu đãi",
        original_price_display: d.original_price > d.sale_price ? formatVnd(d.original_price) : "",
        discount_pct: d.discount_pct,
        review_note: stripEmojis(d.voucher_note || d.shop_name),
        affiliate_url: d.affiliate_url,
      });
    }
  }

  const validNewsUrls = new Set(news.map((n) => n.url));
  const stories = (pack.source_stories ?? []).map((st, idx) => ({
    title: stripEmojis(st.title ?? ""),
    url: validNewsUrls.size && !validNewsUrls.has(st.url) && news[idx] ? news[idx].url : st.url,
    summary: stripEmojis(st.summary ?? ""),
    angle_note: stripEmojis(st.angle_note ?? ""),
  }));

  let main = stripEmojis((pack.threads_main_post ?? "").replace(BAIT_LINE_RE, ""));
  main = main.replace(URL_RE, "").replace(/[ \t]{2,}/g, " ").replace(/\n{3,}/g, "\n\n").trim();
  main = truncateClean(main, 495);

  let reply = stripEmojis(pack.threads_reply_post ?? "");
  if (deals.length && !deals.some((d) => reply.includes(d.affiliate_url))) {
    const lead = verifiedSpotlights[0] ?? deals[0];
    const suffix = `\n${lead.affiliate_url}`;
    reply = truncateClean(reply, 495 - suffix.length) + suffix;
  }
  reply = truncateClean(reply, 495);

  return {
    topic_tag: stripEmojis(pack.topic_tag ?? "") || "Đời sống",
    post_title: truncateClean(stripEmojis(pack.post_title ?? ""), 130),
    source_stories: stories,
    deal_spotlights: verifiedSpotlights,
    threads_main_post: main,
    threads_reply_post: reply,
  };
}

async function generateCloudDraft(cfg: RuntimeConfig, topic: string | null): Promise<DraftRow> {
  const topicClean = (topic ?? "").trim().toLowerCase();
  const matchedFeeds = topicClean
    ? RSS_FEEDS.filter((f) => f.category.includes(topicClean) || f.name.toLowerCase().includes(topicClean))
    : [];
  const feeds = matchedFeeds.length ? matchedFeeds : RSS_FEEDS;

  // 1. Fetch RSS feeds in parallel
  const results = await Promise.all(feeds.map((f) => fetchRssFeed(f, 6)));
  const dedup = new Map<string, NewsItem>();
  for (const list of results) {
    for (const item of list) {
      if (!dedup.has(item.item_id)) dedup.set(item.item_id, item);
    }
  }
  const allItems = [...dedup.values()];

  // 2. Single batch check for already-published news
  let freshNews: NewsItem[] = allItems;
  if (allItems.length) {
    const inList = allItems.map((i) => i.item_id).join(",");
    const pubResp = await sbReq("GET", "seen_news", {
      params: { select: "item_id", status: "eq.published", item_id: `in.(${inList})` },
    });
    const pubSet = new Set(((await pubResp.json()) as Array<{ item_id: string }>).map((r) => r.item_id));
    freshNews = allItems.filter((i) => !pubSet.has(i.item_id));
    if (freshNews.length) {
      const nowIso = new Date().toISOString();
      await sbReq("POST", "seen_news", {
        params: { on_conflict: "item_id" },
        body: freshNews.map((n) => ({
          item_id: n.item_id,
          url: n.url,
          title: n.title,
          source: n.source,
          first_seen_at: nowIso,
          status: "seen",
        })),
        prefer: "resolution=ignore-duplicates,return=minimal",
      });
    }
  }

  freshNews.sort((a, b) => b.score - a.score);
  const candidates = freshNews.slice(0, 16);

  // 3. Rank top 3 with Gemini 4 Helium (HIGH)
  let pickedNews = candidates.slice(0, 3);
  if (candidates.length > 3 && cfg.gemini_api_key) {
    try {
      const catalog = candidates
        .map((it) => `- id=${it.item_id} | cat=${it.category} | source=${it.source} | title=${it.title} | summary=${it.summary.slice(0, 180)}`)
        .join("\n");
      const ranked = await geminiJson<{ selected?: Array<{ item_id: string; score: number; why_selected: string }> }>(
        cfg.gemini_api_key,
        {
          thinkingLevel: "HIGH",
          temperature: 0.15,
          systemInstruction:
            "Bạn là biên tập viên nội dung Threads Việt Nam cực nhạy trend giới trẻ. Chỉ chọn item_id có trong danh sách đầu vào. Trả JSON dạng {\"selected\": [{\"item_id\": \"...\", \"score\": 9.0, \"why_selected\": \"...\"}]}.",
          prompt:
            `Chọn đúng 3 câu chuyện/xu hướng DỄ TẠO TRANH LUẬN & HÚT TƯƠNG TÁC NHẤT trên Threads Việt Nam cho Gen Z và người trẻ thành thị VN.\n` +
            (topicClean ? `Ưu tiên chủ đề liên quan tới '${topicClean}'.\n` : "") +
            `TRÁNH TUYỆT ĐỐI: kết quả xổ số, tin hành chính/chính trị khô khan.\nDanh sách ứng viên:\n${catalog}`,
        },
      );
      const byId = new Map(candidates.map((c) => [c.item_id, c]));
      const chosen: NewsItem[] = [];
      for (const ch of ranked.selected ?? []) {
        const it = byId.get(ch.item_id);
        if (it && !chosen.includes(it)) {
          it.score = ch.score ?? it.score;
          it.why_selected = ch.why_selected ?? "";
          chosen.push(it);
        }
        if (chosen.length >= 3) break;
      }
      if (chosen.length) pickedNews = chosen;
    } catch (e) {
      console.warn("Gemini news ranking fallback:", e);
    }
  }

  // 4. Load active curated deals + exclude 7-day cooldown + apply topic relevance boost
  const [dealsResp, pubDealsResp] = await Promise.all([
    sbReq("GET", "curated_deals", { params: { select: "*", active: "eq.true", order: "created_at.desc" } }),
    sbReq("GET", "published_deals", { params: { select: "product_id,last_published_at" } }),
  ]);
  const rawDeals = (await dealsResp.json()) as Array<Record<string, unknown>>;
  const cooldownCutoff = Date.now() - 7 * 86400 * 1000;
  const inCooldown = new Set(
    ((await pubDealsResp.json()) as Array<{ product_id: string; last_published_at: string }>)
      .filter((r) => Date.parse(r.last_published_at) > cooldownCutoff)
      .map((r) => r.product_id),
  );

  const topicKws = TOPIC_DEAL_KEYWORDS[topicClean] ?? [];
  const deals: DealItem[] = rawDeals
    .filter((r) => !inCooldown.has(String(r.product_id)))
    .map((r) => {
      const d: DealItem = {
        product_id: String(r.product_id),
        source: String(r.platform ?? "curated_direct"),
        title: String(r.title ?? ""),
        sale_price: Number(r.sale_price ?? 0),
        original_price: Number(r.original_price ?? 0),
        discount_pct: Number(r.discount_pct ?? 0),
        shop_name: String(r.shop_name ?? ""),
        voucher_note: String(r.voucher_note ?? ""),
        affiliate_url: String(r.affiliate_url ?? ""),
      };
      const hay = `${d.title} ${d.shop_name} ${d.voucher_note}`.toLowerCase();
      const hits = topicKws.filter((kw) => hay.includes(kw)).length;
      d.score = Math.min(d.discount_pct, 60) * 0.45 + 18 + Math.min(30, hits * 15);
      return d;
    })
    .sort((a, b) => (b.score ?? 0) - (a.score ?? 0))
    .slice(0, 8);

  // 5. Write ContentPack with Gemini 4 Helium (MEDIUM)
  const { runDate, dateLabel, dayOfYear } = todayVnLabels();
  const angle = THREADS_VIRAL_ANGLES[dayOfYear % THREADS_VIRAL_ANGLES.length];

  const newsBlock = pickedNews
    .map((n, i) => `${i + 1}. [${n.category} | ${n.source}] ${n.title}\n   URL: ${n.url}\n   Tóm tắt gốc: ${n.summary}`)
    .join("\n");
  const dealsBlock = deals
    .map(
      (d, i) =>
        `${i + 1}. product_id=${d.product_id} | Nền tảng: ${d.shop_name || d.source} | ${d.title}\n` +
        `   Giá sale: ${formatVnd(d.sale_price) || "Xem ưu đãi"} | Giảm: ${d.discount_pct}% | Ghi chú: ${d.voucher_note}\n` +
        `   Affiliate URL: ${d.affiliate_url}`,
    )
    .join("\n");

  const systemInstruction =
    "Bạn là một người Việt trẻ bình thường (~24-27 tuổi) đang tự gõ bài trên tài khoản Threads cá nhân (@hoanghieu7074), KHÔNG phải copywriter hay AI.\n" +
    REAL_THREADS_FEWSHOTS +
    ANTI_AI_SLOP_RULES +
    "YÊU CẦU KỸ THUẬT:\n" +
    "1. Tuyệt đối không bịa giá/thông số/URL. Mọi URL phải giữ nguyên chính xác từ dữ liệu đầu vào.\n" +
    "2. KHÔNG viết kiểu tóm tắt tin báo, KHÔNG nhắc Telegram hay kênh khác.\n" +
    `3. threads_main_post (70-220 ký tự, tối đa 280 ký tự, áp dụng [${angle.name}]): ${angle.guide} TUYỆT ĐỐI CẤM nhắc deal/link hay câu 'mình để ... ở bên dưới', 'link dưới bình luận'; KHÔNG chèn http/https.\n` +
    "4. threads_reply_post (90-240 ký tự, tối đa 300 ký tự): chọn đúng 1 deal KHỚP NGỮ CẢNH NHẤT từ KHO DEAL, viết cực tự nhiên như tự bình luận bổ sung + giá thật (nếu có) + 1 điểm lấn cấn nhỏ thật lòng + Affiliate URL nguyên văn.\n" +
    'Trả đúng JSON schema: {"topic_tag":"...","post_title":"...","source_stories":[{"title":"...","url":"...","summary":"...","angle_note":"..."}],"deal_spotlights":[{"product_id":"...","title":"...","sale_price_display":"...","original_price_display":"","discount_pct":0,"review_note":"...","affiliate_url":"..."}],"threads_main_post":"...","threads_reply_post":"..."}';

  const rawPack = await geminiJson<ContentPack>(cfg.gemini_api_key, {
    thinkingLevel: "MEDIUM",
    temperature: 0.72,
    systemInstruction,
    prompt:
      `Ngày: ${dateLabel}\n` +
      (topicClean ? `Chủ đề ưu tiên lần này: ${topicClean}.\n` : "") +
      `\n=== GỢI Ý CHỦ ĐỀ TỪ TIN TỨC HÔM NAY (chỉ lấy 1 ý hay nhất để chém tự nhiên, đừng tóm tắt báo) ===\n${newsBlock || "(Không có tin mới)"}\n\n` +
      `=== KHO DEAL ĐA NỀN TẢNG (chọn 1 món khớp mạch chuyện nhất) ===\n${dealsBlock || "(Không có deal)"}`,
  });

  const cleanPack = enforceGuardrails(rawPack, pickedNews, deals);
  const nowIso = new Date().toISOString();
  const saveResp = await sbReq("POST", "drafts", {
    body: {
      run_date: runDate,
      status: "pending",
      content_json: cleanPack,
      news_ids_json: pickedNews.map((n) => n.item_id),
      deal_ids_json: deals.map((d) => d.product_id),
      published_targets_json: [],
      created_at: nowIso,
      updated_at: nowIso,
    },
    prefer: "return=representation",
  });
  const saved = (await saveResp.json()) as DraftRow[];
  return saved[0];
}

// ---------------- Threads Graph API Publisher ----------------

async function publishToThreads(
  cfg: RuntimeConfig,
  draft: DraftRow,
  includeReply: boolean,
): Promise<{ success: boolean; externalId: string; detail: string }> {
  const target = includeReply ? "threads" : "threads_clean";
  if (!cfg.threads_user_id || !cfg.threads_access_token) {
    return { success: false, externalId: "", detail: "Thiếu THREADS_USER_ID hoặc THREADS_ACCESS_TOKEN." };
  }

  const createContainer = async (text: string, replyToId?: string): Promise<string> => {
    const form = new URLSearchParams({
      media_type: "TEXT",
      text: text.slice(0, 500),
      access_token: cfg.threads_access_token,
    });
    if (replyToId) form.set("reply_to_id", replyToId);
    const resp = await fetch(`https://graph.threads.net/v1.0/${cfg.threads_user_id}/threads`, {
      method: "POST",
      body: form,
    });
    const data = (await resp.json()) as Record<string, unknown>;
    if (!resp.ok) throw new Error(`Create HTTP ${resp.status}: ${JSON.stringify(data).slice(0, 220)}`);
    return String(data.id);
  };

  const waitReady = async (creationId: string): Promise<void> => {
    for (let i = 0; i < 10; i++) {
      const resp = await fetch(
        `https://graph.threads.net/v1.0/${creationId}?fields=status,error_message&access_token=${encodeURIComponent(cfg.threads_access_token)}`,
      );
      if (!resp.ok) return;
      const data = (await resp.json()) as { status?: string; error_message?: string };
      const st = (data.status ?? "").toUpperCase();
      if (st === "FINISHED") return;
      if (st === "ERROR" || st === "EXPIRED") throw new Error(`Container ${st}: ${data.error_message ?? ""}`);
      await new Promise((r) => setTimeout(r, 2000));
    }
  };

  const publishContainer = async (creationId: string): Promise<string> => {
    let lastErr = "";
    for (let attempt = 0; attempt < 3; attempt++) {
      const form = new URLSearchParams({
        creation_id: creationId,
        access_token: cfg.threads_access_token,
      });
      const resp = await fetch(`https://graph.threads.net/v1.0/${cfg.threads_user_id}/threads_publish`, {
        method: "POST",
        body: form,
      });
      const data = (await resp.json()) as Record<string, unknown>;
      if (resp.ok) return String(data.id);
      lastErr = `Publish HTTP ${resp.status}: ${JSON.stringify(data).slice(0, 220)}`;
      if (attempt < 2) await new Promise((r) => setTimeout(r, 2000));
    }
    throw new Error(lastErr);
  };

  let mainId = "";
  let resObj: { success: boolean; externalId: string; detail: string };
  try {
    const mainCreation = await createContainer(draft.content_json.threads_main_post);
    await waitReady(mainCreation);
    mainId = await publishContainer(mainCreation);

    let replyId = "";
    if (includeReply && (draft.content_json.threads_reply_post ?? "").trim()) {
      await new Promise((r) => setTimeout(r, 3000));
      const replyCreation = await createContainer(draft.content_json.threads_reply_post, mainId);
      await waitReady(replyCreation);
      replyId = await publishContainer(replyCreation);
    }

    resObj = {
      success: true,
      externalId: mainId,
      detail: includeReply
        ? `Published main=${mainId}, reply=${replyId}`
        : `Published organic clean post main=${mainId} (no link reply)`,
    };
  } catch (e) {
    const msg = e instanceof Error ? e.message : String(e);
    resObj = {
      success: false,
      externalId: mainId,
      detail: mainId ? `(Bài chính đã đăng: ${mainId}, lỗi bước reply) ${msg}` : msg,
    };
  }

  const nowIso = new Date().toISOString();
  await sbReq("POST", "publish_logs", {
    body: {
      draft_id: draft.id,
      target,
      external_id: resObj.externalId,
      success: resObj.success,
      detail: resObj.detail,
      created_at: nowIso,
    },
    prefer: "return=minimal",
  });

  if (resObj.success) {
    const targets = [...new Set([...(draft.published_targets_json ?? []), target])];
    await sbReq("PATCH", "drafts", {
      params: { id: `eq.${draft.id}` },
      body: { status: "published", published_targets_json: targets, updated_at: nowIso },
      prefer: "return=minimal",
    });
    if ((draft.news_ids_json ?? []).length) {
      await sbReq("PATCH", "seen_news", {
        params: { item_id: `in.(${draft.news_ids_json.join(",")})` },
        body: { status: "published", published_at: nowIso },
        prefer: "return=minimal",
      });
    }
    if (includeReply && (draft.content_json.deal_spotlights ?? []).length) {
      await sbReq("POST", "published_deals", {
        params: { on_conflict: "product_id" },
        body: draft.content_json.deal_spotlights.map((sp) => ({
          product_id: sp.product_id,
          source: "published",
          title: sp.title,
          last_published_at: nowIso,
        })),
        prefer: "resolution=merge-duplicates,return=minimal",
      });
    }
  }
  return resObj;
}

// ---------------- Link Inspector (/adddeal <url>) ----------------

async function inspectLink(cfg: RuntimeConfig, rawUrl: string): Promise<{ deal: DealItem; found: boolean }> {
  const url = rawUrl.trim();
  let [sourceCode, platformName] = detectPlatform(url);
  let finalUrl = url;
  let html = "";
  let status = 0;

  try {
    const resp = await fetch(url, {
      redirect: "follow",
      headers: {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8",
      },
    });
    status = resp.status;
    finalUrl = resp.url || url;
    if (resp.ok) html = (await resp.text()).slice(0, 220_000);
  } catch (e) {
    console.warn("Inspect fetch failed:", e);
  }

  if (sourceCode === "curated_accesstrade" || sourceCode === "curated_direct") {
    const [, destName] = detectPlatform(finalUrl);
    if (destName && destName !== "Web") {
      platformName = sourceCode === "curated_accesstrade" ? `${destName} (AccessTrade)` : destName;
    }
  }

  const getMeta = (prop: string): string => {
    const r = new RegExp(`<meta[^>]+(?:property|name)=["']${prop}["'][^>]+content=["']([^"']+)["']`, "i");
    const m = html.match(r);
    return m ? unescapeHtml(m[1]).trim() : "";
  };
  const titleM = html.match(/<title[^>]*>([\s\S]*?)<\/title>/i);
  const pageTitle = titleM ? unescapeHtml(titleM[1]).replace(/\s+/g, " ").trim() : "";
  const ogTitle = getMeta("og:title") || getMeta("twitter:title");
  const ogDesc = getMeta("og:description") || getMeta("description");

  let rawTitle = ogTitle || pageTitle;
  const generic = ["shopee việt nam", "tiktok", "log in", "đăng nhập", "access denied", "just a moment", "404"];
  if (generic.some((g) => rawTitle.toLowerCase().includes(g)) && rawTitle.length < 60) rawTitle = "";

  const bodyText = html
    .replace(/<(script|style|noscript)[^>]*>[\s\S]*?<\/\1>/gi, " ")
    .replace(/<[^>]+>/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 2000);

  let salePrice = 0;
  let origPrice = 0;
  const priceMatches = [...bodyText.matchAll(/(\d{1,3}(?:[.,]\d{3})+)\s*(?:đ|₫|vnđ|vnd)/gi)]
    .map((m) => Number(m[1].replace(/[^\d]/g, "")))
    .filter((p) => p >= 10_000 && p <= 200_000_000);
  if (priceMatches.length) {
    salePrice = priceMatches[0];
    if (priceMatches.length > 1 && priceMatches[1] > salePrice) origPrice = priceMatches[1];
  }
  let discountPct = origPrice > salePrice && salePrice > 0 ? Math.round(((origPrice - salePrice) / origPrice) * 100) : 0;
  let note = ogDesc.slice(0, 220);
  let shopName = platformName;

  if (cfg.gemini_api_key && (rawTitle || ogDesc || bodyText.length > 120)) {
    try {
      const ex = await geminiJson<{
        title?: string;
        sale_price?: number;
        original_price?: number;
        discount_pct?: number;
        shop_name?: string;
        voucher_note?: string;
      }>(cfg.gemini_api_key, {
        thinkingLevel: "LOW",
        temperature: 0.1,
        systemInstruction:
          'Bạn là trợ lý trích xuất thông tin sản phẩm Affiliate Việt Nam. CHỈ dùng dữ liệu có thật, KHÔNG bịa giá. Nếu không có giá rõ ràng đặt sale_price=0. voucher_note 1-2 câu tiếng Việt tự nhiên, KHÔNG icon. Nếu chỉ là trang chặn bot/đăng nhập trả title="". Trả JSON: {"title":"","sale_price":0,"original_price":0,"discount_pct":0,"shop_name":"","voucher_note":""}',
        prompt: `URL đích: ${finalUrl}\nNền tảng: ${platformName}\nTitle: ${pageTitle}\nOG Title: ${ogTitle}\nOG Desc: ${ogDesc}\nNội dung:\n${bodyText.slice(0, 1600)}`,
      });
      if (ex.title?.trim()) rawTitle = stripEmojis(ex.title);
      if (ex.sale_price && ex.sale_price > 0) salePrice = Math.round(ex.sale_price);
      if (ex.original_price && ex.original_price > salePrice) origPrice = Math.round(ex.original_price);
      if (ex.discount_pct && ex.discount_pct > 0) discountPct = Math.round(ex.discount_pct);
      else if (origPrice > salePrice && salePrice > 0) discountPct = Math.round(((origPrice - salePrice) / origPrice) * 100);
      if (ex.voucher_note?.trim()) note = stripEmojis(ex.voucher_note);
      if (ex.shop_name?.trim()) shopName = stripEmojis(ex.shop_name);
    } catch (e) {
      console.warn("Gemini link extraction fallback:", e);
    }
  }

  const found = Boolean(rawTitle);
  if (!rawTitle) rawTitle = `Sản phẩm ${platformName} (bấm Sửa tên để cập nhật)`;
  if (!note) note = found ? `Ưu đãi trên ${platformName}.` : `Link ${platformName} đã kiểm tra (${status || "redirect"}).`;

  const pid = `${sourceCode.replace("curated_", "")}-${(await makeItemId(url)).slice(0, 10)}`;
  return {
    found,
    deal: {
      product_id: pid,
      source: sourceCode,
      title: stripEmojis(rawTitle).slice(0, 150),
      sale_price: salePrice,
      original_price: origPrice,
      discount_pct: discountPct,
      shop_name: stripEmojis(shopName || platformName).slice(0, 80),
      voucher_note: stripEmojis(note).slice(0, 300),
      affiliate_url: url,
    },
  };
}

async function sendDealPreview(cfg: RuntimeConfig, deal: DealItem, found: boolean): Promise<void> {
  let priceStr = formatVnd(deal.sale_price) || "Chưa đọc được giá (bấm 'Sửa giá' nếu muốn điền)";
  if (deal.discount_pct > 0) priceStr += ` (-${deal.discount_pct}%)`;
  const warn = found
    ? ""
    : "\n<i>Lưu ý: Trang sàn này chặn đọc tự động phần tên/giá, bạn bấm nút bên dưới để chỉnh nhanh trước khi lưu nhé.</i>";
  await sendAdminText(
    cfg,
    "<b>THÔNG TIN SẢN PHẨM TRÍCH XUẤT TỪ LINK</b>\n\n" +
      `- <b>Nền tảng:</b> ${escapeHtml(deal.shop_name || deal.source)}\n` +
      `- <b>Tên sản phẩm:</b> ${escapeHtml(deal.title)}\n` +
      `- <b>Giá bán:</b> ${escapeHtml(priceStr)}\n` +
      `- <b>Ghi chú:</b> ${escapeHtml(deal.voucher_note || "-")}\n` +
      `- <b>Link:</b> ${escapeHtml(deal.affiliate_url)}${warn}\n\n` +
      "Bấm <b>Lưu vào kho Deal</b> hoặc chọn sửa nhanh bên dưới:",
    dealPreviewKeyboard(),
  );
}

// ---------------- Update Processor ----------------

async function getDraft(id: number): Promise<DraftRow | null> {
  const resp = await sbReq("GET", "drafts", { params: { select: "*", id: `eq.${id}`, limit: "1" } });
  const rows = (await resp.json()) as DraftRow[];
  return rows[0] ?? null;
}

async function getLatestDraft(): Promise<DraftRow | null> {
  const resp = await sbReq("GET", "drafts", { params: { select: "*", order: "id.desc", limit: "1" } });
  const rows = (await resp.json()) as DraftRow[];
  return rows[0] ?? null;
}

async function sendStats(cfg: RuntimeConfig): Promise<void> {
  const [seen, pubNews, prices, pubDeals, activeDeals, draftsAll, draftsPend, pubOk] = await Promise.all([
    sbCount("seen_news"),
    sbCount("seen_news", { status: "eq.published" }),
    sbCount("price_history"),
    sbCount("published_deals"),
    sbCount("curated_deals", { active: "eq.true" }),
    sbCount("drafts"),
    sbCount("drafts", { status: "eq.pending" }),
    sbCount("publish_logs", { success: "eq.true" }),
  ]);
  const expLine = cfg.threads_token_expires_at
    ? `\n- Hạn Threads Token: <code>${cfg.threads_token_expires_at.slice(0, 10)}</code>`
    : "";
  await sendAdminText(
    cfg,
    "<b>Thống kê hệ thống (Cloud 24/7)</b>\n" +
      `- Tin đã quét / đã dùng: ${seen} / ${pubNews}\n` +
      `- Mốc giá đã theo dõi: ${prices}\n` +
      `- Deal đang bật / đã đăng: ${activeDeals} / ${pubDeals}\n` +
      `- Drafts (tổng / chờ duyệt): ${draftsAll} / ${draftsPend}\n` +
      `- Lượt đăng Threads thành công: ${pubOk}${expLine}`,
  );
}

async function sendDealsList(cfg: RuntimeConfig): Promise<void> {
  const resp = await sbReq("GET", "curated_deals", {
    params: { select: "*", active: "eq.true", order: "created_at.desc" },
  });
  const deals = (await resp.json()) as Array<Record<string, unknown>>;
  if (!deals.length) {
    await sendAdminText(cfg, "Kho deal trên Supabase đang trống. Dùng <code>/adddeal &lt;link&gt;</code> để thêm ngay!");
    return;
  }
  const lines = [`<b>Kho deal đa nền tảng đang bật (${deals.length}):</b>`];
  for (const d of deals.slice(0, 20)) {
    const price = formatVnd(Number(d.sale_price ?? 0)) || "Ưu đãi";
    lines.push(
      `- <code>${escapeHtml(String(d.product_id))}</code> [${escapeHtml(String(d.shop_name || d.platform))}] ` +
        `${escapeHtml(String(d.title).slice(0, 55))} — <b>${escapeHtml(price)}</b>`,
    );
  }
  lines.push("\nGỡ deal hết hạn: <code>/deldeal &lt;ID&gt;</code>");
  await sendAdminText(cfg, lines.join("\n"));
}

async function triggerRun(cfg: RuntimeConfig, topic: string | null): Promise<void> {
  const label = topic ? ` chủ đề <b>${escapeHtml(TOPIC_LABELS[topic] ?? topic)}</b>` : " đa chủ đề";
  await sendAdminText(cfg, `Đang săn xu hướng${label}, lọc deal khớp chủ đề và soạn bài Threads...`);
  try {
    const draft = await generateCloudDraft(cfg, topic);
    await sendDraftPreview(cfg, draft);
  } catch (e) {
    const msg = e instanceof Error ? e.message : String(e);
    await sendAdminText(
      cfg,
      `<b>Không tạo được bản nháp</b>: <code>${escapeHtml(msg.slice(0, 400))}</code>\n` +
        "Hãy thử lại sau ít phút hoặc chọn chủ đề khác từ <code>/menu</code>.",
    );
  }
}

async function regenerateDraft(cfg: RuntimeConfig, draftId: number, state: BotState): Promise<void> {
  const draft = await getDraft(draftId);
  if (!draft) {
    await sendAdminText(cfg, `Không tìm thấy Draft #${draftId}.`);
    return;
  }
  const nextCounter = (state.rewrite_counter ?? 0) + 1;
  state.rewrite_counter = nextCounter;
  await saveBotState(cfg.telegram_admin_chat_id, state);

  const angle = THREADS_VIRAL_ANGLES[nextCounter % THREADS_VIRAL_ANGLES.length];
  const pack = draft.content_json;
  const deals: DealItem[] = (pack.deal_spotlights ?? []).map((sp) => ({
    product_id: sp.product_id,
    source: "curated",
    title: sp.title,
    sale_price: parseVndDisplay(sp.sale_price_display),
    original_price: parseVndDisplay(sp.original_price_display),
    discount_pct: sp.discount_pct ?? 0,
    shop_name: "",
    voucher_note: sp.review_note ?? "",
    affiliate_url: sp.affiliate_url,
  }));

  const newsCtx = (pack.source_stories ?? []).map((s) => `- ${s.title}: ${s.summary}`).join("\n");
  const dealsCtx = deals
    .map(
      (d) =>
        `- ${d.title} | Giá: ${formatVnd(d.sale_price) || "Ưu đãi"} | Giảm: ${d.discount_pct}% | Note: ${d.voucher_note} | Link: ${d.affiliate_url}`,
    )
    .join("\n");

  const rewritten = await geminiJson<{ threads_main_post: string; threads_reply_post: string }>(cfg.gemini_api_key, {
    thinkingLevel: "MEDIUM",
    temperature: 0.82,
    systemInstruction:
      "Bạn là người Việt trẻ (~25 tuổi) đang tự gõ bài trên Threads (@hoanghieu7074), KHÔNG phải AI.\n" +
      REAL_THREADS_FEWSHOTS +
      ANTI_AI_SLOP_RULES +
      `KIỂU VIẾT LẦN NÀY — [${angle.name}]: ${angle.guide}\n` +
      "YÊU CẦU: threads_main_post 70-220 ký tự (tối đa 280), ngắn & đời hơn bản cũ rõ rệt, 0 icon, 0 link, 0 câu 'mình để bên dưới'; threads_reply_post 90-240 ký tự tự bình luận bổ sung tự nhiên kèm giá thật + 1 lưu ý nhỏ + link chính xác.\n" +
      'Trả JSON: {"threads_main_post":"...","threads_reply_post":"..."}',
    prompt: `Bản cũ (hơi dài/mùi AI, hãy viết lại ngắn và giống người thật gõ tay hơn hẳn):\n${pack.threads_main_post}\n\nChủ đề gốc:\n${newsCtx || pack.post_title}\n\nDeal:\n${dealsCtx}`,
  });

  const enforced = enforceGuardrails(
    { ...pack, threads_main_post: rewritten.threads_main_post, threads_reply_post: rewritten.threads_reply_post },
    [],
    deals,
  );
  const patchResp = await sbReq("PATCH", "drafts", {
    params: { id: `eq.${draftId}` },
    body: { content_json: enforced, updated_at: new Date().toISOString() },
    prefer: "return=representation",
  });
  const updated = ((await patchResp.json()) as DraftRow[])[0];
  await sendDraftPreview(cfg, updated);
}

async function handleCallback(cfg: RuntimeConfig, cb: Record<string, unknown>): Promise<void> {
  const cbId = String(cb.id ?? "");
  const msg = (cb.message ?? {}) as { chat?: { id?: number | string } };
  const chatId = String(msg.chat?.id ?? "");
  if (chatId !== cfg.telegram_admin_chat_id) {
    await answerCb(cfg, cbId, "Không có quyền duyệt.");
    return;
  }

  const data = String(cb.data ?? "").trim();
  const parts = data.split(":");
  const action = parts[0];
  const state = await loadBotState(chatId);
  const clearInteractive = async () => {
    state.pending_edit = null;
    state.awaiting_deal_link = false;
    state.pending_deal_edit_field = null;
    await saveBotState(chatId, state);
  };

  if (action === "runtopic" && parts[1]) {
    await clearInteractive();
    await answerCb(cfg, cbId, `Đang tạo bài chủ đề ${TOPIC_LABELS[parts[1]] ?? parts[1]}...`);
    await triggerRun(cfg, parts[1]);
    return;
  }

  if (action === "cmd" && parts[1]) {
    await clearInteractive();
    const cmd = parts[1];
    if (cmd === "menu") {
      await answerCb(cfg, cbId, "Mở menu chính");
      await sendMainMenu(cfg);
    } else if (cmd === "run") {
      await answerCb(cfg, cbId, "Đang tạo bài Threads mới...");
      await triggerRun(cfg, null);
    } else if (cmd === "latest") {
      await answerCb(cfg, cbId, "Tải bản nháp mới nhất...");
      const d = await getLatestDraft();
      if (!d) await sendAdminText(cfg, "Chưa có bản nháp nào.");
      else await sendDraftPreview(cfg, d);
    } else if (cmd === "adddeal") {
      state.awaiting_deal_link = true;
      state.pending_deal = null;
      await saveBotState(chatId, state);
      await answerCb(cfg, cbId, "Hãy gửi link sản phẩm");
      await sendAdminText(
        cfg,
        "<b>Thêm link Deal tự động</b>\nHãy dán <b>1 đường link Affiliate</b> (Shopee, TikTok Shop, Lazada, Tiki, CellphoneS, GITIHO, ELSA, Klook...) vào khung chat.\nBot sẽ tự trích xuất <b>tên sản phẩm, giá và ghi chú</b> để bạn xác nhận trước khi lưu.\n<i>(Gõ <code>/cancel</code> để hủy.)</i>",
      );
    } else if (cmd === "deals") {
      await answerCb(cfg, cbId, "Đang tải kho deal...");
      await sendDealsList(cfg);
    } else if (cmd === "edit") {
      const d = await getLatestDraft();
      if (!d) {
        await answerCb(cfg, cbId, "Chưa có bản nháp nào.");
        await sendAdminText(cfg, "Chưa có bản nháp nào để chỉnh sửa.");
      } else {
        await answerCb(cfg, cbId, `Mở menu sửa Draft #${d.id}`);
        await sendAdminText(
          cfg,
          `<b>Chỉnh sửa thủ công — Draft #${d.id} (${d.run_date})</b>\nChọn phần nội dung bạn muốn sửa bên dưới:`,
          editMenuKeyboard(d.id),
        );
      }
    } else if (cmd === "stats") {
      await answerCb(cfg, cbId, "Đang tải thống kê...");
      await sendStats(cfg);
    }
    return;
  }

  if (action === "deal_save") {
    if (!state.pending_deal) {
      await answerCb(cfg, cbId, "Không có deal nào đang chờ lưu.");
      return;
    }
    const deal = state.pending_deal;
    await sbReq("POST", "curated_deals", {
      params: { on_conflict: "product_id" },
      body: {
        product_id: deal.product_id,
        platform: deal.source,
        title: deal.title,
        sale_price: deal.sale_price,
        original_price: deal.original_price,
        discount_pct: deal.discount_pct,
        shop_name: deal.shop_name,
        voucher_note: deal.voucher_note,
        affiliate_url: deal.affiliate_url,
        active: true,
        created_at: new Date().toISOString(),
      },
      prefer: "resolution=merge-duplicates,return=minimal",
    });
    state.pending_deal = null;
    await clearInteractive();
    await answerCb(cfg, cbId, "Đã lưu deal vào kho chung!");
    await sendAdminText(
      cfg,
      "Đã lưu thành công deal vào kho chung Supabase!\n" +
        `- <b>ID:</b> <code>${escapeHtml(deal.product_id)}</code>\n` +
        `- <b>Sản phẩm:</b> ${escapeHtml(deal.title)}\n` +
        `- <b>Giá:</b> ${escapeHtml(formatVnd(deal.sale_price) || "Theo trang ưu đãi")}\n` +
        `- <b>Ghi chú:</b> ${escapeHtml(deal.voucher_note || "-")}`,
    );
    return;
  }

  if (action === "deal_cancel") {
    state.pending_deal = null;
    await clearInteractive();
    await answerCb(cfg, cbId, "Đã hủy thêm deal");
    await sendAdminText(cfg, "Đã hủy thao tác thêm deal.");
    return;
  }

  if (action === "deal_edit" && parts[1]) {
    const f = parts[1] as "title" | "sale_price" | "voucher_note";
    if (!state.pending_deal || !DEAL_EDIT_FIELDS[f]) {
      await answerCb(cfg, cbId, "Không có deal đang chờ sửa.");
      return;
    }
    state.pending_deal_edit_field = f;
    await saveBotState(chatId, state);
    await answerCb(cfg, cbId, `Nhập ${DEAL_EDIT_FIELDS[f]} mới`);
    await sendAdminText(cfg, `Hãy gửi tin nhắn chứa <b>${escapeHtml(DEAL_EDIT_FIELDS[f])}</b> mới (hoặc gõ <code>/cancel</code>):`);
    return;
  }

  if (action === "reject" && parts[1]) {
    const id = Number(parts[1]);
    await clearInteractive();
    await sbReq("PATCH", "drafts", {
      params: { id: `eq.${id}` },
      body: { status: "rejected", updated_at: new Date().toISOString() },
      prefer: "return=minimal",
    });
    await answerCb(cfg, cbId, `Đã bỏ qua Draft #${id}`);
    await sendAdminText(cfg, `Đã đánh dấu bỏ qua <b>Draft #${id}</b>.`);
    return;
  }

  if (action === "regen_threads" && parts[1]) {
    const id = Number(parts[1]);
    await clearInteractive();
    await answerCb(cfg, cbId, `Gemini Helium đang viết góc mới cho Draft #${id}...`);
    await sendAdminText(cfg, `Đang dùng Gemini Helium viết lại góc Threads mới cho <b>Draft #${id}</b>...`);
    try {
      await regenerateDraft(cfg, id, state);
    } catch (e) {
      await sendAdminText(cfg, `Lỗi khi viết lại Threads: <code>${escapeHtml(String(e).slice(0, 350))}</code>`);
    }
    return;
  }

  if (action === "back" && parts[1]) {
    await clearInteractive();
    const d = await getDraft(Number(parts[1]));
    if (!d) await answerCb(cfg, cbId, "Không tìm thấy draft.");
    else {
      await answerCb(cfg, cbId, `Quay lại duyệt Draft #${d.id}`);
      await sendDraftPreview(cfg, d);
    }
    return;
  }

  if (action === "edit" && parts[1] && parts[2]) {
    const field = parts[1] as "threads_main_post" | "threads_reply_post";
    const id = Number(parts[2]);
    if (!EDITABLE_FIELDS[field]) {
      await answerCb(cfg, cbId, "Mục chỉnh sửa không hợp lệ.");
      return;
    }
    const d = await getDraft(id);
    if (!d) {
      await answerCb(cfg, cbId, "Không tìm thấy draft.");
      return;
    }
    state.pending_edit = { draft_id: id, field };
    state.awaiting_deal_link = false;
    state.pending_deal_edit_field = null;
    await saveBotState(chatId, state);
    const meta = EDITABLE_FIELDS[field];
    await answerCb(cfg, cbId, `Hãy gửi nội dung mới cho ${meta.label}`);
    await sendAdminText(
      cfg,
      `<b>Đang sửa: ${escapeHtml(meta.label)} (Draft #${id})</b>\n<i>${escapeHtml(meta.hint)}</i>\n\nCopy nội dung hiện tại bên dưới, sửa lại rồi <b>gửi tin nhắn mới</b> (hoặc <code>/cancel</code>):`,
    );
    await tgCall(cfg, "sendMessage", {
      chat_id: cfg.telegram_admin_chat_id,
      text: (d.content_json[field] ?? "(Trống)").slice(0, 4096),
      disable_web_page_preview: true,
    });
    return;
  }

  if (action === "pub" && parts[1] && parts[2]) {
    const includeReply = parts[1] !== "threads_clean";
    const id = Number(parts[2]);
    await clearInteractive();
    const d = await getDraft(id);
    if (!d) {
      await answerCb(cfg, cbId, "Không tìm thấy draft.");
      return;
    }
    await answerCb(cfg, cbId, includeReply ? `Đang đăng Draft #${id} (Threads + Reply)...` : `Đang đăng Draft #${id} (bài sạch 0 link)...`);
    const res = await publishToThreads(cfg, d, includeReply);
    const tag = res.success ? "[OK]" : "[LỖI]";
    const tgt = includeReply ? "threads" : "threads_clean";
    await sendAdminText(cfg, `<b>Kết quả đăng Draft #${id}:</b>\n${tag} <b>${tgt}</b>: ${escapeHtml(res.detail)}`);
  }
}

async function handleMessage(cfg: RuntimeConfig, msg: Record<string, unknown>): Promise<void> {
  const chatId = String((msg.chat as { id?: number | string } | undefined)?.id ?? "");
  if (chatId !== cfg.telegram_admin_chat_id) return;
  const text = String(msg.text ?? "").trim();
  if (!text) return;

  const state = await loadBotState(chatId);
  const clearAll = async () => {
    state.pending_edit = null;
    state.awaiting_deal_link = false;
    state.pending_deal_edit_field = null;
    await saveBotState(chatId, state);
  };

  if (text.startsWith("/cancel")) {
    const had = Boolean(state.pending_edit || state.awaiting_deal_link || state.pending_deal_edit_field || state.pending_deal);
    state.pending_deal = null;
    await clearAll();
    await sendAdminText(cfg, had ? "Đã hủy thao tác hiện tại." : "Hiện không có thao tác nào đang mở.");
    return;
  }
  if (text.startsWith("/start") || text.startsWith("/menu") || text.startsWith("/help")) {
    await clearAll();
    await sendMainMenu(cfg);
    return;
  }
  if (text.startsWith("/stats")) {
    await sendStats(cfg);
    return;
  }
  if (text.startsWith("/latest")) {
    await clearAll();
    const d = await getLatestDraft();
    if (!d) await sendAdminText(cfg, "Chưa có bản nháp nào.");
    else await sendDraftPreview(cfg, d);
    return;
  }
  if (text.startsWith("/deals")) {
    await sendDealsList(cfg);
    return;
  }
  if (text.startsWith("/deldeal")) {
    const pid = text.slice("/deldeal".length).trim();
    if (!pid) {
      await sendAdminText(cfg, "Cách dùng: <code>/deldeal &lt;ID&gt;</code> (xem ID bằng lệnh <code>/deals</code>).");
      return;
    }
    const resp = await sbReq("PATCH", "curated_deals", {
      params: { product_id: `eq.${pid}` },
      body: { active: false },
      prefer: "return=representation",
    });
    const rows = (await resp.json()) as unknown[];
    await sendAdminText(cfg, rows.length ? `Đã gỡ deal <code>${escapeHtml(pid)}</code> khỏi kho.` : `Không tìm thấy deal <code>${escapeHtml(pid)}</code>.`);
    return;
  }
  if (text.startsWith("/edit")) {
    const tokens = text.split(/\s+/);
    const d = tokens[1] && /^\d+$/.test(tokens[1]) ? await getDraft(Number(tokens[1])) : await getLatestDraft();
    if (!d) {
      await sendAdminText(cfg, "Không tìm thấy bản nháp nào để chỉnh sửa.");
      return;
    }
    await clearAll();
    await sendAdminText(
      cfg,
      `<b>Chỉnh sửa thủ công — Draft #${d.id} (${d.run_date})</b>\nChọn phần nội dung bạn muốn sửa bên dưới:`,
      editMenuKeyboard(d.id),
    );
    return;
  }
  if (text.startsWith("/run")) {
    await clearAll();
    const topic = text.slice("/run".length).trim() || null;
    await triggerRun(cfg, topic);
    return;
  }
  if (text.startsWith("/adddeal")) {
    await clearAll();
    const body = text.slice("/adddeal".length).trim();
    if (!body) {
      state.awaiting_deal_link = true;
      state.pending_deal = null;
      await saveBotState(chatId, state);
      await sendAdminText(
        cfg,
        "<b>Thêm link Deal tự động</b>\nChỉ cần gửi <b>1 đường link Affiliate</b> — bot sẽ tự trích xuất <b>tên sản phẩm, giá và ghi chú</b>.\n<i>Hoặc nhập tay: <code>/adddeal link | tên sản phẩm | giá | ghi chú</code></i>",
      );
      return;
    }
    if (body.includes("|")) {
      const [u = "", title = "", priceRaw = "", note = ""] = body.split("|").map((s) => s.trim());
      if (!/^https?:\/\//i.test(u) || !title) {
        await sendAdminText(cfg, "Cần đủ <b>link hợp lệ</b> và <b>tên sản phẩm</b> cách nhau bởi dấu <code>|</code>.");
        return;
      }
      const [src, pname] = detectPlatform(u);
      const salePrice = Number(priceRaw.replace(/[^\d]/g, "")) || 0;
      const pctM = note.match(/(\d{1,2})\s*%/);
      const pid = `${src.replace("curated_", "")}-${(await makeItemId(u)).slice(0, 10)}`;
      await sbReq("POST", "curated_deals", {
        params: { on_conflict: "product_id" },
        body: {
          product_id: pid,
          platform: src,
          title,
          sale_price: salePrice,
          original_price: 0,
          discount_pct: pctM ? Number(pctM[1]) : 0,
          shop_name: pname,
          voucher_note: note,
          affiliate_url: u,
          active: true,
          created_at: new Date().toISOString(),
        },
        prefer: "resolution=merge-duplicates,return=minimal",
      });
      await sendAdminText(cfg, `Đã thêm deal <b>${escapeHtml(pname)}</b> vào kho chung!\n- <b>ID:</b> <code>${escapeHtml(pid)}</code>\n- <b>Sản phẩm:</b> ${escapeHtml(title)}`);
      return;
    }
    const urlM = body.match(/https?:\/\/\S+/i);
    if (!urlM) {
      await sendAdminText(cfg, "Không tìm thấy đường link hợp lệ (bắt đầu bằng <code>https://</code>).");
      return;
    }
    await sendAdminText(cfg, `Đang phân tích link và trích xuất tên sản phẩm, giá, ghi chú...\n<code>${escapeHtml(urlM[0])}</code>`);
    const { deal, found } = await inspectLink(cfg, urlM[0]);
    state.pending_deal = deal;
    state.pending_deal_edit_field = null;
    await saveBotState(chatId, state);
    await sendDealPreview(cfg, deal, found);
    return;
  }

  // Interactive flows
  if (state.pending_deal_edit_field && state.pending_deal) {
    const f = state.pending_deal_edit_field;
    if (f === "sale_price") {
      const digits = text.replace(/[^\d]/g, "");
      if (!digits) {
        await sendAdminText(cfg, "Giá không hợp lệ — chỉ nhập số (VD: 399000), hoặc gõ <code>/cancel</code>.");
        return;
      }
      state.pending_deal.sale_price = Number(digits);
    } else if (f === "title") {
      state.pending_deal.title = text.slice(0, 150);
    } else if (f === "voucher_note") {
      state.pending_deal.voucher_note = text.slice(0, 300);
      const pm = text.match(/(\d{1,2})\s*%/);
      if (pm && state.pending_deal.discount_pct === 0) state.pending_deal.discount_pct = Number(pm[1]);
    }
    state.pending_deal_edit_field = null;
    await saveBotState(chatId, state);
    await sendDealPreview(cfg, state.pending_deal, true);
    return;
  }

  if (state.awaiting_deal_link || /^https?:\/\/\S+$/i.test(text)) {
    const urlM = text.match(/https?:\/\/\S+/i);
    state.awaiting_deal_link = false;
    if (!urlM) {
      await saveBotState(chatId, state);
      await sendAdminText(cfg, "Không tìm thấy đường link hợp lệ. Hãy gửi lại link hoặc gõ <code>/cancel</code>.");
      return;
    }
    await sendAdminText(cfg, `Đang phân tích link và trích xuất tên sản phẩm, giá, ghi chú...\n<code>${escapeHtml(urlM[0])}</code>`);
    const { deal, found } = await inspectLink(cfg, urlM[0]);
    state.pending_deal = deal;
    state.pending_deal_edit_field = null;
    await saveBotState(chatId, state);
    await sendDealPreview(cfg, deal, found);
    return;
  }

  if (state.pending_edit) {
    const { draft_id, field } = state.pending_edit;
    const meta = EDITABLE_FIELDS[field];
    if (text.length > meta.max_len) {
      await sendAdminText(cfg, `Nội dung quá dài (<b>${text.length}/${meta.max_len} ký tự</b>). Rút gọn rồi gửi lại hoặc gõ <code>/cancel</code>.`);
      return;
    }
    const d = await getDraft(draft_id);
    if (!d) {
      state.pending_edit = null;
      await saveBotState(chatId, state);
      await sendAdminText(cfg, `Không tìm thấy Draft #${draft_id}.`);
      return;
    }
    const updatedPack = { ...d.content_json, [field]: text };
    const resp = await sbReq("PATCH", "drafts", {
      params: { id: `eq.${draft_id}` },
      body: { content_json: updatedPack, updated_at: new Date().toISOString() },
      prefer: "return=representation",
    });
    const updated = ((await resp.json()) as DraftRow[])[0];
    state.pending_edit = null;
    await saveBotState(chatId, state);
    await sendAdminText(cfg, `Đã cập nhật <b>${escapeHtml(meta.label)}</b> cho <b>Draft #${draft_id}</b> (${text.length} ký tự).`);
    await sendDraftPreview(cfg, updated);
  }
}

async function processUpdate(update: Record<string, unknown>, cfg: RuntimeConfig): Promise<void> {
  try {
    if (update.callback_query) {
      await handleCallback(cfg, update.callback_query as Record<string, unknown>);
    } else if (update.message) {
      await handleMessage(cfg, update.message as Record<string, unknown>);
    }
  } catch (err) {
    console.error("Unhandled Telegram update error:", err);
    try {
      await sendAdminText(cfg, `<b>Lỗi xử lý bot</b>: <code>${escapeHtml(String(err).slice(0, 350))}</code>`);
    } catch {
      // ignore
    }
  }
}

Deno.serve(async (req: Request): Promise<Response> => {
  if (req.method === "GET") {
    return Response.json({ ok: true, service: "nhip-tre-threads-telegram-bot", version: "0.5.0" });
  }
  if (req.method !== "POST") {
    return Response.json({ error: "Method not allowed" }, { status: 405 });
  }

  try {
    const cfg = await loadRuntimeConfig();
    const headerSecret = req.headers.get("x-telegram-bot-api-secret-token") ?? "";
    if (!cfg.telegram_webhook_secret || headerSecret !== cfg.telegram_webhook_secret) {
      return Response.json({ error: "Forbidden" }, { status: 403 });
    }
    const update = (await req.json()) as Record<string, unknown>;
    EdgeRuntime.waitUntil(processUpdate(update, cfg));
    return Response.json({ ok: true });
  } catch (err) {
    console.error("Webhook entrypoint error:", err);
    return Response.json({ error: "Internal error" }, { status: 500 });
  }
});
