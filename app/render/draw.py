"""以 Pillow 將文字排版到模板圖上。

重點功能:
* 中文斷行:逐字量測寬度,並遵守避頭尾規則(標點不落在行首、開括號不落在行尾)。
* 自動字級:從設定的最大字級往下試,直到文字完整塞進文字框。
* 垂直置中:多行文字整體在文字框內居中,視覺較平衡。
* 模板圖尺寸與畫布不同時,以等比 cover 方式裁切填滿。
"""

from __future__ import annotations

import copy
import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Iterable

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from ..config import resolve

# 不能出現在行首的字元(避頭)
NO_LINE_START = set("。，、；：？！）」』】》〉…—～·,.!?;:%)]}%")
# 不能出現在行尾的字元(避尾)
NO_LINE_END = set("（「『【《〈([{")
CJK_RE = re.compile(r"[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef\u3000-\u303f]")
# emoji 與其修飾字元(膚色、ZWJ、變體選擇符、keycap)
EMOJI_RE = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U00002B00-\U00002BFF"
    "\U0001F3FB-\U0001F3FF\U0000200D\U0000FE0F\U000020E3\U000024C2\U00002139]"
)
EMOJI_FONTS = [
    "C:/Windows/Fonts/seguiemj.ttf",
    "C:/Windows/Fonts/seguisym.ttf",
    "/System/Library/Fonts/Apple Color Emoji.ttc",
    "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf",
    "/usr/share/fonts/noto/NotoColorEmoji.ttf",
    "/usr/share/fonts/truetype/ancient-scripts/Symbola_hint.ttf",
]

# NotoColorEmoji / Apple Color Emoji 這類點陣字型只支援固定字級(strike),
# 用其他字級開啟會丟 OSError,所以先找出它支援的 strike,再縮放繪製。
EMOJI_STRIKES = (109, 137, 96, 64, 48, 32, 20)

FONT_FALLBACKS = [
    # Windows
    "C:/Windows/Fonts/msjhbd.ttc",
    "C:/Windows/Fonts/msjh.ttc",
    "C:/Windows/Fonts/NotoSansTC-VF.ttf",
    "C:/Windows/Fonts/msyhbd.ttc",
    # macOS
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/Supplemental/Songti.ttc",
    # Linux(Debian/Ubuntu 的 fonts-noto-cjk / fonts-wqy-zenhei)
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/truetype/arphic/uming.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]


