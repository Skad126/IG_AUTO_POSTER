"""主流程:抓投稿 → 內容檢查 → 排版 → 審核 → 發文。"""

from __future__ import annotations

import io
import re
import threading
import time
import traceback
import urllib.request
from datetime import datetime
from pathlib import Path

from PIL import Image

from .ai import AIError, DeepSeekJudge
from .caption import build_caption
from .console import log, setup_stdio
from .config import resolve
from .notify import push_new_submission
from .publish import run_publish_cycle
from .render import render_post
from .sources import Submission, fetch_submissions
from .state import Store

PUBLISH_INTERVAL = 30


def normalize(text: str) -> str:
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    text = "\n".join(line.strip() for line in text.split("\n"))
    while "\n\n\n" in text:
        text = text.replace("\n\n\n", "\n\n")
    return text.strip()


def moderate(text: str, cfg: dict) -> tuple[bool, str]:
    rules = cfg.get("moderation", {})
    stripped = text.strip()
    if len(stripped) < int(rules.get("min_chars", 1)):
        return False, f"內容太短({len(stripped)} 字)"
    if len(stripped) > int(rules.get("max_chars", 10000)):
        return False, f"內容太長({len(stripped)} 字)"
    lowered = stripped.lower()
    for word in rules.get("blocked_words") or []:
        if str(word).strip() and str(word).lower() in lowered:
            return False, f"包含禁用詞:{word}"
    return True, ""


def evaluate(
    text: str,
    cfg: dict,
    author: str = "",
    submitted_at: datetime | None = None,
    store: Store | None = None,
) -> tuple[bool, str]:
    """投稿檢查:長度、禁用詞、封鎖作者、連結、必含關鍵字、投稿時間、重複投稿。

    回傳 (是否通過, 原因);原因會直接顯示在審核台的「已略過」紀錄上。
    所有規則都在 config.json 的 moderation 區塊,值為 0/空/False 即代表不啟用。
    """
    rules = cfg.get("moderation", {}) or {}
    stripped = (text or "").strip()
    min_chars = int(rules.get("min_chars", 1) or 0)
    max_chars = int(rules.get("max_chars", 10000) or 10000)
    if len(stripped) < min_chars:
        return False, f"內容太短({len(stripped)} 字,至少要 {min_chars} 字)"
    if len(stripped) > max_chars:
        return False, f"內容太長({len(stripped)} 字,上限 {max_chars} 字)"

    lowered = stripped.lower()
    for word in rules.get("blocked_words") or []:
        if str(word).strip() and str(word).strip().lower() in lowered:
            return False, f"包含禁用詞:{word}"

    author_key = (author or "").strip().lower()
    for blocked in rules.get("blocked_authors") or []:
        if str(blocked).strip() and str(blocked).strip().lower() == author_key:
            return False, f"投稿者在封鎖名單:{author}"

    if rules.get("skip_links") and re.search(r"https?://|www\.", stripped, re.IGNORECASE):
        return False, "內容包含連結"

    for keyword in rules.get("require_keywords") or []:
        word = str(keyword).strip()
        if word and word.lower() not in lowered:
            return False, f"缺少必要關鍵字:{word}"

    older_than = float(rules.get("skip_if_older_than_hours", 0) or 0)
    if older_than > 0 and submitted_at is not None:
        age_hours = (datetime.now() - submitted_at).total_seconds() / 3600
        if age_hours > older_than:
            return False, f"投稿時間超過 {older_than:g} 小時({age_hours:.1f} 小時前)"

    if rules.get("skip_duplicates", True) and store is not None and store.text_seen(stripped):
        return False, "重複投稿(同樣的內容已經處理過)"
    return True, ""


def download_image(url: str, timeout: int = 60) -> Image.Image | None:
    if not url:
        return None
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 auto-post/0.1"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read()
        if b"<html" in data[:512].lower() and b"confirm=" in data[:4000]:
            # Google Drive 大檔需要確認 token
            import re

            match = re.search(rb'confirm=([0-9A-Za-z_\-]+)', data[:4000])
            if match:
                sep = "&" if "?" in url else "?"
                req2 = urllib.request.Request(
                    f"{url}{sep}confirm={match.group(1).decode()}", headers={"User-Agent": "Mozilla/5.0"}
                )
                with urllib.request.urlopen(req2, timeout=timeout) as resp2:
                    data = resp2.read()
        return Image.open(io.BytesIO(data)).convert("RGB")
    except Exception:  # noqa: BLE001 - 附圖失敗不應阻斷整個流程
        return None


