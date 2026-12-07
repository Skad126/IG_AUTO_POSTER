#!/usr/bin/env bash
# 透過 Cloudflare Tunnel 連進 auto_post 伺服器(不需要伺服器有公用 IP)
#
# 用法:
#   ./tools/ssh-tunnel.sh                 # 開一個互動 shell
#   ./tools/ssh-tunnel.sh 'systemctl status autopost'   # 遠端執行指令
#
# 需要:
#   - tools/cloudflared-windows-amd64.exe(本檔同目錄,已附)
#   - C:/Users/simon/Downloads/server_key.pem
set -euo pipefail

KEY="${AUTO_POST_KEY:-C:/Users/simon/Downloads/server_key.pem}"
HOST="ssh.skad126.tech"
HERE="$(cd "$(dirname "$0")" && pwd)"
CF="$(cygpath -w "$HERE/cloudflared-windows-amd64.exe" 2>/dev/null || echo "$HERE/cloudflared-windows-amd64.exe")"

exec ssh \
  -o "ProxyCommand=\"$CF\" access ssh --hostname $HOST" \
  -o StrictHostKeyChecking=accept-new \
  -o ServerAliveInterval=30 \
  -i "$KEY" \
  "azureuser@$HOST" "$@"