def _rgba(color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    c = (color or "#000000").strip().lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    try:
        r, g, b = (int(c[i : i + 2], 16) for i in (0, 2, 4))
    except (ValueError, IndexError):
        r, g, b = 0, 0, 0
    return (r, g, b, alpha)


@lru_cache(maxsize=512)
def load_font(path: str, size: int, index: int = 0) -> ImageFont.FreeTypeFont:
    candidates = [path] + FONT_FALLBACKS
    for candidate in candidates:
        try:
            return ImageFont.truetype(candidate, size=size, index=index)
        except (OSError, ValueError):
            continue
    return ImageFont.load_default(size=size)


_measure_draw = ImageDraw.Draw(Image.new("RGB", (8, 8)))


@lru_cache(maxsize=256)
def load_emoji_font(size: int) -> ImageFont.FreeTypeFont | None:
    """找一個有彩色 emoji 的字型;找不到就回 None(退回主字型)。"""
    for candidate in EMOJI_FONTS:
        if not Path(candidate).exists():
            continue
        try:
            return ImageFont.truetype(candidate, size=size)
        except (OSError, ValueError):
            continue
    return None


@lru_cache(maxsize=8)
def _emoji_bitmap_base() -> tuple[ImageFont.FreeTypeFont | None, int]:
    """回傳 (點陣 emoji 字型, 它的 strike 大小);沒有可用字型回 (None, 0)。"""
    for candidate in EMOJI_FONTS:
        if not Path(candidate).exists():
            continue
        for strike in EMOJI_STRIKES:
            try:
                return ImageFont.truetype(candidate, strike), strike
            except (OSError, ValueError):
                continue
    return None, 0


def _emoji_bitmap_length(run: str, size: int) -> float:
    base, strike = _emoji_bitmap_base()
    if base is None or not strike or size <= 0:
        return 0.0
    return base.getlength(run) * (size / float(strike))


def split_runs(text: str) -> list[tuple[str, bool]]:
    """把字串切成 [(片段, 是否 emoji)] 的序列,方便換字型繪製。"""
    runs: list[tuple[str, bool]] = []
    buf = ""
    buf_is_emoji = False
    for ch in str(text or ""):
        is_emoji = bool(EMOJI_RE.match(ch))
        if buf and is_emoji != buf_is_emoji:
            runs.append((buf, buf_is_emoji))
            buf = ""
        buf += ch
        buf_is_emoji = is_emoji
    if buf:
        runs.append((buf, buf_is_emoji))
    return runs


def measure_text(
    text: str,
    font: ImageFont.FreeTypeFont,
    emoji_font: ImageFont.FreeTypeFont | None = None,
) -> float:
    """寬度量測;emoji 用 emoji 字型的字寬,其餘用主字型。"""
    raw = str(text or "")
    if not EMOJI_RE.search(raw):
        return _measure_draw.textlength(raw, font=font)
    size = int(getattr(font, "size", 0) or 0)
    total = 0.0
    for run, is_emoji in split_runs(raw):
        if not is_emoji:
            total += _measure_draw.textlength(run, font=font)
        elif emoji_font is not None:
            total += emoji_font.getlength(run)
        else:
            total += _emoji_bitmap_length(run, size) or _measure_draw.textlength(run, font=font)
    return total


def _text_width(text: str, font: ImageFont.FreeTypeFont) -> float:
    return _measure_draw.textlength(text, font=font)


def _tokenize(paragraph: str) -> list[str]:
    """把段落切成「不可再分的排版單位」:中文單字、英文單字、空白。"""
    tokens: list[str] = []
    buf = ""
    for ch in paragraph:
        if EMOJI_RE.match(ch):
            if buf:
                tokens.append(buf)
                buf = ""
            if tokens and tokens[-1] and EMOJI_RE.match(tokens[-1][0]):
                if not tokens[-1].startswith(" "):
                    tokens[-1] = tokens[-1] + ch
                    continue
            tokens.append(ch)
        elif CJK_RE.match(ch) or ch in " \t":
            if buf:
                tokens.append(buf)
                buf = ""
            tokens.append(ch)
        elif ch in "-–/":
            buf += ch
            tokens.append(buf)
            buf = ""
        else:
            buf += ch
    if buf:
        tokens.append(buf)
    return tokens


def wrap_text(
    text: str,
    font: ImageFont.FreeTypeFont,
    max_width: float,
    emoji_font: ImageFont.FreeTypeFont | None = None,
) -> list[str]:
    """依寬度斷行,回傳行字串清單(保留原始換行)。"""
    lines: list[str] = []
    for paragraph in str(text).replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        paragraph = paragraph.strip()
        if not paragraph:
            lines.append("")
            continue
        current = ""
        for token in _tokenize(paragraph):
            if token == " " and not current:
                continue
            candidate = current + token
            if current and measure_text(candidate.rstrip(), font, emoji_font) > max_width:
                # 避頭:標點不落在行首時,硬塞回上一行
                if token[0] in NO_LINE_START:
                    lines.append(candidate.rstrip())
                    current = ""
                    continue
                # 避尾:開括號不落在行尾時,帶到下一行
                stripped = current.rstrip()
                if stripped and stripped[-1] in NO_LINE_END:
                    lines.append(stripped[:-1].rstrip())
                    current = stripped[-1] + ("" if token == " " else token)
                else:
                    lines.append(stripped)
                    current = "" if token == " " else token
            else:
                current = candidate
        if current.strip():
            lines.append(current.rstrip())
    # 移除頭尾多餘空行
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return lines


def line_heights(lines: list[str], line_height: float, blank_ratio: float = 0.5) -> list[float]:
    """空行只佔半個行高,段落間距看起來比較自然。"""
    return [line_height if line.strip() else line_height * blank_ratio for line in lines]


def truncate_text(
    text: str,
    font: ImageFont.FreeTypeFont,
    box_width: int,
    box_height: int,
    line_spacing: float,
    emoji_font: ImageFont.FreeTypeFont | None = None,
) -> tuple[str, list[str]]:
    """文字太長時,盡量停在句末截斷,避免半句話加省略號。"""
    terminators = "。!?…"

    def measure(t: str) -> tuple[bool, list[str]]:
        lines = wrap_text(t, font, box_width, emoji_font)
        height = sum(line_heights(lines, font.size * line_spacing))
        return height <= box_height, lines

    ok, lines = measure(text)
    if ok:
        return text, lines

    body = text
    while body:
        idx = max(body.rfind(ch) for ch in terminators)
        if idx > 0:
            body = body[: idx + 1].rstrip()
            ok, lines = measure(body)
            if ok:
                return body, lines
            continue
        body = body[:-8].rstrip() if len(body) > 8 else ""
        candidate = body + "…"
        ok, lines = measure(candidate)
        if ok:
            return candidate, lines
    return "", []


def fit_text(
    text: str,
    font_path: str,
    box_width: int,
    box_height: int,
    size_min: int,
    size_max: int,
    line_spacing: float,
    font_index: int = 0,
) -> tuple[ImageFont.FreeTypeFont, list[str], float]:
    """找出能完整放入文字框的最大字級。"""
    best: tuple[ImageFont.FreeTypeFont, list[str], float] | None = None
    size = int(size_max)
    while size >= int(size_min):
        font = load_font(font_path, size, font_index)
        emoji_font = load_emoji_font(size)
        lines = wrap_text(text, font, box_width, emoji_font)
        line_height = size * line_spacing
        total = sum(line_heights(lines, line_height)) or line_height
        widest = max((measure_text(line, font, emoji_font) for line in lines), default=0)
        if total <= box_height and widest <= box_width:
            return font, lines, line_height
        best = (font, lines, line_height)  # 記住目前(越來越小)的結果
        size -= 2
    assert best is not None
    font, lines, line_height = best
    if sum(line_heights(lines, line_height)) > box_height:
        cut_text, cut_lines = truncate_text(
            text, font, box_width, box_height, line_spacing, load_emoji_font(font.size)
        )
        if cut_lines:
            return font, cut_lines, line_height
    return font, lines, line_height


def fit_lines(
    lines: list[str],
    font_path: str,
    box_width: int,
    box_height: int,
    size_min: int,
    size_max: int,
    line_spacing: float,
    font_index: int = 0,
) -> tuple[ImageFont.FreeTypeFont, list[str], float]:
    """行已經固定(例如 AI 斷好行),只找出塞得進文字框的最大字級。"""
    size = int(size_max)
    while size >= int(size_min):
        font = load_font(font_path, size, font_index)
        emoji_font = load_emoji_font(size)
        line_height = size * line_spacing
        widest = max((measure_text(line, font, emoji_font) for line in lines), default=0)
        total = sum(line_heights(lines, line_height)) or line_height
        if widest <= box_width and total <= box_height:
            return font, list(lines), line_height
        size -= 2
    font = load_font(font_path, int(size_min), font_index)
    return font, list(lines), int(size_min) * line_spacing


def _cover_resize(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    target_w, target_h = size
    src_w, src_h = img.size
    scale = max(target_w / src_w, target_h / src_h)
    new_size = (max(target_w, int(src_w * scale + 0.5)), max(target_h, int(src_h * scale + 0.5)))
    resized = img.resize(new_size, Image.LANCZOS)
    left = (resized.width - target_w) // 2
    top = (resized.height - target_h) // 2
    return resized.crop((left, top, left + target_w, top + target_h))


def _soften_background(img: Image.Image) -> Image.Image:
    """投稿附圖當背景時,稍微壓暗以確保文字可讀。"""
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 90))
    return Image.alpha_composite(img.convert("RGBA"), overlay)


