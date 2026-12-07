"""設定檔載入與驗證。

設定優先順序:config.json > 程式內建預設值。
敏感資料(access token、密碼)建議放在環境變數或 secrets.json,不要寫進 config.json。
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.json"
SECRETS_PATH = ROOT / "secrets.json"
EXAMPLE_PATH = ROOT / "config.example.json"

DEFAULTS: dict[str, Any] = {
    "source": {
        "type": "csv",
        "csv_url": "",
        "poll_seconds": 180,
        "columns": {"text": "", "author": "", "image": "", "timestamp": ""},
        "skip_existing": True,
    },
    "template": {
        "image": "templates/default.png",
        "canvas": {"width": 1080, "height": 1350},
        "use_submission_image": False,
        "font": "C:/Windows/Fonts/msjhbd.ttc",
        "text_box": {"x": 110, "y": 360, "width": 860, "height": 560},
        "font_size": {"min": 38, "max": 92},
        "line_spacing": 1.42,
        "ai_linebreak": True,
        "align": "center",
        "color": "#2B2B2B",
        "shadow": {"enabled": False, "offset": [0, 3], "color": "#FFFFFF", "alpha": 160},
        "stroke": {"enabled": False, "width": 0, "color": "#FFFFFF"},
        "author": {"enabled": True, "y": 960, "size": 30, "color": "#9A9A9A", "prefix": "— "},
        "watermark": {"enabled": False, "text": "@your_account", "y": 1230, "size": 26, "color": "#B5B5B5"},
        "safe_margin": 40,
    },
    "caption": {
        "template": "{text}\n\n{author_line}\n\n{hashtags}",
        "author_line": "投稿者:{author}",
        "max_length": 2200,
        "hashtags": [],
    },
    "ai": {
        "enabled": False,
        "base_url": "https://api.deepseek.com",
        "model": "deepseek-chat",
        "api_key": "",
        "timeout": 30,
        "temperature": 0,
        "max_tokens": 300,
        "auto_reject": True,
        "auto_approve": False,
        "policy": "",
    },
    "notify": {
        "ntfy_topic": "",
        "ntfy_server": "https://ntfy.sh",
    },
    "moderation": {
        "min_chars": 8,
        "max_chars": 600,
        "blocked_words": [],
        "blocked_authors": [],
        "skip_links": False,
        "require_keywords": [],
        "skip_if_older_than_hours": 0,
        "skip_duplicates": True,
        "require_review": True,
    },
    "review": {"host": "127.0.0.1", "port": 8765, "token": ""},
    "publish": {
        "provider": "graph_api",
        "max_per_day": 10,
        "min_interval_minutes": 30,
        "graph": {"ig_user_id": "", "access_token": "", "api_version": "v21.0"},
        "image_host": {
            "provider": "auto",
            "cloud_name": "",
            "upload_preset": "",
            "custom_url": "",
        },
        "instagrapi": {"username": "", "session_file": "state/ig_session.json"},
    },
    "storage": {"database": "state/auto_post.db", "output_dir": "output", "keep_rendered_days": 30},
}

_ENV_MAP = {
    "AUTO_POST_CSV_URL": ("source", "csv_url"),
    "IG_USER_ID": ("publish", "graph", "ig_user_id"),
    "IG_ACCESS_TOKEN": ("publish", "graph", "access_token"),
    "IG_API_VERSION": ("publish", "graph", "api_version"),
    "IG_LOGIN_USER_ID": ("publish", "instagram_login", "ig_user_id"),
    "IG_LOGIN_ACCESS_TOKEN": ("publish", "instagram_login", "access_token"),
    "CLOUDINARY_CLOUD_NAME": ("publish", "image_host", "cloud_name"),
    "CLOUDINARY_UPLOAD_PRESET": ("publish", "image_host", "upload_preset"),
    "IG_USERNAME": ("publish", "instagrapi", "username"),
    "IG_PASSWORD": ("publish", "instagrapi", "password"),
    "REVIEW_TOKEN": ("review", "token"),
    "DEEPSEEK_API_KEY": ("ai", "api_key"),
    "NTFY_TOPIC": ("notify", "ntfy_topic"),
}


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def _set_path(data: dict, path: tuple[str, ...], value: Any) -> None:
    node = data
    for key in path[:-1]:
        node = node.setdefault(key, {})
    node[path[-1]] = value


def bootstrap(dest: Path = CONFIG_PATH) -> Path:
    """若 config.json 不存在,從範例複製一份。"""
    if not dest.exists():
        dest.write_text(EXAMPLE_PATH.read_text(encoding="utf-8"), encoding="utf-8")
    return dest


def load_config(path: Path | str | None = None) -> dict[str, Any]:
    path = Path(path) if path else CONFIG_PATH
    if not path.exists():
        bootstrap(path)
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    cfg = _deep_merge(DEFAULTS, raw)

    if SECRETS_PATH.exists():
        secrets = json.loads(SECRETS_PATH.read_text(encoding="utf-8-sig"))
        cfg = _deep_merge(cfg, secrets)

    for env_key, cfg_path in _ENV_MAP.items():
        value = os.environ.get(env_key)
        if value:
            _set_path(cfg, cfg_path, value)

    cfg["_root"] = str(ROOT)
    return cfg


def resolve(path_like: str | Path) -> Path:
    """相對路徑一律以專案根目錄為基準。"""
    p = Path(path_like)
    return p if p.is_absolute() else ROOT / p


def get(cfg: dict, *path: str, default: Any = None) -> Any:
    node: Any = cfg
    for key in path:
        if not isinstance(node, dict) or key not in node:
            return default
        node = node[key]
    return node


def apply_overrides(cfg: dict, overrides: dict[str, Any]) -> dict[str, Any]:
    return _deep_merge(cfg, overrides)


# ---------- 給「設定頁」用的讀寫工具 ----------

def load_raw(path: Path | str | None = None) -> dict[str, Any]:
    """只讀 config.json 本身(不合併預設值、不含 secrets),用來改檔。"""
    p = Path(path) if path else CONFIG_PATH
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"config.json 格式錯誤:{exc}") from exc


def save_raw(data: dict[str, Any], path: Path | str | None = None) -> Path:
    """原子寫回 config.json,避免寫到一半斷電留下壞檔。"""
    p = Path(path) if path else CONFIG_PATH
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(p)
    return p


def set_value(data: dict[str, Any], dotted: str, value: Any) -> None:
    """用點號路徑寫值,例如 set_value(cfg, "template.text_box.x", 250)。"""
    keys = tuple(part for part in dotted.split(".") if part)
    if not keys:
        raise ValueError("設定路徑不可為空")
    _set_path(data, keys, value)


def get_value(data: dict[str, Any], dotted: str, default: Any = None) -> Any:
    node: Any = data
    for key in dotted.split("."):
        if not isinstance(node, dict) or key not in node:
            return default
        node = node[key]
    return node