class Pipeline:
    def __init__(self, cfg: dict, store: Store):
        self.cfg = cfg
        self.store = store
        self._publish_lock = threading.Lock()

    def _judge_with_ai(self, text: str, author: str) -> tuple[str, str]:
        """呼叫 DeepSeek 先審一次;沒開或出錯都不會擋住投稿。"""
        judge = DeepSeekJudge(self.cfg)
        if not judge.enabled:
            return "", ""
        try:
            verdict = judge.judge(text, author)
        except AIError as exc:
            log(f"[ai] 無法判定,改由人工審核:{exc}")
            return "error", str(exc)[:200]
        return verdict["decision"], verdict["reason"] or "AI 未提供原因"

    # ---------- 投稿處理 ----------
    def process_submission(self, sub: Submission) -> dict:
        text = normalize(sub.text)
        stamp = sub.stamp or (
            sub.submitted_at.isoformat(timespec="seconds") if sub.submitted_at else ""
        )
        ok, reason = evaluate(text, self.cfg, sub.author, sub.submitted_at, self.store)
        if not ok:
            post_id = self.store.add_submission(
                sub.external_id, sub.author, text, sub.image_url, sub.raw, submitted_at=stamp
            )
            if post_id:
                self.store.set_status(post_id, "skipped", error=reason)
            return {"added": bool(post_id), "post_id": post_id, "reason": reason}

        post_id = self.store.add_submission(
            sub.external_id, sub.author, text, sub.image_url, sub.raw, submitted_at=stamp
        )
        if not post_id:
            return {"added": False, "post_id": None, "reason": "已處理過"}

        ai_decision, ai_reason = self._judge_with_ai(text, sub.author)
        if ai_decision:
            self.store.set_ai(post_id, ai_decision, ai_reason)

        rules = self.cfg.get("moderation", {}) or {}
        auto_reject = bool((self.cfg.get("ai") or {}).get("auto_reject", True))
        if ai_decision == "reject" and auto_reject:
            self.store.set_status(post_id, "skipped", error=f"AI 退回:{ai_reason}")
            push_new_submission(self.store.get(post_id) or {}, self.cfg)
            return {"added": True, "post_id": post_id, "reason": f"AI 退回:{ai_reason}"}

        caption = build_caption(text, sub.author, self.cfg)
        background = None
        if self.cfg["template"].get("use_submission_image") and sub.image_url:
            background = download_image(sub.image_url)

        try:
            image_path = render_post(text, sub.author, self.cfg, filename=f"post-{post_id}", background=background)
        except Exception as exc:  # noqa: BLE001
            self.store.set_status(post_id, "failed", error=f"排版失敗:{exc}")
            return {"added": True, "post_id": post_id, "reason": f"排版失敗:{exc}"}

        self.store.update(post_id, image_path=str(image_path), caption=caption)

        auto_approve = bool((self.cfg.get("ai") or {}).get("auto_approve", False))
        if ai_decision == "approve" and auto_approve and not rules.get("require_review", True):
            self.store.set_status(post_id, "approved", error="")
            return {"added": True, "post_id": post_id, "reason": f"AI 通過:{ai_reason}"}

        self.store.set_status(post_id, "pending", error="")
        push_new_submission(self.store.get(post_id) or {}, self.cfg)
        label = f"AI 建議可發:{ai_reason}" if ai_decision == "approve" else ("ok")
        return {"added": True, "post_id": post_id, "reason": label}

    def poll_once(self, verbose: bool = True) -> list[dict]:
        subs = fetch_submissions(self.cfg)
        initialized = self.store.get_meta("initialized") == "1"
        skip_existing = bool(self.cfg["source"].get("skip_existing", True))

        if not initialized and skip_existing and subs:
            kept = 0
            for sub in subs:
                if self.store.by_external_id(sub.external_id):
                    continue
                if self.store.is_tombstoned(sub.external_id):
                    continue
                text = normalize(sub.text)
                stamp = sub.stamp or (
                    sub.submitted_at.isoformat(timespec="seconds")
                    if sub.submitted_at
                    else ""
                )
                post_id = self.store.add_submission(
                    sub.external_id, sub.author, text, sub.image_url, sub.raw, submitted_at=stamp
                )
                if post_id:
                    self.store.set_status(post_id, "skipped", error="啟動前的舊投稿")
                kept += 1
            self.store.set_meta("initialized", "1")
            if verbose:
                log(f"[poll] 首次啟動:略過 {kept} 筆既有投稿,之後的新投稿才會進入流程")
            return []

        results = []
        for sub in subs:
            if self.store.by_external_id(sub.external_id):
                continue
            if self.store.is_tombstoned(sub.external_id):
                if verbose:
                    log(f"[poll] 跳過已封存的投稿:{sub.author or '匿名'}")
                continue
            result = self.process_submission(sub)
            results.append(result)
            if verbose and result["added"]:
                status = "排入審核" if result["reason"] == "ok" else result["reason"]
                log(f"[poll] 新投稿 #{result['post_id']} — {sub.author or '匿名'}:{status}")
        self.store.set_meta("initialized", "1")
        if verbose and not results:
            log("[poll] 沒有新投稿")
        return results

    # ---------- 發文 ----------
    def publish_now(self, post_id: int | None = None) -> None:
        with self._publish_lock:
            try:
                run_publish_cycle(self.cfg, self.store)
            except Exception as exc:  # noqa: BLE001
                log(f"[publish] 未預期錯誤:{exc}")
                traceback.print_exc()

    def run_forever(self) -> None:
        setup_stdio()  # 背景服務的輸出可能被導到非 UTF-8 的地方
        interval = max(30, int(self.cfg["source"].get("poll_seconds", 180)))
        stuck = self.store.recover_posting()
        if stuck:
            log(f"[run] 有 {stuck} 筆上次發文被中斷,已標成失敗,可在審核台按「重新發布」")
        log(f"[run] 開始監控投稿,每 {interval} 秒檢查一次(按 Ctrl+C 停止)")
        last_publish = 0.0
        last_error = ""  # 同一個錯誤只印一次,避免日誌被洗版
        try:
            self.poll_once()
        except Exception as exc:  # noqa: BLE001
            last_error = str(exc)
            log(f"[run] 第一次抓取失敗,會繼續重試:{exc}")
        while True:
            try:
                time.sleep(interval)
                self.poll_once()
                if last_error:
                    log("[run] 已經可以正常抓取投稿了")
                    last_error = ""
                if time.time() - last_publish > PUBLISH_INTERVAL:
                    self.publish_now()
                    last_publish = time.time()
            except KeyboardInterrupt:
                log("\n[run] 已停止")
                return
            except Exception as exc:  # noqa: BLE001 - 排程不應因單次錯誤中斷
                message = str(exc)
                if message != last_error:
                    log(f"[run] 發生錯誤,將於下一輪重試:{message}")
                    last_error = message
                time.sleep(min(60, interval))
