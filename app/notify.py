"""工作列通知以外的推送(選用)。

網頁版的通知(系統通知)在審核台分頁開著時就會跳;但如果你希望
「關掉瀏覽器也收得到」或想在手機上收,最省事的是用 ntfy:

1. 去 https://ntfy.sh 或自架伺服器選一個「主題名稱」(像密碼,別人知道就能訂閱)
2. 在 Firefox / 手機裝 ntfy App 或用網頁 https://ntfy.sh/<主題> 訂閱
3. 在 config.json 的 notify.ntfy_topic 填上主題

有新投稿時程式會 POST 一則訊息過去,你的裝置就會收到推送。
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request


def push_new_submission(post: dict, cfg: dict) -> bool:
    """有新投稿時推到 ntfy。沒設定或失敗都回 False(不影響主流程)。"""
    notify = (cfg or {}).get("notify") or {}
    topic = (notify.get("ntfy_topic") or "").strip().strip("/")
    if not topic:
        return False

    server = (notify.get("ntfy_server") or "https://ntfy.sh").strip().rstrip("/")
    post_id = post.get("id") or 0
    author = (post.get("author") or "").strip() or "匿名"
    text = (post.get("text") or "").strip()
    body = f"#{post_id} {author}:{text[:300]}"

    # Header 只能放 latin-1,所以標題用英文,內容(UTF-8)才放中文
    title = f"New submission #{post_id}"
    status = (post.get("status") or "pending").strip()
    if status == "skipped":
        title += " (AI 略過)"
    elif status == "pending":
        title += " (待審核)"

    request = urllib.request.Request(
        f"{server}/{'/'.join(topic.split('/'))}",
        data=body.encode("utf-8"),
        headers={
            "Title": title,
            "Tags": "memo",
            "Priority": "default",
            "Content-Type": "text/plain; charset=utf-8",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            ok = 200 <= response.status < 300
            if ok:
                print(f"[notify] 已推送 ntfy:{topic}")
            return ok
    except urllib.error.HTTPError as exc:
        print(f"[notify] ntfy 回應 {exc.code}(不影響發文)")
    except (urllib.error.URLError, OSError) as exc:
        print(f"[notify] ntfy 推不出去:{exc}(不影響發文)")
    return False


def describe(cfg: dict) -> str:
    """給 check 指令用的一行說明。"""
    notify = (cfg or {}).get("notify") or {}
    topic = (notify.get("ntfy_topic") or "").strip()
    if not topic:
        return "未設定(只在審核台分頁開著時用系統通知)"
    server = (notify.get("ntfy_server") or "https://ntfy.sh").strip().rstrip("/")
    return json.dumps(f"{server}/{topic}", ensure_ascii=False)