def ensure_template(cfg: dict) -> Path:
    """模板圖不存在時,自動生成一張簡潔的預設模板。"""
    path = resolve(cfg["template"]["image"])
    if path.exists():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    width = int(cfg["template"]["canvas"]["width"])
    height = int(cfg["template"]["canvas"]["height"])

    base = Image.new("RGB", (width, height), "#FBF3E9")
    grad = Image.new("L", (1, height))
    for y in range(height):
        grad.putpixel((0, y), int(255 - 55 * (y / max(1, height - 1))))
    tint = Image.new("RGB", (width, height), "#F0DFCB")
    base = Image.composite(tint, base, grad.resize((width, height), Image.BILINEAR))

    d = ImageDraw.Draw(base, "RGBA")
    d.rounded_rectangle(
        (70, 70, width - 70, height - 70),
        radius=48,
        fill=(255, 255, 255, 235),
        outline=(214, 190, 160, 255),
        width=3,
    )
    d.line((190, 260, 230, 260), fill=(198, 154, 108, 255), width=6)
    d.ellipse((240, 256, 248, 264), fill=(198, 154, 108, 255))
    base.save(path, format="PNG")
    return path


def _paste_scaled_emoji(
    image: Image.Image,
    run: str,
    x: float,
    y: float,
    size: int,
    fill,
) -> bool:
    """把點陣 emoji 字型的字圖縮放到指定字級後貼上(NotoColorEmoji 用)。"""
    base, strike = _emoji_bitmap_base()
    if base is None or not strike or size <= 0:
        return False
    scale = size / float(strike)
    pad = 6
    raw_w = int(round(base.getlength(run))) + pad * 2
    raw_h = int(round(strike * 1.32))
    if raw_w <= 0 or raw_h <= 0:
        return False
    tile = Image.new("RGBA", (raw_w, raw_h), (0, 0, 0, 0))
    try:
        ImageDraw.Draw(tile).text(
            (pad, 0), run, font=base, fill=fill, embedded_color=True
        )
    except (ValueError, OSError):
        try:
            ImageDraw.Draw(tile).text((pad, 0), run, font=base, fill=fill)
        except (ValueError, OSError):
            return False
    target_w = max(1, int(round(raw_w * scale)))
    target_h = max(1, int(round(raw_h * scale)))
    tile = tile.resize((target_w, target_h), Image.LANCZOS)
    # 點陣字型的字圖通常貼齊字框頂端,稍微上移才會跟文字基線對齊
    top = int(round(y - size * 0.10))
    image.paste(tile, (int(round(x)) - int(pad * scale), top), tile)
    return True


