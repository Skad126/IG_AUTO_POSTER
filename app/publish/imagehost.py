"""把本機圖片上傳到公開網址(IG Graph API 只接受公開 HTTPS 圖片連結)。

支援:
* cloudinary — 免費方案即可,使用 unsigned upload preset(推薦)
* catbox     — 免註冊,直接上傳(家用網路可用;資料中心 IP 可能被擋)
* pomf       — 免註冊(pomf2.lain.la),雲端主機多半可用
* litterbox  — catbox 的臨時版,檔案最多留 72 小時
* tmpfiles   — 免註冊,檔案留 1 小時
* auto       — 依序嘗試 catbox → pomf → litterbox → tmpfiles(推薦)
* custom     — 自架端點,回傳 JSON 或純文字網址
"""

from __future__ import annotations

import json
import mimetypes
import urllib.error
import urllib.request
import uuid
from pathlib import Path

USER_AGENT = "auto-post/0.1"


class ImageHostError(RuntimeError):
    pass


def _multipart(fields: dict[str, str], files: dict[str, tuple[str, bytes, str]]) -> tuple[bytes, str]:
    boundary = f"----autopost{uuid.uuid4().hex}"
    buf = bytearray()
    for key, value in fields.items():
        buf += f"--{boundary}\r\n".encode()
        buf += f'Content-Disposition: form-data; name="{key}"\r\n\r\n'.encode()
        buf += f"{value}\r\n".encode()
    for key, (filename, content, content_type) in files.items():
        buf += f"--{boundary}\r\n".encode()
        buf += (
            f'Content-Disposition: form-data; name="{key}"; filename="{filename}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n"
        ).encode()
        buf += content + b"\r\n"
    buf += f"--{boundary}--\r\n".encode()
    return bytes(buf), f"multipart/form-data; boundary={boundary}"


def _post(url: str, body: bytes, content_type: str, timeout: int = 120) -> bytes:
    req = urllib.request.Request(
        url, data=body, headers={"Content-Type": content_type, "User-Agent": USER_AGENT}, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:500]
        raise ImageHostError(f"圖片上傳失敗 HTTP {exc.code}:{detail}") from exc
    except urllib.error.URLError as exc:
        raise ImageHostError(f"圖片上傳失敗(網路):{exc.reason}") from exc


def _file_bytes(path: Path) -> tuple[str, bytes, str]:
    ctype = mimetypes.guess_type(path.name)[0] or "image/jpeg"
    return path.name, path.read_bytes(), ctype


def _cloudinary(path: Path, host_cfg: dict) -> str:
    cloud = str(host_cfg.get("cloud_name", "")).strip()
    preset = str(host_cfg.get("upload_preset", "")).strip()
    if not cloud or not preset:
        raise ImageHostError(
            "Cloudinary 尚未設定:publish.image_host.cloud_name 與 upload_preset 必須填寫。"
        )
    body, ctype = _multipart({"upload_preset": preset}, {"file": _file_bytes(path)})
    data = json.loads(_post(f"https://api.cloudinary.com/v1_1/{cloud}/image/upload", body, ctype))
    url = data.get("secure_url") or data.get("url")
    if not url:
        raise ImageHostError(f"Cloudinary 回應沒有網址:{data}")
    return str(url)


def _catbox(path: Path, host_cfg: dict) -> str:
    body, ctype = _multipart(
        {"reqtype": "fileupload"}, {"fileToUpload": _file_bytes(path)}
    )
    data = _post("https://catbox.moe/user/api.php", body, ctype).decode("utf-8", "replace").strip()
    if not data.startswith("http"):
        raise ImageHostError(f"Catbox 上傳失敗:{data[:300]}")
    return data


