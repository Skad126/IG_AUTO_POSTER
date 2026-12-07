"""用 AI 幫投稿文字斷行,讓每一行停在詞或意群的邊界。

為什麼需要:中文字沒有空格,程式只能「湊滿一行就換行」,很容易把
「陸運會」「唔係」「好唔好」這種詞硬生生切成兩行,讀起來卡卡的。

這裡請 DeepSeek 先讀懂句子,再決定在哪裡換行,規則:
- 只在詞、短語或句子的自然邊界換行,不拆詞
- 每行不超過指定的字數
- 一個字都不增刪改,emoji 也保留
- 標點不出現在行首

AI 沒開、沒金鑰、回應格式不對、字數不符時一律回 None,
呼叫端就會退回原本「按字數換行」的做法,不會因此發不出文。
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

from .ai import DEFAULT_BASE_URL, DEFAULT_MODEL, AIError

LINE_END_PUNCT = "。!?…,、;:)"  # 盡量讓行尾落在這些字之後
NO_LINE_START = "。,!?、;:）」』】》…%"


SYSTEM_PROMPT = """你是中文(包含粵語)的排版編輯。請把使用者的投稿文字切成「不可以被換行拆開的最小語意單位」。

規則(務必全部遵守):
1. 每個單位是一個完整的詞、短語或句子片段,例如「陸運會」「唔係」「好唔好」「大快活」「嗰一日」「我愛你」。
   絕對不可以把一個詞切成兩個單位。
2. 每個單位最多 {max_chars} 個字(中文字、英文字母、標點、emoji 都算 1 個);一般 2–{max_chars} 個字就好。
3. 不可以增加、刪除或修改任何文字;不可以改寫、簡化或修正錯字;emoji 原樣保留。
4. 全部單位依序接起來,必須跟原文一字不差(原文的換行位置請在該處切成新單位)。
5. 標點符號「。,!?、;:）」』】》…」要留在前一個單位的結尾,不要單獨變成一個單位。
6. 英文單字、數字、網址、hashtag 不可以被切斷。
7. 單位數量越少越好:能放進同一個單位就不要拆開。

只輸出 JSON,格式:{{"units": ["單位一", "單位二"]}}"""


def _endpoint(base_url: str) -> str:
    base = (base_url or DEFAULT_BASE_URL).rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions"


def _request(cfg: dict, text: str, max_chars: int) -> list[str] | None:
    ai = (cfg or {}).get("ai") or {}
    api_key = str(ai.get("api_key") or "").strip()
    if not api_key:
        return None

    payload = {
        "model": ai.get("model") or DEFAULT_MODEL,
        "temperature": 0.2,
        "max_tokens": 900,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT.format(max_chars=max_chars)},
            {"role": "user", "content": text},
        ],
    }
    request = urllib.request.Request(
        _endpoint(str(ai.get("base_url") or DEFAULT_BASE_URL)),
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=int(ai.get("timeout", 30))) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        raise AIError(f"API 回應 {exc.code}:{exc.read()[:200]!r}") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise AIError(f"連不上 {ai.get('base_url') or DEFAULT_BASE_URL}:{exc}") from exc

    content = (((data.get("choices") or [{}])[0].get("message") or {}).get("content")) or ""
    start, end = content.find("{"), content.rfind("}")
    if start < 0 or end < start:
        return None
    try:
        parsed = json.loads(content[start : end + 1])
    except json.JSONDecodeError:
        return None
    units = parsed.get("units")
    if not isinstance(units, list):
        return None
    return [str(unit) for unit in units]


def _squash(text: str) -> str:
    return "".join((text or "").split())


def validate(text: str, units: list[str], max_chars: int) -> bool:
    """AI 的回應必須「一字不差」而且每個單位不過長,否則就不要用。"""
    if not units:
        return False
    if _squash("".join(units)) != _squash(text):
        return False
    limit = max(6, int(max_chars * 1.6))
    for unit in units:
        if len(unit) > limit:
            return False
        stripped = unit.lstrip("「『【《(（")
        if stripped and stripped[0] in NO_LINE_START:
            return False
    return True


def ai_units(text: str, cfg: dict, max_chars: int) -> list[str] | None:
    """回傳 AI 切好的語意單位;任何問題都回 None(呼叫端會退回自動換行)。"""
    ai = (cfg or {}).get("ai") or {}
    if not ai.get("enabled") or not cfg.get("template", {}).get("ai_linebreak", True):
        return None
    if max_chars < 4 or len(text.replace("\n", "")) < 8:
        return None

    for attempt in range(2):
        try:
            units = _request(cfg, text, max_chars)
        except AIError as exc:
            print(f"[linebreak] AI 斷行失敗,改用自動換行:{exc}")
            return None
        if units and validate(text, units, max_chars):
            return units
        if attempt == 0:
            print("[linebreak] AI 斷詞結果不理想,重試一次")
    print("[linebreak] AI 斷詞結果不採用(字數或內容不符),改用自動換行")
    return None