def _draw_run_line(
    image: Image.Image,
    draw: ImageDraw.ImageDraw,
    line: str,
    x: float,
    y: float,
    font: ImageFont.FreeTypeFont,
    emoji_font: ImageFont.FreeTypeFont | None,
    fill,
    anchor: str,
    stroke_width: int = 0,
    stroke_fill=None,
) -> None:
    """逐段繪製:中文用主字型、emoji 用彩色 emoji 字型。"""
    if not EMOJI_RE.search(line):
        draw.text(
            (x, y), line, font=font, fill=fill, anchor=anchor,
            stroke_width=stroke_width, stroke_fill=stroke_fill,
        )
        return

    total = measure_text(line, font, emoji_font)
    if anchor[0] == "m":
        cursor = x - total / 2
    elif anchor[0] == "r":
        cursor = x - total
    else:
        cursor = x
    size = int(getattr(font, "size", 0) or 0)
    for run, is_emoji in split_runs(line):
        if is_emoji:
            drawn = False
            if emoji_font is not None:
                try:
                    draw.text(
                        (cursor, y), run, font=emoji_font, fill=fill,
                        anchor="l" + anchor[1:], embedded_color=True,
                    )
                    drawn = True
                except (ValueError, OSError):
                    drawn = False
            if not drawn:
                drawn = _paste_scaled_emoji(image, run, cursor, y, size, fill)
            if not drawn:
                draw.text((cursor, y), run, font=font, fill=fill, anchor="l" + anchor[1:])
        else:
            kwargs = {"font": font, "fill": fill, "anchor": "l" + anchor[1:]}
            if stroke_width:
                kwargs["stroke_width"] = stroke_width
                kwargs["stroke_fill"] = stroke_fill
            draw.text((cursor, y), run, **kwargs)
        cursor += measure_text(run, font, emoji_font)


