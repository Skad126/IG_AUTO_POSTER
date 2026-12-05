"""非官方發文(個人帳號限定,有帳號風險)。

只有在 IG 帳號是「個人帳號」且無法升級為商業帳號時才使用。
需要先安裝:`pip install instagrapi`
"""

from __future__ import annotations

from pathlib import Path

from .instagram_graph import PublishError, PublishResult


class InstagrapiPublisher:
    name = "instagrapi"

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.settings = cfg.get("publish", {}).get("instagrapi", {})

    def _client(self):
        try:
            from instagrapi import Client  # type: ignore
        except ImportError as exc:
            raise PublishError(
                "尚未安裝 instagrapi。請執行:pip install instagrapi"
            ) from exc

        cli = Client()
        session_file = Path(self.settings.get("session_file", "state/ig_session.json"))
        if session_file.exists():
            try:
                cli.load_settings(session_file)
            except Exception:  # noqa: BLE001
                pass
        username = self.settings.get("username", "")
        password = self.settings.get("password", "")
        if not cli.get_settings().get("uuids") or not session_file.exists():
            if not username or not password:
                raise PublishError("請在 config.json 設定 publish.instagrapi.username 與密碼(建議放 secrets.json)。")
            cli.login(username, password)
            session_file.parent.mkdir(parents=True, exist_ok=True)
            cli.dump_settings(session_file)
        return cli

    def validate(self) -> None:
        if not self.settings.get("username"):
            raise PublishError("請設定 publish.instagrapi.username")

    def publish(self, image_path: Path | str, caption: str) -> PublishResult:
        cli = self._client()
        try:
            media = cli.photo_upload(Path(image_path), caption)
        except Exception as exc:  # noqa: BLE001
            return PublishResult(False, error=f"instagrapi 發文失敗:{exc}")
        media_id = str(getattr(media, "pk", "") or getattr(media, "id", ""))
        permalink = ""
        try:
            permalink = f"https://www.instagram.com/p/{media.code}/"
        except AttributeError:
            pass
        return PublishResult(True, media_id=media_id, permalink=permalink)
