"""從 Google 表單回覆(Google 試算表)讀取投稿。

使用「發布到網路 → CSV」的公開連結,不需要任何 API 金鑰,也不用開 Google Cloud 專案。
若之後需要讀取表單上傳的檔案,請見 README 的「附圖片投稿」章節。
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Iterator

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) auto-post/0.1"

TEXT_CANDIDATES = [
    "投稿內容", "投稿内容", "內容", "内容", "內文", "内文", "文字", "投稿",
    "message", "text", "content", "caption",
]
AUTHOR_CANDIDATES = [
    "暱稱", "昵稱", "昵称", "名稱", "名称", "名字", "稱呼", "称呼", "投稿者", "姓名",
    "name", "nickname", "author",
]
IMAGE_CANDIDATES = ["圖片", "图片", "照片", "附件", "image", "photo", "picture", "file"]
TIME_CANDIDATES = ["時間戳記", "时间戳记", "時間戳", "时间戳", "timestamp", "時間", "时间", "提交時間", "date"]


@dataclass
class Submission:
    external_id: str
    author: str
    text: str
    image_url: str = ""
    timestamp: str = ""
    row_index: int = 0
    raw: dict = field(default_factory=dict)
    submitted_at: datetime | None = None
    stamp: str = ""  # 內容識別碼用的時間字串(ISO 或原字串)


_TIME_PATTERNS = (
    # 2026-12-04 下午09:48:16 / 2026/12/4 9:48 / 2026-12-04T21:48:16
    re.compile(
        r"(?P<y>\d{4})[-/.](?P<m>\d{1,2})[-/.](?P<d>\d{1,2})"
        r"[ T]*(?P<ap>上午|下午|AM|PM|am|pm)?\s*"
        r"(?P<H>\d{1,2}):(?P<M>\d{2})(?::(?P<S>\d{2}))?"
    ),
    # 12/4/2026 21:48:16(美式格式)
    re.compile(
        r"(?P<m>\d{1,2})/(?P<d>\d{1,2})/(?P<y>\d{4})"
        r"[ T]*(?P<ap>上午|下午|AM|PM|am|pm)?\s*"
        r"(?P<H>\d{1,2}):(?P<M>\d{2})(?::(?P<S>\d{2}))?"
    ),
)


def parse_submitted_at(raw: str) -> datetime | None:
    """解析 Google 表單的時間戳記,認不出來就回傳 None。

    支援:2026-12-04 下午09:48:16、2026/12/4 上午 9:48、2026-12-04T21:48:16、
    12/4/2026 21:48:16、2026-12-04 21:48:16。
    """
    s = (raw or "").strip()
    if not s:
        return None
    for pattern in _TIME_PATTERNS:
        match = pattern.search(s)
        if not match:
            continue
        g = match.groupdict()
        try:
            hour = int(g["H"])
            minute = int(g["M"])
            second = int(g.get("S") or 0)
            marker = (g.get("ap") or "").strip().lower()
            if marker in ("下午", "pm") and hour < 12:
                hour += 12
            elif marker in ("上午", "am") and hour == 12:
                hour = 0
            return datetime(int(g["y"]), int(g["m"]), int(g["d"]), hour, minute, second)
        except (TypeError, ValueError):
            return None
    return None


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", (s or "")).lower()


def pick_column(headers: list[str], candidates: list[str], explicit: str = "") -> str | None:
    """依序:使用者指定 → 完全相符 → 包含關鍵字。"""
    if explicit:
        for h in headers:
            if _norm(h) == _norm(explicit):
                return h
        if explicit in headers:
            return explicit
        return None
    for h in headers:
        if _norm(h) in {_norm(c) for c in candidates}:
            return h
    for h in headers:
        for c in candidates:
            if _norm(c) in _norm(h):
                return h
    return None


def http_get(url: str, timeout: int = 30) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def fetch_csv(url: str, timeout: int = 30) -> str:
    if not url:
        raise ValueError("尚未設定 source.csv_url(Google 試算表的 CSV 發布連結)")
    # 本機檔案路徑(方便先用手寫 CSV 測試整個流程)
    if url.startswith("file://"):
        return Path(url[7:]).read_text(encoding="utf-8-sig")
    if "://" not in url:
        path = Path(url)
        if not path.exists():
            raise ValueError(
                f"找不到本機 CSV 檔:{path}\n"
                "若要用 Google 試算表,請填 https:// 開頭的 CSV 網址。"
            )
        return path.read_text(encoding="utf-8-sig")
    if "output=csv" not in url and "/pub" in url:
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}output=csv"
    data = http_get(url, timeout=timeout)
    return data.decode("utf-8-sig", errors="replace")


def normalize_drive_url(url: str) -> str:
    """把 Google Drive 分享連結轉成可直接下載的連結。"""
    if not url:
        return ""
    m = re.search(r"/file/d/([A-Za-z0-9_-]{10,})", url) or re.search(r"[?&]id=([A-Za-z0-9_-]{10,})", url)
    if m and "drive.google.com" in url:
        return f"https://drive.google.com/uc?export=download&id={m.group(1)}"
    return url


def look_like_image_link(value: str) -> bool:
    v = (value or "").strip()
    if not v:
        return False
    if re.search(r"\.(png|jpe?g|webp|gif)(\?|$)", v, re.I):
        return True
    return "drive.google.com" in v or "googleusercontent.com" in v


def parse_rows(csv_text: str) -> list[Submission]:
    reader = csv.DictReader(io.StringIO(csv_text), restkey="_extra")
    headers = [h.strip() for h in (reader.fieldnames or [])]
    if not headers:
        return []

    text_col = pick_column(headers, TEXT_CANDIDATES)
    author_col = pick_column(headers, AUTHOR_CANDIDATES)
    image_col = pick_column(headers, IMAGE_CANDIDATES)
    time_col = pick_column(headers, TIME_CANDIDATES)

    if text_col is None:
        raise ValueError(
            "找不到「投稿內容」欄位。請在 config.json 的 source.columns.text 指定正確的欄位名稱。"
            f"目前欄位:{headers}"
        )

    out: list[Submission] = []
    for idx, row in enumerate(reader, start=1):
        clean = {h: str(row.get(h) or "").strip() for h in headers}
        text = clean.get(text_col, "")
        if not text:
            continue
        author = clean.get(author_col, "") if author_col else ""
        image_url = ""
        if image_col:
            candidate = clean.get(image_col, "")
            if look_like_image_link(candidate):
                image_url = normalize_drive_url(candidate)
        timestamp = clean.get(time_col, "") if time_col else ""
        parsed_at = parse_submitted_at(timestamp)
        stamp = (
            parsed_at.isoformat(timespec="seconds")
            if parsed_at is not None
            else (timestamp or "").strip()
        )
        external_id = content_id(stamp, author, text)
        out.append(
            Submission(
                external_id=external_id,
                author=author,
                text=text,
                image_url=image_url,
                timestamp=timestamp,
                row_index=idx,
                raw=clean,
                submitted_at=parsed_at,
                stamp=stamp,
            )
        )
    return out


def content_id(
    stamp: str,
    author: str,
    text: str,
) -> str:
    """以「投稿時間 + 作者 + 內容」算出穩定識別碼。

    刻意不含列號:試算表插入/刪除任何一列都會讓列號整批位移,
    舊版把列號算進 id,導致同一筆投稿被抓成新投稿(略過或刪掉之後又冒出來)。
    """
    raw = f"{(stamp or '').strip()}|{author.strip()}|{text.strip()}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]


def fetch_submissions(cfg: dict) -> list[Submission]:
    src = cfg.get("source", {})
    csv_text = fetch_csv(src.get("csv_url", ""))
    subs = parse_rows(csv_text)
    # 舊資料在前,方便依序處理
    return subs