def compose(
    text: str,
    author: str,
    cfg: dict,
    background: Image.Image | None = None,
    lines: list[str] | None = None,
) -> Image.Image:
    tpl = cfg["template"]
    width = int(tpl["canvas"]["width"])
    height = int(tpl["canvas"]["height"])

    if background is not None:
        canvas = _soften_background(_cover_resize(background, (width, height)))
    else:
        template_path = ensure_template(cfg)
        canvas = Image.open(template_path).convert("RGBA")
        if canvas.size != (width, height):
            canvas = _cover_resize(canvas, (width, height))

    box = tpl["text_box"]
    margin = int(tpl.get("safe_margin", 40))
    box_x = int(box["x"])
    box_y = int(box["y"])
    box_w = min(int(box["width"]), width - box_x - margin)
    box_h = min(int(box["height"]), height - box_y - margin)

    size_cfg = tpl["font_size"]
    spacing = float(tpl.get("line_spacing", 1.4))
    if lines:
        font, lines, line_height = fit_lines(
            lines,
            tpl["font"],
            box_w,
            box_h,
            int(size_cfg["min"]),
            int(size_cfg["max"]),
            spacing,
        )
    else:
        font, lines, line_height = fit_text(
            text,
            tpl["font"],
            box_w,
            box_h,
            int(size_cfg["min"]),
            int(size_cfg["max"]),
            spacing,
        )

    emoji_font = load_emoji_font(font.size)
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    align = str(tpl.get("align", "center")).lower()
    if align == "left":
        anchor, x_pos = "lt", box_x
    elif align == "right":
        anchor, x_pos = "rt", box_x + box_w
    else:
        anchor, x_pos = "mt", box_x + box_w / 2

    total_height = sum(line_heights(lines, line_height))
    y = box_y + max(0.0, (box_h - total_height) / 2)

    color = _rgba(tpl.get("color", "#2B2B2B"))
    stroke = tpl.get("stroke", {})
    stroke_w = int(stroke.get("width", 0)) if stroke.get("enabled") else 0
    stroke_fill = _rgba(stroke.get("color", "#FFFFFF")) if stroke_w else None
    shadow = tpl.get("shadow", {})
    shadow_on = bool(shadow.get("enabled"))
    shadow_color = _rgba(shadow.get("color", "#000000"), int(shadow.get("alpha", 120)))
    shadow_dx, shadow_dy = (shadow.get("offset") or [0, 2])[:2]

    for line, height in zip(lines, line_heights(lines, line_height)):
        if line.strip():
            if shadow_on:
                _draw_run_line(
                    layer, draw, line, x_pos + shadow_dx, y + shadow_dy,
                    font, emoji_font, shadow_color, anchor,
                )
            _draw_run_line(
                layer, draw, line, x_pos, y, font, emoji_font,
                color, anchor, stroke_w, stroke_fill,
            )
        y += height

    canvas = Image.alpha_composite(canvas, layer)

    overlay_draw = ImageDraw.Draw(canvas)
    author_cfg = tpl.get("author", {})
    if author_cfg.get("enabled") and author.strip():
        a_font = load_font(tpl["font"], int(author_cfg.get("size", 30)))
        label = f"{author_cfg.get('prefix', '')}{author.strip()}"
        overlay_draw.text(
            (width / 2, int(author_cfg.get("y", height - 380))),
            label,
            font=a_font,
            fill=_rgba(author_cfg.get("color", "#9A9A9A")),
            anchor="mt",
        )

    wm = tpl.get("watermark", {})
    if wm.get("enabled") and wm.get("text"):
        wm_font = load_font(tpl["font"], int(wm.get("size", 26)))
        overlay_draw.text(
            (width / 2, int(wm.get("y", height - 120))),
            str(wm["text"]),
            font=wm_font,
            fill=_rgba(wm.get("color", "#B5B5B5")),
            anchor="mt",
        )

    return canvas


def with_layout(cfg: dict, layout: dict | None) -> dict:
    """回傳套用「單篇手動排版」的設定副本:文字框位置/大小、字級上限。"""
    if not layout:
        return cfg
    new = copy.deepcopy(cfg)
    tpl = new.setdefault("template", {})
    box = tpl.setdefault("text_box", {})
    for key in ("x", "y", "width", "height"):
        value = layout.get(key)
        if value in (None, ""):
            continue
        try:
            box[key] = int(round(float(value)))
        except (TypeError, ValueError):
            continue
    font_max = layout.get("font_max")
    if font_max not in (None, ""):
        try:
            tpl.setdefault("font_size", {})["max"] = int(round(float(font_max)))
        except (TypeError, ValueError):
            pass
    align = layout.get("align")
    if align in ("left", "center", "right"):
        tpl["align"] = align
    return new


