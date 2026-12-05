"""SQLite 狀態儲存:記錄投稿、渲染結果、審核狀態與發文紀錄。

狀態流轉:
    pending  -> 已渲染,等待審核
    approved -> 已核准,等待發文
    posting  -> 正在呼叫 IG API
    posted   -> 已完成
    rejected -> 審核不通過
    failed   -> 發文失敗(可重試)
    skipped  -> 內容不合格或舊資料,直接略過
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from .sources.google_sheet import content_id

SCHEMA = """
CREATE TABLE IF NOT EXISTS posts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    external_id   TEXT UNIQUE NOT NULL,
    author        TEXT    NOT NULL DEFAULT '',
    text          TEXT    NOT NULL DEFAULT '',
    source_image  TEXT    NOT NULL DEFAULT '',
    image_path    TEXT    NOT NULL DEFAULT '',
    caption       TEXT    NOT NULL DEFAULT '',
    status        TEXT    NOT NULL DEFAULT 'pending',
    error         TEXT    NOT NULL DEFAULT '',
    ig_media_id   TEXT    NOT NULL DEFAULT '',
    permalink     TEXT    NOT NULL DEFAULT '',
    attempts      INTEGER NOT NULL DEFAULT 0,
    raw           TEXT    NOT NULL DEFAULT '{}',
    created_at    TEXT    NOT NULL,
    updated_at    TEXT    NOT NULL,
    posted_at     TEXT,
    submitted_at  TEXT    NOT NULL DEFAULT '',
    ai_decision   TEXT    NOT NULL DEFAULT '',
    ai_reason     TEXT    NOT NULL DEFAULT '',
    layout        TEXT    NOT NULL DEFAULT '',
    image_text    TEXT    NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_posts_status ON posts(status);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tombstones (
    external_id TEXT PRIMARY KEY,
    reason      TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL
);
"""

STATUSES = ("pending", "approved", "posting", "posted", "rejected", "failed", "skipped")


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False, timeout=30)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(SCHEMA)
            # 舊資料庫升級:補上 submitted_at 欄位
            columns = {row[1] for row in self._conn.execute("PRAGMA table_info(posts)")}
            if "submitted_at" not in columns:
                self._conn.execute(
                    "ALTER TABLE posts ADD COLUMN submitted_at TEXT NOT NULL DEFAULT ''"
                )
            for column, ddl in (
                ("ai_decision", "ALTER TABLE posts ADD COLUMN ai_decision TEXT NOT NULL DEFAULT ''"),
                ("ai_reason", "ALTER TABLE posts ADD COLUMN ai_reason TEXT NOT NULL DEFAULT ''"),
                ("layout", "ALTER TABLE posts ADD COLUMN layout TEXT NOT NULL DEFAULT ''"),
                ("image_text", "ALTER TABLE posts ADD COLUMN image_text TEXT NOT NULL DEFAULT ''"),
            ):
                if column not in columns:
                    self._conn.execute(ddl)
            self._conn.commit()
            self._migrate_content_ids()
            self._backfill_tombstones()

    # ---------- 基礎操作 ----------
    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None  # type: ignore[assignment]

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def _execute(self, sql: str, params: tuple | dict = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self._conn.execute(sql, params)
            self._conn.commit()
            return cur

    def _query(self, sql: str, params: tuple | dict = ()) -> list[sqlite3.Row]:
        with self._lock:
            return list(self._conn.execute(sql, params).fetchall())

    # ---------- meta ----------
    def get_meta(self, key: str, default: str = "") -> str:
        rows = self._query("SELECT value FROM meta WHERE key = ?", (key,))
        return rows[0]["value"] if rows else default

    def set_meta(self, key: str, value: str) -> None:
        self._execute(
            "INSERT INTO meta(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    # ---------- 內容識別碼遷移 ----------
    def _migrate_content_ids(self) -> None:
        """把舊版「含列號」的 external_id 換成穩定的內容雜湊(只做一次)。"""
        if self.get_meta("content_ids_v2") == "1":
            return
        rows = self._query(
            "SELECT id, external_id, author, text, submitted_at FROM posts"
        )
        moved = 0
        for row in rows:
            new_id = content_id(row["submitted_at"], row["author"], row["text"])
            if new_id == row["external_id"]:
                continue
            clash = self.by_external_id(new_id)
            if clash:  # 已有同一筆內容,留下較早的那筆
                self._execute("DELETE FROM posts WHERE id = ?", (row["id"],))
                continue
            self._execute(
                "UPDATE posts SET external_id = ? WHERE id = ?",
                (new_id, row["id"]),
            )
            moved += 1
        self.set_meta("content_ids_v2", "1")

    def _backfill_tombstones(self) -> None:
        """把升級前就已經「略過 / 不通過」的投稿補進封存清單(只做一次)。"""
        if self.get_meta("tombstones_v1") == "1":
            return
        rows = self._query(
            "SELECT external_id, error FROM posts WHERE status IN ('skipped', 'rejected')"
        )
        for row in rows:
            self.tombstone(row["external_id"], row["error"] or "skipped")
        self.set_meta("tombstones_v1", "1")

    # ---------- 已封存(不再匯入) ----------
    def tombstone(self, external_id: str, reason: str = "deleted") -> None:
        """記下「這一筆不要再出現」;之後抓取時直接跳過。"""
        if not external_id:
            return
        self._execute(
            "INSERT INTO tombstones(external_id, reason, created_at) VALUES(?, ?, ?) "
            "ON CONFLICT(external_id) DO UPDATE SET reason = excluded.reason",
            (external_id, reason, now_iso()),
        )

    def untombstone(self, external_id: str) -> None:
        if not external_id:
            return
        self._execute("DELETE FROM tombstones WHERE external_id = ?", (external_id,))

    def is_tombstoned(self, external_id: str) -> bool:
        if not external_id:
            return False
        return bool(
            self._query(
                "SELECT 1 FROM tombstones WHERE external_id = ?", (external_id,)
            )
        )

    def tombstone_count(self) -> int:
        rows = self._query("SELECT COUNT(*) AS n FROM tombstones")
        return int(rows[0]["n"]) if rows else 0

    def clear_tombstones(self) -> int:
        rows = self._query("SELECT COUNT(*) AS n FROM tombstones")
        n = int(rows[0]["n"]) if rows else 0
        self._execute("DELETE FROM tombstones")
        return n

    # ---------- 投稿 ----------
    def add_submission(
        self,
        external_id: str,
        author: str,
        text: str,
        source_image: str = "",
        raw: dict | None = None,
        submitted_at: str = "",
    ) -> int | None:
        """新增一筆投稿;若已存在則回傳 None。"""
        ts = now_iso()
        try:
            cur = self._execute(
                "INSERT INTO posts(external_id, author, text, source_image, raw, created_at, updated_at, submitted_at) "
                "VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    external_id,
                    author,
                    text,
                    source_image,
                    json.dumps(raw or {}, ensure_ascii=False),
                    ts,
                    ts,
                    submitted_at,
                ),
            )
        except sqlite3.IntegrityError:
            return None
        return int(cur.lastrowid)

    def recover_posting(self) -> int:
        """啟動時把卡在 posting 的紀錄標成失敗。

        只有一個行程會發文,所以程式啟動時還停在 posting 的一定是上次被中斷
        (關視窗、斷電、當機),不處理的話那一筆會永遠卡住。
        """
        rows = self._query("SELECT id FROM posts WHERE status = 'posting'")
        for row in rows:
            self.set_status(
                row["id"], "failed", error="上次發文流程被中斷(程式在發文途中關閉),請按「重新發布」"
            )
        return len(rows)

    def text_seen(self, text: str, statuses: tuple[str, ...] = ("pending", "approved", "posting", "posted")) -> bool:
        """同樣的內文是否已經存在(用來擋重複投稿)。"""
        normalized = (text or "").strip()
        if not normalized:
            return False
        placeholders = ",".join("?" for _ in statuses)
        rows = self._query(
            f"SELECT 1 FROM posts WHERE text = ? AND status IN ({placeholders}) LIMIT 1",
            (normalized, *statuses),
        )
        return bool(rows)

    def update(self, post_id: int, **fields: Any) -> None:
        allowed = {
            "author", "text", "image_path", "caption", "status", "error",
            "ig_media_id", "permalink", "attempts", "posted_at", "source_image",
            "ai_decision", "ai_reason", "layout", "image_text",
        }
        cols = {k: v for k, v in fields.items() if k in allowed}
        if not cols:
            return
        cols["updated_at"] = now_iso()
        assignments = ", ".join(f"{k} = ?" for k in cols)
        self._execute(
            f"UPDATE posts SET {assignments} WHERE id = ?",
            (*cols.values(), post_id),
        )

    def get(self, post_id: int) -> dict | None:
        rows = self._query("SELECT * FROM posts WHERE id = ?", (post_id,))
        return dict(rows[0]) if rows else None

    def by_external_id(self, external_id: str) -> dict | None:
        rows = self._query("SELECT * FROM posts WHERE external_id = ?", (external_id,))
        return dict(rows[0]) if rows else None

    def list_by_status(self, status: str, limit: int = 100, oldest_first: bool = True) -> list[dict]:
        order = "ASC" if oldest_first else "DESC"
        rows = self._query(
            f"SELECT * FROM posts WHERE status = ? ORDER BY id {order} LIMIT ?",
            (status, limit),
        )
        return [dict(r) for r in rows]

    def recent(self, limit: int = 60) -> list[dict]:
        rows = self._query("SELECT * FROM posts ORDER BY id DESC LIMIT ?", (limit,))
        return [dict(r) for r in rows]

    def delete_posts(self, statuses: tuple[str, ...]) -> list[dict]:
        """刪除指定狀態的紀錄,回傳被刪掉的資料(呼叫端可據此清圖片)。"""
        statuses = tuple(s for s in statuses if s in STATUSES)
        if not statuses:
            return []
        marks = ",".join("?" for _ in statuses)
        rows = self._query(f"SELECT * FROM posts WHERE status IN ({marks})", statuses)
        if rows:
            self._execute(f"DELETE FROM posts WHERE status IN ({marks})", statuses)
            for row in rows:
                self.tombstone(row["external_id"], "deleted")
        return [dict(r) for r in rows]

    def delete_post(self, post_id: int) -> dict | None:
        """刪除單筆紀錄,回傳被刪掉的資料;找不到回 None。"""
        post = self.get(post_id)
        if post:
            self._execute("DELETE FROM posts WHERE id = ?", (post_id,))
            self.tombstone(post["external_id"], "deleted")
        return post

    def set_status(self, post_id: int, status: str, error: str = "", **fields: Any) -> None:
        if status not in STATUSES:
            raise ValueError(f"未知狀態:{status}")
        self.update(post_id, status=status, error=error, **fields)
        post = self.get(post_id)
        if not post:
            return
        if status in ("skipped", "rejected"):
            # 略過(含審核台按「略過這則」)= 以後不要再被抓回來,
            # 就算這筆紀錄之後被「清空紀錄」刪掉也一樣。
            self.tombstone(post["external_id"], error or status)
        elif status == "pending":
            # 轉回待審核 = 取消封存
            self.untombstone(post["external_id"])

    def set_ai(self, post_id: int, decision: str, reason: str = "") -> None:
        """記錄 AI 審核結果(approve / reject / error)。"""
        self.update(post_id, ai_decision=decision, ai_reason=reason)

    def counts(self) -> dict[str, int]:
        rows = self._query("SELECT status, COUNT(*) AS n FROM posts GROUP BY status")
        out = {s: 0 for s in STATUSES}
        for row in rows:
            out[row["status"]] = row["n"]
        return out

    def posted_since(self, since: datetime) -> int:
        rows = self._query(
            "SELECT COUNT(*) AS n FROM posts WHERE status = 'posted' AND posted_at >= ?",
            (since.isoformat(timespec="seconds"),),
        )
        return int(rows[0]["n"]) if rows else 0

    def last_posted_at(self) -> datetime | None:
        rows = self._query(
            "SELECT posted_at FROM posts WHERE posted_at IS NOT NULL ORDER BY posted_at DESC LIMIT 1"
        )
        if not rows or not rows[0]["posted_at"]:
            return None
        try:
            return datetime.fromisoformat(rows[0]["posted_at"])
        except ValueError:
            return None

    def purge_old_rendered(self, days: int) -> int:
        """清除過舊的已發布圖片檔,避免佔用磁碟。"""
        cutoff = (datetime.now() - timedelta(days=days)).astimezone().isoformat(timespec="seconds")
        postings = self._query(
            "SELECT id, image_path FROM posts WHERE status = 'posted' AND posted_at IS NOT NULL "
            "AND posted_at < ? AND image_path != ''",
            (cutoff,),
        )
        removed = 0
        for row in postings:
            p = Path(row["image_path"])
            try:
                if p.exists() and p.is_file():
                    p.unlink()
                    removed += 1
                self.update(row["id"], image_path="")
            except OSError:
                continue
        return removed
