"""Generates clean 1080x1080 dark editorial PNG cards with Vietnamese Unicode font support."""

from __future__ import annotations

import logging
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from niche_engine.config import BrandConfig
from niche_engine.models import ContentPack

logger = logging.getLogger(__name__)

CANDIDATE_REGULAR_FONTS = [
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    r"C:\Windows\Fonts\tahoma.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
]

CANDIDATE_BOLD_FONTS = [
    r"C:\Windows\Fonts\segoeuib.ttf",
    r"C:\Windows\Fonts\arialbd.ttf",
    r"C:\Windows\Fonts\tahomabd.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
]


def _load_font(size: int, *, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = CANDIDATE_BOLD_FONTS if bold else CANDIDATE_REGULAR_FONTS
    for font_path in candidates:
        if Path(font_path).exists():
            try:
                return ImageFont.truetype(font_path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _wrap_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_width: int,
    max_lines: int = 3,
) -> list[str]:
    words = text.split()
    if not words:
        return []

    lines: list[str] = []
    current = words[0]
    overflowed = False

    for word in words[1:]:
        candidate = f"{current} {word}"
        bbox = draw.textbbox((0, 0), candidate, font=font)
        if bbox[2] - bbox[0] <= max_width:
            current = candidate
        else:
            if len(lines) + 1 >= max_lines:
                overflowed = True
                break
            lines.append(current)
            current = word
    lines.append(current)

    if lines:
        last = lines[-1]
        if overflowed and not last.endswith("…"):
            last = last + "…"
        while draw.textbbox((0, 0), last, font=font)[2] > max_width and len(last) > 4:
            last = last[:-2].rstrip() + "…"
        lines[-1] = last
    return lines


def generate_morning_card(
    pack: ContentPack,
    brand: BrandConfig,
    date_label: str,
    output_path: Path,
) -> Path:
    """Render a crisp 1080x1080 editorial visual card for Telegram & Threads."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    width, height = 1080, 1080

    img = Image.new("RGB", (width, height), color=(15, 23, 42))  # slate-900
    draw = ImageDraw.Draw(img)

    # Top accent gradient stripe (cyan -> indigo)
    for x in range(width):
        ratio = x / width
        r = int(14 + (99 - 14) * ratio)
        g = int(165 + (102 - 165) * ratio)
        b = int(233 + (241 - 233) * ratio)
        draw.line([(x, 0), (x, 14)], fill=(r, g, b))

    # Inner elevated panel
    draw.rounded_rectangle(
        [(52, 56), (width - 52, height - 56)],
        radius=32,
        fill=(30, 41, 59),  # slate-800
        outline=(51, 65, 85),
        width=2,
    )

    font_badge = _load_font(26, bold=True)
    font_title = _load_font(54, bold=True)
    font_sub = _load_font(30, bold=False)
    font_section = _load_font(24, bold=True)
    font_bullet = _load_font(29, bold=False)
    font_deal_title = _load_font(28, bold=True)
    font_price = _load_font(36, bold=True)
    font_footer = _load_font(24, bold=False)

    # Brand + Date badge
    badge_text = f"{brand.name.upper()}  •  {date_label}"
    badge_bbox = draw.textbbox((0, 0), badge_text, font=font_badge)
    badge_w = (badge_bbox[2] - badge_bbox[0]) + 44
    draw.rounded_rectangle([(96, 100), (96 + badge_w, 152)], radius=24, fill=(14, 165, 233))
    draw.text((118, 111), badge_text, font=font_badge, fill=(255, 255, 255))

    # Main headline
    y = 186
    for line in _wrap_text(draw, pack.card_headline, font_title, max_width=888, max_lines=2):
        draw.text((96, y), line, font=font_title, fill=(248, 250, 252))
        y += 66

    # Subheadline
    y += 6
    for line in _wrap_text(draw, pack.card_subheadline, font_sub, max_width=888, max_lines=2):
        draw.text((96, y), line, font=font_sub, fill=(148, 163, 184))
        y += 40

    # Divider
    y = max(y + 18, 370)
    draw.line([(96, y), (width - 96, y)], fill=(51, 65, 85), width=2)
    y += 26

    # Highlights
    draw.text((96, y), "ĐIỂM NÓNG SÁNG NAY", font=font_section, fill=(56, 189, 248))
    y += 42
    for idx, bullet in enumerate(pack.card_highlights[:3], start=1):
        wrapped = _wrap_text(draw, f"{idx}. {bullet}", font_bullet, max_width=888, max_lines=2)
        for line in wrapped:
            draw.text((96, y), line, font=font_bullet, fill=(226, 232, 240))
            y += 38
        y += 14

    # Deal Spotlight Card at bottom
    if pack.deal_spotlights:
        deal = pack.deal_spotlights[0]
        box_top = max(y + 14, 718)
        box_bottom = 934
        draw.rounded_rectangle(
            [(96, box_top), (width - 96, box_bottom)],
            radius=22,
            fill=(15, 23, 42),
            outline=(56, 189, 248),
            width=2,
        )
        draw.text((126, box_top + 20), "DEAL LỌC KỸ HÔM NAY", font=font_section, fill=(74, 222, 128))
        dy = box_top + 56
        for line in _wrap_text(draw, deal.title, font_deal_title, max_width=820, max_lines=2):
            draw.text((126, dy), line, font=font_deal_title, fill=(248, 250, 252))
            dy += 36

        price_line = (
            f"{deal.sale_price_display}  (-{deal.discount_pct}%)"
            if deal.discount_pct > 0
            else f"{deal.sale_price_display}  (Giá ưu đãi)"
        )
        draw.text((126, box_bottom - 58), price_line, font=font_price, fill=(74, 222, 128))

    # Footer
    footer_text = f"Telegram: {brand.telegram_handle}   |   Threads: {brand.threads_handle}"
    draw.text((96, height - 102), footer_text, font=font_footer, fill=(148, 163, 184))

    img.save(output_path, format="PNG", optimize=True)
    logger.info("Generated visual card: %s", output_path)
    return output_path
