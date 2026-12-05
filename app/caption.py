"""產生 IG 貼文文案(含 hashtag、署名)。"""

from __future__ import annotations

import re


def normalize_text(text: str) -> str:
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def build_caption(text: str, author: str, cfg: dict) -> str:
    ccfg = cfg.get("caption", {})
    body = normalize_text(text)
    author = (author or "").strip()

    author_line_cfg = str(ccfg.get("author_line", "")).strip()
    author_line = author_line_cfg.format(author=author) if author and author_line_cfg else ""

    tags = [t if str(t).startswith("#") else f"#{t}" for t in (ccfg.get("hashtags") or [])]
    hashtags = " ".join(tags)

    template = str(ccfg.get("template") or "{text}\n\n{author_line}\n\n{hashtags}")
    caption = template.format(text=body, author=author, author_line=author_line, hashtags=hashtags)

    caption = re.sub(r"[ \t]+\n", "\n", caption)
    caption = re.sub(r"\n{3,}", "\n\n", caption).strip()

    max_len = int(ccfg.get("max_length", 2200))
    if len(caption) > max_len:
        trimmed = caption[: max_len - 1].rstrip()
        caption = trimmed + "…"
    return caption