def _pomf(path: Path, host_cfg: dict) -> str:
    url = str(host_cfg.get("pomf_url", "") or "https://pomf2.lain.la/upload.php").strip()
    body, ctype = _multipart({}, {"files[]": _file_bytes(path)})
    raw = _post(url, body, ctype).decode("utf-8", "replace").strip()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        raise ImageHostError(f"pomf 回應無法解析:{raw[:200]}") from None
    files = data.get("files") if isinstance(data, dict) else None
    if isinstance(files, list) and files and isinstance(files[0], dict):
        link = str(files[0].get("url") or "")
        if link.startswith("http"):
            return link
    raise ImageHostError(f"pomf 回應沒有網址:{raw[:200]}")


def _litterbox(path: Path, host_cfg: dict) -> str:
    expiry = str(host_cfg.get("litterbox_expiry", "") or "72h").strip()
    body, ctype = _multipart(
        {"reqtype": "fileupload", "time": expiry},
        {"fileToUpload": _file_bytes(path)},
    )
    data = _post(
        "https://litterbox.catbox.moe/resources/internals/api.php", body, ctype
    ).decode("utf-8", "replace").strip()
    if not data.startswith("http"):
        raise ImageHostError(f"Litterbox 上傳失敗:{data[:200]}")
    return data


def _tmpfiles(path: Path, host_cfg: dict) -> str:
    body, ctype = _multipart({}, {"file": _file_bytes(path)})
    raw = _post("https://tmpfiles.org/api/v1/upload", body, ctype).decode("utf-8", "replace")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        raise ImageHostError(f"tmpfiles 回應無法解析:{raw[:200]}") from None
    url = str((data.get("data") or {}).get("url") or "")
    if not url.startswith("http"):
        raise ImageHostError(f"tmpfiles 回應沒有網址:{raw[:200]}")
    # https://tmpfiles.org/123/name.jpg → https://tmpfiles.org/dl/123/name.jpg
    return url.replace("tmpfiles.org/", "tmpfiles.org/dl/")


def _custom(path: Path, host_cfg: dict) -> str:
    url = str(host_cfg.get("custom_url", "")).strip()
    if not url:
        raise ImageHostError("image_host.provider=custom 時必須提供 custom_url")
    body, ctype = _multipart({}, {"file": _file_bytes(path)})
    raw = _post(url, body, ctype).decode("utf-8", "replace").strip()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        if raw.startswith("http"):
            return raw
        raise ImageHostError(f"自訂圖床回應無法解析:{raw[:300]}") from None
    for key in ("secure_url", "url", "data", "link"):
        value = data.get(key) if isinstance(data, dict) else None
        if isinstance(value, str) and value.startswith("http"):
            return value
    raise ImageHostError(f"自訂圖床回應沒有網址:{raw[:300]}")


PROVIDERS = {
    "cloudinary": _cloudinary,
    "catbox": _catbox,
    "pomf": _pomf,
    "litterbox": _litterbox,
    "tmpfiles": _tmpfiles,
    "custom": _custom,
}

# auto 模式的嘗試順序:先試不留檔期的,再退到會愈期刪檔的
AUTO_CHAIN = ("catbox", "pomf", "litterbox", "tmpfiles")


def upload_image(path: Path | str, cfg: dict) -> str:
    host_cfg = cfg.get("publish", {}).get("image_host", {})
    provider = str(host_cfg.get("provider", "cloudinary")).strip().lower()
    file_path = Path(path)
    if not file_path.exists():
        raise ImageHostError(f"找不到要上傳的圖片:{file_path}")

    if provider == "auto":
        errors = []
        for name in AUTO_CHAIN:
            try:
                url = PROVIDERS[name](file_path, host_cfg)
            except ImageHostError as exc:
                errors.append(f"{name}: {exc}")
                print(f"[upload] {name} 失敗,換下一個圖床", flush=True)
                continue
            if errors:
                print(f"[upload] 改用 {name} 上傳成功", flush=True)
            return url
        raise ImageHostError("所有圖床都失敗 → " + " | ".join(errors))

    handler = PROVIDERS.get(provider)
    if handler is None:
        raise ImageHostError(f"未知的圖床 provider:{provider}")
    return handler(file_path, host_cfg)
