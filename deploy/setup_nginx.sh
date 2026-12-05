#!/usr/bin/env bash
# 在 Ubuntu 上把審核台(127.0.0.1:8765)放到 nginx 後面,加上帳密與 Let's Encrypt HTTPS。
# 用法: sudo bash setup_nginx.sh <domain> <user> <password> <email>
set -euo pipefail

DOMAIN="${1:?需要 domain}"
AUTH_USER="${2:?需要使用者名稱}"
AUTH_PASS="${3:?需要密碼}"
EMAIL="${4:?需要 email}"

export DEBIAN_FRONTEND=noninteractive

echo "==> 安裝 nginx / certbot / htpasswd"
apt-get update -qq
apt-get install -y -qq nginx apache2-utils certbot python3-certbot-nginx >/dev/null

echo "==> 建立帳密"
htpasswd -bc /etc/nginx/.htpasswd "$AUTH_USER" "$AUTH_PASS"
chown root:www-data /etc/nginx/.htpasswd
chmod 640 /etc/nginx/.htpasswd

echo "==> 寫入站台設定"
cat > /etc/nginx/sites-available/autopost <<CONF
server {
    listen 80;
    listen [::]:80;
    server_name ${DOMAIN};

    client_max_body_size 20m;
    server_tokens off;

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

ln -sf /etc/nginx/sites-available/autopost /etc/nginx/sites-enabled/autopost
rm -f /etc/nginx/sites-enabled/default
nginx -t
systemctl enable --now nginx
systemctl reload nginx

echo "==> 申請憑證(${DOMAIN})"
if certbot --nginx -d "$DOMAIN" --non-interactive --agree-tos -m "$EMAIL" --redirect --keep-until-expiring; then
    echo "CERT_OK"
else
    echo "CERT_FAILED(稍後會提供自簽憑證方案)"
fi

systemctl reload nginx
nginx -t
