"""Instagram 官方 API 發文(兩種登入方式都支援)。

兩種官方路線,差別只在「用什麼 token」與「打哪個網域」:

1. ``graph_api`` — Instagram API with Facebook Login(舊稱 Instagram Graph API)
   - 網域 https://graph.facebook.com
   - 需要:IG 商業/創作者帳號 + 已連結的 Facebook 粉專
   - ig_user_id 是「粉專連結的 IG 帳號 id」(GET /{page-id}?fields=instagram_business_account)

2. ``instagram_login`` — Instagram API with Instagram Login(2024 起的新版)
   - 網域 https://graph.instagram.com
   - 不需要 Facebook 粉專,直接用 IG 帳號登入授權
   - token 由「Instagram → API setup with Instagram login → 2. 生成訪問口令」產生
   - ig_user_id 可留空,程式會自動用 /me 取得

發文流程兩者相同(官方要求):
    建立 container → 等待 container 狀態為 FINISHED → media_publish
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from .imagehost import upload_image

GRAPH_FACEBOOK_HOST = "https://graph.facebook.com"
GRAPH_INSTAGRAM_HOST = "https://graph.instagram.com"


class PublishError(RuntimeError):
    pass


class RateLimitError(PublishError):
    """Instagram 說「動作太多」或已超過發文配額,等一下再試就好,不是真的失敗。"""


RATE_LIMIT_CODES = {"4", "9", "17", "32", "613"}
RATE_LIMIT_SUBCODES = {"2207042", "2207051"}


def _is_rate_limit(err: dict) -> bool:
    if str(err.get("code", "")) in RATE_LIMIT_CODES:
        return True
    if str(err.get("error_subcode", "")) in RATE_LIMIT_SUBCODES:
        return True
    text = (str(err.get("message", "")) + " " + str(err.get("error_user_msg", ""))).lower()
    return "too many actions" in text or "上限" in text


@dataclass
class PublishResult:
    ok: bool
    media_id: str = ""
    permalink: str = ""
    error: str = ""


def _api_call(method: str, url: str, params: dict | None = None, timeout: int = 90) -> dict:
    data = urllib.parse.urlencode(params or {}).encode()
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/x-www-form-urlencoded")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        try:
            err = json.loads(body).get("error", {})
            msg = f"{err.get('message', body)}"
            if err.get("error_user_msg"):
                msg += f" / {err['error_user_msg']}"
            if err.get("code"):
                msg += f" (code={err['code']}, subcode={err.get('error_subcode')})"
        except json.JSONDecodeError:
            msg = body[:500]
        if _is_rate_limit(err):
            raise RateLimitError(f"Instagram API 錯誤 HTTP {exc.code}:{msg}") from exc
        raise PublishError(f"Instagram API 錯誤 HTTP {exc.code}:{msg}") from exc
    except urllib.error.URLError as exc:
        raise PublishError(f"Instagram API 連線失敗:{exc.reason}") from exc


class GraphPublisher:
    """兩種官方 API 的共用實作,子類別只要換 HOST / 設定區塊 / 取得帳號 id 的方式。"""

    name = "graph_api"
    section = "graph"
    HOST = GRAPH_FACEBOOK_HOST
    NEEDS_USER_ID = True

    def __init__(self, cfg: dict):
        self.cfg = cfg
        publish_cfg = cfg.get("publish", {}) or {}
        conf = publish_cfg.get(self.section) or publish_cfg.get("graph") or {}
        self.ig_user_id = str(conf.get("ig_user_id", "")).strip()
        self.token = str(conf.get("access_token", "")).strip()
        self.version = str(conf.get("api_version", "v21.0")).strip() or "v21.0"

    # ---------- 基本檢查 ----------
    def validate(self) -> None:
        if not self.token:
            env = "IG_ACCESS_TOKEN" if self.section == "graph" else "IG_LOGIN_ACCESS_TOKEN"
            raise PublishError(
                f"尚未設定 Instagram 憑證。請在 config.json 的 publish.{self.section}.access_token 填入 "
                f"access token,或設定環境變數 {env}。"
            )
        if self.NEEDS_USER_ID and not self.ig_user_id:
            raise PublishError(
                f"尚未設定 IG 帳號 ID。請在 config.json 的 publish.{self.section}.ig_user_id 填入,"
                "或設定環境變數 IG_USER_ID。"
            )

    def quota(self) -> dict:
        """回傳 24 小時內的發文配額:{usage, total, seconds_left}。"""
        self.validate()
        params = {"fields": "quota_usage,config", "access_token": self.token}
        query = urllib.parse.urlencode(params)
        data = _api_call("GET", f"{self._url(self.ig_user_id + '/content_publishing_limit')}?{query}")
        rows = data.get("data") or []
        row = rows[0] if rows else {}
        conf = row.get("config") or {}
        return {
            "usage": int(row.get("quota_usage") or 0),
            "total": int(conf.get("quota_total") or 0),
            "duration": int(conf.get("quota_duration") or 0),
        }


    def _url(self, path: str) -> str:
        return f"{self.HOST}/{self.version}/{path.lstrip('/')}"

    def _get(self, path: str, fields: str | None = None) -> dict:
        params = {"access_token": self.token}
        if fields:
            params["fields"] = fields
        return _api_call("GET", f"{self._url(path)}?{urllib.parse.urlencode(params)}")

    def check_account(self) -> dict:
        """確認 token 可用,回傳帳號資料,必要時自動補上 ig_user_id。"""
        self.validate()
        if not self.ig_user_id:
            me = self._get("me", "user_id,username")
            self.ig_user_id = str(me.get("user_id") or me.get("id") or "").strip()
            if not self.ig_user_id:
                raise PublishError(f"無法從 token 取得 IG 帳號 ID:{me}")
            return me
        return self._get(self.ig_user_id, "username,id")

    # ---------- 發文 ----------
    def publish(self, image_path: Path | str, caption: str) -> PublishResult:
        self.validate()
        if not self.ig_user_id:
            self.check_account()

        image_url = upload_image(image_path, self.cfg)
        container = _api_call(
            "POST",
            self._url(f"{self.ig_user_id}/media"),
            {
                "image_url": image_url,
                "caption": caption,
                "access_token": self.token,
            },
        )
        creation_id = container.get("id")
        if not creation_id:
            return PublishResult(False, error=f"建立 container 失敗:{container}")

        status = ""
        for _ in range(30):
            info = self._get(creation_id, "status_code,status")
            status = str(info.get("status_code", ""))
            if status == "FINISHED":
                break
            if status == "ERROR":
                return PublishResult(False, error=f"IG 處理圖片失敗:{info.get('status', info)}")
            time.sleep(2)
        else:
            return PublishResult(False, error=f"等待 container 逾時(最後狀態:{status or 'unknown'})")

        published = _api_call(
            "POST",
            self._url(f"{self.ig_user_id}/media_publish"),
            {"creation_id": creation_id, "access_token": self.token},
        )
        media_id = str(published.get("id", ""))
        permalink = ""
        if media_id:
            try:
                meta = self._get(media_id, "permalink")
                permalink = str(meta.get("permalink", ""))
            except PublishError:
                pass
        return PublishResult(True, media_id=media_id, permalink=permalink)


class InstagramLoginPublisher(GraphPublisher):
    """Instagram API with Instagram Login(不需要 Facebook 粉專)。"""

    name = "instagram_login"
    section = "instagram_login"
    HOST = GRAPH_INSTAGRAM_HOST
    NEEDS_USER_ID = False
