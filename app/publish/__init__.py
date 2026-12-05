"""發文模組:依設定挑選發文方式,並負責每日上限、間隔與重試。"""

from __future__ import annotations

import time
from datetime import datetime, timedelta
from pathlib import Path

from ..state import Store
from .instagram_graph import GraphPublisher, InstagramLoginPublisher, PublishError, PublishResult

MAX_ATTEMPTS = 3


def get_publisher(cfg: dict):
    provider = str(cfg.get("publish", {}).get("provider", "graph_api")).lower()
    if provider == "graph_api":
        return GraphPublisher(cfg)
    if provider == "instagram_login":
        return InstagramLoginPublisher(cfg)
    if provider == "instagrapi":
        from .instagram_private import InstagrapiPublisher

        return InstagrapiPublisher(cfg)
    raise PublishError(f"未知的發文方式:{provider}")


def _limits(cfg: dict, store: Store) -> tuple[bool, str]:
    pub = cfg.get("publish", {})
    max_per_day = int(pub.get("max_per_day", 10) or 0)
    if max_per_day > 0:
        midnight = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        posted_today = store.posted_since(midnight)
        if posted_today >= max_per_day:
            return False, f"今日已發文 {posted_today} 篇,達到上限 {max_per_day} 篇"

    min_interval = int(pub.get("min_interval_minutes", 0) or 0)
    last = store.last_posted_at()
    if min_interval > 0 and last is not None:
        elapsed = datetime.now().astimezone() - last
        if elapsed < timedelta(minutes=min_interval):
            wait = min_interval - elapsed.total_seconds() / 60
            return False, f"距離上一篇僅 {elapsed.total_seconds() / 60:.0f} 分鐘,需再等 {wait:.0f} 分鐘"
    return True, ""


def publish_post(cfg: dict, store: Store, post: dict) -> PublishResult:
    post_id = int(post["id"])
    image_path = post.get("image_path") or ""
    if not image_path or not Path(image_path).exists():
        error = "找不到已渲染的圖片,請重新渲染"
        store.set_status(post_id, "failed", error=error)
        return PublishResult(False, error=error)

    publisher = get_publisher(cfg)
    store.set_status(post_id, "posting", attempts=int(post.get("attempts", 0)) + 1)
    try:
        result = publisher.publish(Path(image_path), post.get("caption") or "")
    except Exception as exc:  # noqa: BLE001 - 任何錯誤都要記錄下來給使用者看
        error = str(exc)
        store.set_status(post_id, "failed", error=error)
        return PublishResult(False, error=error)

    if result.ok:
        store.set_status(
            post_id,
            "posted",
            error="",
            ig_media_id=result.media_id,
            permalink=result.permalink,
            posted_at=datetime.now().astimezone().isoformat(timespec="seconds"),
        )
    else:
        store.set_status(post_id, "failed", error=result.error)
    return result


def run_publish_cycle(cfg: dict, store: Store, verbose: bool = True) -> list[PublishResult]:
    allowed, reason = _limits(cfg, store)
    if not allowed:
        if verbose:
            print(f"[publish] 暫停發文:{reason}")
        return []

    results: list[PublishResult] = []
    for post in store.list_by_status("approved", limit=5):
        result = publish_post(cfg, store, post)
        results.append(result)
        if verbose:
            if result.ok:
                print(f"[publish] 已發布 #{post['id']} {result.permalink or result.media_id}")
            else:
                print(f"[publish] 失敗 #{post['id']}:{result.error}")
        if not result.ok:
            break  # 失敗時停下來,避免連續觸發 API 限制
        time.sleep(3)
    return results
