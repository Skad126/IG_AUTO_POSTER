"""用 DeepSeek API 先幫你審一次稿(可選)。

- 只依賴標準函式庫,不裝 openai SDK。
- API 金鑰建議放 secrets.json 或環境變數 DEEPSEEK_API_KEY。
- 任何網路或格式錯誤都不會擋住投稿:一律回「無法判定」,交回人工審核。
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request

DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-chat"

SYSTEM_PROMPT = """你是匿名投稿平台的審稿編輯,平台只發「感情、生活、情緒抒發」的原創短文。

請判斷這則投稿能不能直接公開貼在 Instagram 上。

必須退回(reject)的情況:
- 含個人資料:電話、地址、身分證、車牌、完整姓名+學校班級、社群帳號
- 指名道姓公審、網路霸凌、引戰
- 仇恨、歧視、性別/族群貶抑
- 色情、血腥、暴力威脅、自傷鼓勵
- 廣告、導流、抽獎、投資、連結
- 明顯抄襲(歌詞、詩、名言原文照搬)

其餘一律通過(approve)。

只回傳一行 JSON,不要有其他文字:
{"decision":"approve 或 reject","reason":"繁體中文,20 字以內,說明原因","risk":0 到 100 的整數}"""


class AIError(RuntimeError):
    """AI 無法給出判定的任何狀況。"""


def _endpoint(base_url: str) -> str:
    base = (base_url or DEFAULT_BASE_URL).rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    if base.endswith("/v1"):
        return base + "/chat/completions"
    return base + "/chat/completions"


def parse_response(payload: dict) -> dict:
    """從 API 回應取出模型內容,再解析成 decision/reason/risk。"""
    try:
        content = payload["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise AIError(f"回應格式不認識:{str(payload)[:120]}") from exc
    return parse_content(content)


def parse_content(content: str) -> dict:
    """模型有時會包 ```json 或加前言,這裡盡量把 JSON 挖出來。"""
    text = (content or "").strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.MULTILINE).strip()
    match = re.search(r"\{.*\}", text, re.DOTALL)
    raw = match.group(0) if match else text
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AIError(f"模型沒有回傳 JSON:{text[:120]}") from exc

    decision = str(data.get("decision", "")).strip().lower()
    if decision in ("reject", "rejected", "fail", "不通過", "退回"):
        decision = "reject"
    elif decision in ("approve", "approved", "pass", "通過"):
        decision = "approve"
    else:
        raise AIError(f"模型回覆的 decision 無法辨識:{data.get('decision')!r}")

    try:
        risk = int(float(data.get("risk", 0) or 0))
    except (TypeError, ValueError):
        risk = 0
    return {
        "decision": decision,
        "reason": str(data.get("reason", "")).strip()[:120],
        "risk": max(0, min(100, risk)),
    }


class DeepSeekJudge:
    """把設定檔的 ai 區塊包成一個好用的 judge(text, author) -> dict。"""

    def __init__(self, cfg: dict):
        self.cfg = (cfg or {}).get("ai", {}) or {}
        self.api_key = str(self.cfg.get("api_key") or os.environ.get("DEEPSEEK_API_KEY", "") or "").strip()
        self.base_url = str(self.cfg.get("base_url") or DEFAULT_BASE_URL)
        self.model = str(self.cfg.get("model") or DEFAULT_MODEL)
        self.timeout = float(self.cfg.get("timeout", 30) or 30)
        self.temperature = float(self.cfg.get("temperature", 0) or 0)
        self.max_tokens = int(self.cfg.get("max_tokens", 300) or 300)

    @property
    def enabled(self) -> bool:
        return bool(self.cfg.get("enabled")) and bool(self.api_key)

    def _policy(self) -> str:
        extra = str(self.cfg.get("policy") or "").strip()
        if not extra:
            return SYSTEM_PROMPT
        return SYSTEM_PROMPT + "\n\n這個平台的額外規則(優先於上面):\n" + extra

    def judge(self, text: str, author: str = "") -> dict:
        """回傳 {"decision": "approve"|"reject", "reason": str, "risk": int}。"""
        if not self.api_key:
            raise AIError("尚未設定 DeepSeek API 金鑰")

        user_parts = []
        if author.strip():
            user_parts.append(f"投稿者署名:{author.strip()}")
        user_parts.append("投稿內容:\n" + text.strip())
        body = {
            "model": self.model,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": self._policy()},
                {"role": "user", "content": "\n\n".join(user_parts)},
            ],
        }
        request = urllib.request.Request(
            _endpoint(self.base_url),
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:200]
            raise AIError(f"API 回應 {exc.code}:{detail}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise AIError(f"連不上 DeepSeek:{exc}") from exc
        except json.JSONDecodeError as exc:
            raise AIError("API 回應不是 JSON") from exc

        result = parse_response(payload)
        result["model"] = payload.get("model") or self.model
        return result
