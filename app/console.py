"""跨平台的主控台輸出。

Windows 上如果在「非 UTF-8 字碼頁」的環境執行(例如 GitHub Actions 的 cp1252、
工作排程器的 cp950、把輸出重導到檔案),`print()` 中文會丟
`UnicodeEncodeError` 直接把整個流程打斷 —— 這種情況在 CI 上就發生過。

這裡提供兩個工具:

- ``setup_stdio()``:把 stdout/stderr 切到 UTF-8 並放寬錯誤處理(啟動時呼叫一次)。
- ``log()``:不怕編碼問題的輸出函式;就算沒呼叫 ``setup_stdio()`` 也不會爆。
"""

from __future__ import annotations

import sys

_configured = False


def setup_stdio() -> None:
    """把標準輸出切到 UTF-8;重複呼叫沒有副作用。"""
    global _configured
    if _configured:
        return
    _configured = True
    for stream in (sys.stdout, sys.stderr):
        if stream is None or not hasattr(stream, "reconfigure"):
            continue
        encoding = str(getattr(stream, "encoding", "") or "").lower().replace("-", "").replace("_", "")
        try:
            if encoding.startswith("utf8"):
                stream.reconfigure(errors="replace")
            else:
                stream.reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):  # 已被其他程式接管時就放棄,不影響主流程
            continue


def log(message: str = "", *, error: bool = False) -> None:
    """輸出訊息;編碼不支援時自動降級,絕不拋例外。"""
    stream = sys.stderr if error else sys.stdout
    try:
        print(message, file=stream)
        return
    except UnicodeEncodeError:
        pass
    except (ValueError, OSError):  # stream 已關閉(例如被測試收掉)
        return
    encoding = str(getattr(stream, "encoding", "") or "ascii")
    safe = message.encode(encoding, "replace").decode(encoding, "replace")
    try:
        print(safe, file=stream)
    except (UnicodeEncodeError, ValueError, OSError):
        pass
