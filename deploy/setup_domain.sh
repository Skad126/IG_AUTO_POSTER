#!/usr/bin/env bash
# 用 Cloudflare Origin 憑證把審核台放上自己的網域(橘雲代理)。
# 用法: sudo bash setup_domain.sh <domain> <cert.pem> <key.pem> [cf-only]
set -euo pipefail

DOMAIN="${1:?需要網域,例如 skad126.tech}"
CERT="${2:?需要憑證檔路徑}"
KEY="${3:?需要私鑰檔路徑}"
CF_ONLY="${4:-}"

[ -r "$CERT" ] || { echo "找不到憑證:$CERT"; exit 1; }
[ -r "$KEY" ]  || { echo "找不到私鑰:$KEY"; exit 1; }

if [ "$CF_ONLY" = "cf-only" ]; then
    CF_ALLOW=$(curl -fsS https://www.cloudflare.com/ips-v4 | sed 's/^/    allow /; s/$/;/')
    CF_ALLOW6=$(curl -fsS https://www.cloudflare.com/ips-v6 | sed 's/^/    allow /; s/$/;/')
    CF_BLOCK="${CF_ALLOW}
${CF_ALLOW6}
    deny all;"
else
    CF_BLOCK="    # 只允許 Cloudflare 的位址(想要時把 setup_domain.sh 加上 cf-only 參數)"
fi

cat > /etc/nginx/sites-available/autopost-domain <<CONF
server {
    listen 80;
    listen [::]:80;
    server_name ${DOMAIN} www.${DOMAIN};
    return 301 https://\$host\$request_uri;
}

server {
    listen 443 ssl http2;
    listen [::]:443 ssl http2;
    server_name ${DOMAIN} www.${DOMAIN};

    ssl_certificate     ${CERT};
    ssl_certificate_key ${KEY};
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_prefer_server_ciphers on;
    ssl_session_cache shared:SSL:10m;
    ssl_session_timeout 1d;

    client_max_body_size 20m;
    server_tokens off;

${CF_BLOCK}

    location / {
        auth_basic "IG submission review";
        auth_basic_user_file /etc/nginx/.htpasswd;

        proxy_pass http://127.0.0.1:8765;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_read_timeout 120s;
    }
}
CONF

ln -sf /etc/nginx/sites-available/autopost-domain /etc/nginx/sites-enabled/autopost-domain
nginx -t
systemctl reload nginx
echo "==> 完成:https://${DOMAIN}"