def guess_capacity(cfg: dict, text: str) -> int:
    """估算這個文字框一行大約放得下幾個字(給 AI 斷行用)。"""
    tpl = cfg["template"]
    box = tpl["text_box"]
    box_w = int(box["width"])
    size_cfg = tpl["font_size"]
    text = text or ""
    if not text.strip():
        return 0
    font, _, _ = fit_text(
        text,
        tpl["font"],
        box_w,
        int(box["height"]),
        int(size_cfg["min"]),
        int(size_cfg["max"]),
        float(tpl.get("line_spacing", 1.4)),
    )
    size = max(1, int(getattr(font, "size", 0) or 1))
    return max(1, int(box_w // size))


GLUE_PREFIX = "嘅咗喺係唔啲咩乜噉咁呀啦喇嘛呢吧吓親緊住過埋"
OPEN_TAIL = "「（(『【《〈("


def glue_units(units: list[str]) -> list[str]:
    """把「嘅、咗、唔…」這種助詞黏回前一個單位,避免斷在詞中間。"""
    glued: list[str] = []
    for unit in units:
        if not unit:
            continue
        if glued and (unit[0] in GLUE_PREFIX or glued[-1][-1] in OPEN_TAIL):
            glued[-1] = glued[-1] + unit
            continue
        glued.append(unit)
    return glued


def pack_units(
    units: list[str],
    font: ImageFont.FreeTypeFont,
    box_width: int,
    emoji_font: ImageFont.FreeTypeFont | None = None,
) -> list[str]:
    """把不可拆的語意單位盡量塞滿每一行;單位本身比一行還寬才拆字。"""
    lines: list[str] = []
    current = ""
    for unit in units:
        if not unit:
            continue
        candidate = current + unit
        if measure_text(candidate, font, emoji_font) <= box_width:
            current = candidate
            continue
        if current:
            lines.append(current)
            current = ""
        # 單位本身比一行還寬:寧可讓它自成一行(之後整體縮字),也不要拆詞
        if measure_text(unit, font, emoji_font) <= box_width:
            current = unit
        else:
            lines.append(unit)
    if current:
        lines.append(current)
    return lines


def ai_wrap(text: str, cfg: dict) -> list[str] | None:
    """請 AI 依詞義切單位再重排;沒開、沒金鑰或結果不合格時回 None。"""
    tpl = cfg.get("template") or {}
    if not tpl.get("ai_linebreak", True):
        return None
    if not (cfg.get("ai") or {}).get("enabled"):
        return None
    try:
        from ..linebreak import ai_units

        capacity = guess_capacity(cfg, text)
        if capacity < 4:
            return None
        units = ai_units(text, cfg, capacity)
        units = glue_units(units) if units else units
        if not units:
            return None
        box = tpl["text_box"]
        box_w = int(box["width"])
        size_cfg = tpl["font_size"]
        font, _, _ = fit_text(
            text,
            tpl["font"],
            box_w,
            int(box["height"]),
            int(size_cfg["min"]),
            int(size_cfg["max"]),
            float(tpl.get("line_spacing", 1.4)),
        )
        return pack_units(units, font, box_w, load_emoji_font(font.size))
    except Exception as exc:  # 任何意外都退回自動換行
        print(f"[linebreak] AI 斷行失敗,改用自動換行:{exc}")
        return None


def render_post(
    text: str,
    author: str,
    cfg: dict,
    out_dir: Path | str | None = None,
    filename: str | None = None,
    background: Image.Image | None = None,
    layout: dict | None = None,
    lines: list[str] | None = None,
) -> Path:
    out_root = Path(out_dir) if out_dir else resolve(cfg["storage"]["output_dir"])
    out_root.mkdir(parents=True, exist_ok=True)
    stem = filename or datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    path = out_root / f"{stem}.jpg"

    tcfg = with_layout(cfg, layout)
    if lines is None:
        lines = ai_wrap(text, tcfg)
    image = compose(text, author, tcfg, background=background, lines=lines)
    image.convert("RGB").save(path, format="JPEG", quality=92, optimize=True, progressive=True)
    return path
