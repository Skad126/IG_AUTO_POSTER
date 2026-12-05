#!/usr/bin/env bash
# Linux / macOS 啟動腳本(等同 start.bat)
# 用法:./run.sh            只開審核台 + 自動抓取(預設)
#       ./run.sh 0.0.0.0    對外開放(記得先設 review.token)
set -euo pipefail
cd "$(dirname "$0")"

HOST="${1:-}"

PY="$(command -v python3 || command -v python || true)"
if [ -z "$PY" ]; then
    echo "找不到 python3,請先安裝 Python 3.10 以上(apt install python3 python3-venv)" >&2
    exit 1
fi

if [ ! -d ".venv" ]; then
    echo "[setup] 建立虛擬環境 .venv …"
    "$PY" -m venv .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate

if ! python -c "import PIL" >/dev/null 2>&1; then
    echo "[setup] 安裝 Pillow …"
    pip install --quiet --upgrade pip
    pip install --quiet -r requirements.txt
fi

if [ ! -f "config.json" ]; then
    python -m app init
    echo
    echo "已建立 config.json — 請先編輯(投稿來源、模板、IG 憑證)再重新執行 ./run.sh"
    exit 0
fi

ARGS=(run --no-open)
if [ -n "$HOST" ]; then
    ARGS+=(--host "$HOST")
    echo "[warn] 已指定對外位址 $HOST — 請確認 secrets.json 的 review.token 已設定密碼"
fi

exec python -m app "${ARGS[@]}"
