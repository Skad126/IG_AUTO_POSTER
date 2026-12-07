# 部署到 Linux 伺服器

本文以 **Ubuntu 22.04 / 24.04(Debian 家族同理)** 為例,把整套放在 `/opt/auto_post`,用 systemd 常駐、nginx 對外。
其他發行版把 `apt` 換成 `dnf`/`pacman`,字型安裝那行換成對應套件名即可。

---

## 0. 會用到的東西

| 元件 | 用途 | 必要性 |
| --- | --- | --- |
| Python 3.10+ | 執行程式 | 必要 |
| `fonts-noto-cjk` | 中文字型(取代 Windows 的微軟正黑體) | 必要 |
| `fonts-noto-color-emoji` | 彩色 emoji | 建議 |
| systemd | 開機自動啟動、掛掉自動重啟 | 建議 |
| nginx + certbot | 對外提供網址與 HTTPS | 建議 |

程式本身**不裝任何第三方套件**以外的東西會用到 `Pillow`(requirements.txt 只有它),不需要 Node、資料庫伺服器、Redis。

---

## 1. 安裝系統套件

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip git \
                    fonts-noto-cjk fonts-noto-color-emoji
```

只裝 CJK 不含 emoji 的話,表情符號會變黑白或方框;只裝 emoji 不含 CJK,中文會變方框。

---

## 2. 建立使用者與放程式

```bash
sudo useradd --system --create-home --shell /usr/sbin/nologin autopost
sudo mkdir -p /opt/auto_post
sudo chown autopost:autopost /opt/auto_post
```

把程式放上去(三選一):

```bash
# A. 從 git
sudo -u autopost git clone <你的 repo> /opt/auto_post

# B. 從本機 Windows 上傳(在 Windows 的 PowerShell 執行)
scp -r C:\Users\simon\Desktop\auto_post you@server:/tmp/auto_post
sudo mv /tmp/auto_post/* /opt/auto_post/ && sudo chown -R autopost:autopost /opt/auto_post

# C. 打包上傳
tar --exclude='.venv' --exclude='output' --exclude='state' -czf auto_post.tgz .
scp auto_post.tgz you@server:/tmp/ && ssh you@server 'sudo tar -xzf /tmp/auto_post.tgz -C /opt/auto_post'
```

**不要上傳** `secrets.json`(金鑰)到公開 repo;要傳就另外 scp。

---

## 3. 建立虛擬環境

```bash
sudo -u autopost python3 -m venv /opt/auto_post/.venv
sudo -u autopost /opt/auto_post/.venv/bin/pip install --upgrade pip
sudo -u autopost /opt/auto_post/.venv/bin/pip install -r /opt/auto_post/requirements.txt
sudo -u autopost /opt/auto_post/.venv/bin/python -c "import PIL; print(PIL.__version__)"
```

---

## 4. 設定

```bash
sudo -u autopost cp /opt/auto_post/config.example.json /opt/auto_post/config.json
sudo -u autopost cp /opt/auto_post/secrets.example.json /opt/auto_post/secrets.json
sudo -u autopost nano /opt/auto_post/config.json
sudo -u autopost nano /opt/auto_post/secrets.json
sudo chmod 600 /opt/auto_post/secrets.json
```

要改的**只有這幾項**(其餘用預設):

| 設定 | Linux 上的值 |
| --- | --- |
| `source.csv_url` | 你的 Google 試算表 CSV 連結 |
| `source.columns` | 你的表單欄位名稱(如 `投稿內容`、`时间戳记`) |
| `template.image` | 模板圖路徑,例如 `templates/lss_have_secret.jpg` |
| `template.font` | **改成 Linux 字型路徑**:`/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc`(不填也會自動退回,但寫明比較保險) |
| `review.host` / `review.port` | 維持 `127.0.0.1` / `8765`(由 nginx 轉發) |
| `review.token` | **對外一定要設**,建議放 `secrets.json` |

`secrets.json` 只放機密:

```json
{
  "publish": { "graph": { "ig_user_id": "1784...", "access_token": "EAA..." } },
  "ai": { "api_key": "sk-..." },
  "review": { "token": "自己取一串長密碼" }
}
```

> 圖床用 catbox 免註冊,`publish.image_host.provider` 保持 `catbox` 即可,**不需要** Cloudinary。

檢查:

```bash
cd /opt/auto_post
sudo -u autopost .venv/bin/python -m app check
```

應該全部 `[ok]`(IG、AI 會真的打一次 API 驗證)。

---

## 5. 先手動跑一次

```bash
cd /opt/auto_post
sudo -u autopost .venv/bin/python -m app run --no-open
```

看到 `[review] 審核網站已啟動:http://127.0.0.1:8765` 就代表正常(在伺服器本機開瀏覽器或用 `curl -I localhost:8765` 驗)。

`Ctrl+C` 停掉,接著交給 systemd。

---

## 6. systemd 常駐

```bash
sudo cp /opt/auto_post/deploy/autopost.service /etc/systemd/system/autopost.service
sudo nano /etc/systemd/system/autopost.service     # 確認 User=autopost、WorkingDirectory=/opt/auto_post
sudo systemctl daemon-reload
sudo systemctl enable --now autopost
sudo systemctl status autopost --no-pager
sudo journalctl -u autopost -f                     # 即時日誌
```

之後更新程式只要 `sudo systemctl restart autopost`。

機密不想放檔案可以改用環境變數:

```bash
sudo cp /opt/auto_post/deploy/autopost.env.example /opt/auto_post/deploy/autopost.env
sudo chmod 600 /opt/auto_post/deploy/autopost.env
# 取消 autopost.service 裡 EnvironmentFile 那行的註解
```

可用的環境變數見 `app/config.py` 的 `_ENV_MAP`(`DEEPSEEK_API_KEY`、`IG_ACCESS_TOKEN`、`AUTO_POST_CSV_URL`、`REVIEW_TOKEN` …)。

---

## 7. 對外網址(nginx + 帳密 + HTTPS)

### 7.1 沒有網域也能上 HTTPS(sslip.io)

Let's Encrypt 需要一個能驗證的網域名稱。沒有網域時,免費的 `sslip.io` 會把
「把 IP 的點換成破折號」的主機名稱解析回同一個 IP —— 例如 `102.133.185.196`
對應 `102-133-185-196.sslip.io`。把這個名稱填給 certbot 就能拿到受信任的憑證,
手機電腦都不會有警告。

### 7.2 一行安裝(nginx + 帳密 + 憑證)

repo 內附腳本,會安裝 nginx / certbot、建立 `.htpasswd`、寫好反向代理、
申請憑證並設 301 跳轉:

```bash
sudo bash deploy/setup_nginx.sh <你的網域> <使用者名稱> <密碼> <email>
# 例:sudo bash deploy/setup_nginx.sh 102-133-185-196.sslip.io skadi '你的密碼' you@example.com
```

完成後網址是 `https://<網域>`,會先跳出帳密視窗,輸入你設的帳號密碼即可。
換密碼:`sudo htpasswd -b /etc/nginx/.htpasswd <使用者名稱> <新密碼>`。

### 7.3 手動做法

程式只綁 `127.0.0.1`,對外交給 nginx:

```bash
sudo apt install -y nginx certbot python3-certbot-nginx
sudo cp /opt/auto_post/deploy/nginx.conf.example /etc/nginx/sites-available/autopost
sudo nano /etc/nginx/sites-available/autopost      # 改 server_name 與憑證路徑
sudo ln -s /etc/nginx/sites-available/autopost /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d post.example.com           # 自動申請與續期 HTTPS
```

### 7.4 用自己的網域 + Cloudflare 橘雲(推薦有網域的人)

已經有網域而且掛在 Cloudflare 上時,可以完全不對外開 80/443,由 Cloudflare 代理進站,
origin 用 Cloudflare 的 Origin 憑證(15 年免續期),真實 IP 不外露。

1. Cloudflare → DNS:A 記錄(Name `@`)指向伺服器 IP,**Proxy 保持橘雲**;要 www 就再加一筆 CNAME `www` → 你的網域。
2. Cloudflare → SSL/TLS → Overview:模式選 **Full (strict)**。
3. Cloudflare → SSL/TLS → Origin Server → Create Certificate:Hostnames 填 `example.com` 與 `*.example.com`,效期選 15 年,複製憑證與私鑰。
4. 把兩個檔案放上伺服器(私鑰權限 600,只有 root 可讀):

```bash
sudo install -m 644 origin.pem /etc/nginx/ssl/example.com.pem
sudo install -m 600 origin.key /etc/nginx/ssl/example.com.key
sudo bash deploy/setup_domain.sh example.com /etc/nginx/ssl/example.com.pem /etc/nginx/ssl/example.com.key cf-only
```

`cf-only` 會把 nginx 限制成只接受 Cloudflare 的 IP(清單即時從 cloudflare.com/ips-v4 抓),
別人直接打 IP 只會拿到 403。代價是:之後若把橘雲改回灰雲,網站會立刻不通,要重跑一次腳本拿掉 `cf-only`。

驗證(在你自己電腦):

```bash
curl -I https://example.com/          # 401 表示 nginx 的帳密驗證生效
curl -I -u 帳號:密碼 https://example.com/   # 200
```

Origin 憑證只在「Cloudflare → 你的機器」這一段有效,瀏覽器看到的是 Cloudflare 的憑證。
所以 origin 直連(用 IP 或指定 Host)會顯示憑證不受信任,那是正常的。

### 7.5 別忘了雲端防火牆

裝好 nginx 只代表「機器願意接受連線」;**雲端平台的安全群組(NSG / Security Group)預設只開 SSH**,
必須另外放行 80 與 443,否則外部連不進來、certbot 的驗證也會 timeout:

```
Azure   :VM → 網路 → 新增輸入連接埠規則(80、443,TCP,來源 Any)
AWS     :EC2 → 安全性群組 → 輸入規則(HTTP / HTTPS)
GCP     :VPC 網路 → 防火牆 → 建立(0.0.0.0/0 的 tcp:80,443)
```

驗證方式(在你自己電腦跑,不是伺服器上):

```bash
curl -I http://你的網域/            # 應回 301 導向 https
curl -I https://你的網域/           # 應回 401(要帳密)或 200
```

**不要**直接把 8765 開在公網上(即使有 token,也只是多一層薄弱防線)。真的想直接開,至少:

```bash
sudo ufw allow 8765/tcp          # 不建議
sudo -u autopost .venv/bin/python -m app run --no-open --host 0.0.0.0
```

程式偵測到「對外且沒密碼」會印警告,但**不會幫你擋**,請務必自己設 `review.token`。

---

## 8. 備份

要備份的只有三個:

```bash
/opt/auto_post/config.json     # 設定
/opt/auto_post/secrets.json    # 金鑰(異地保管,別放公開備份)
/opt/auto_post/state/state.db  # 投稿紀錄
/opt/auto_post/output/         # 已產生的圖片(可重建,可不備份)
```

範例(crontab 每天 03:00):

```bash
0 3 * * * tar -czf /var/backups/autopost-$(date +\%F).tgz -C /opt/auto_post config.json secrets.json state
```

---

## 9. 常見問題

| 症狀 | 原因與解法 |
| --- | --- |
| 中文變方框/空白 | 沒裝 `fonts-noto-cjk`;或 `template.font` 指到不存在的路徑(後備清單見 `FONT_FALLBACKS`) |
| emoji 是黑白或方框 | 沒裝 `fonts-noto-color-emoji`;`python -m app check` 會列出找到的 emoji 字型 |
| `python3 -m venv` 失敗 | 缺 `python3-venv` 套件 |
| 服務起來馬上死掉 | `journalctl -u autopost -n 50`;常見是 `config.json` 沒建或 JSON 格式錯 |
| 網頁 502 | app 沒在跑(`systemctl status autopost`),或 nginx 的 `proxy_pass` 埠號不一致 |
| 圖片 403/404 | 權限:`sudo chown -R autopost:autopost /opt/auto_post`,並確認 `output/` 可寫 |
| 時間顯示差了 8 小時 | systemd 範本已設 `TZ=Asia/Hong_Kong`;系統時區也要對:`sudo timedatectl set-timezone Asia/Hong_Kong` |
| 發文卡在「發布中」 | 程式重啟時中斷;下次啟動會自動標成失敗,按「重新發布」即可 |
| IG 回 `(#10) Insufficient permissions` | 那是刪文權限,IG API 本來就不能刪貼文,請在 App 手動刪 |
| Google 表單 401 | 試算表改成「私人」了;改用「檔案 → 共用 → 發布到網路 → CSV」的網址 |

---

## 10. 和 Windows 版的差異

| 項目 | Windows | Linux |
| --- | --- | --- |
| 啟動 | `start.bat` | `./run.sh` 或 systemd |
| 字型 | `C:/Windows/Fonts/msjhbd.ttc` | `NotoSansCJK-Bold.ttc` |
| emoji | `seguiemj.ttf`(內建) | 需 `fonts-noto-color-emoji` |
| 開瀏覽器 | `start.bat` 會自動開 | 用 `--no-open`,從自己電腦連網址 |

排版邏輯、設定檔、資料庫格式完全相同 — 可以直接把 `config.json`、`secrets.json`、`state/state.db` 搬過去無縫接續。

## 8. 不用公用 IP:Cloudflare Tunnel(推荐)

把伺服器藏進 Cloudflare Tunnel 之後,機器可以**完全不對外開埠**,甚至不需要公用 IP:
Cloudflare 的邊緣節點接受你的網域流量,再由雲端的 tunnel 連回機器內部的 `127.0.0.1`。

### 8.1 安裝並授權

```bash
curl -sL -o /tmp/cloudflared.deb \
  https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64.deb
sudo dpkg -i /tmp/cloudflared.deb
cloudflared tunnel login      # 會印出一個網址,用瀏覽器授權 skad126.tech
```

### 8.2 建立 tunnel 與設定

```bash
cloudflared tunnel create auto-post
sudo mkdir -p /etc/cloudflared
sudo cp ~/.cloudflared/<TUNNEL-ID>.json /etc/cloudflared/
sudo chmod 600 /etc/cloudflared/<TUNNEL-ID>.json
```

`/etc/cloudflared/config.yml`:

```yaml
tunnel: <TUNNEL-ID>
credentials-file: /etc/cloudflared/<TUNNEL-ID>.json
ingress:
  - hostname: ssh.skad126.tech      # SSH 也走 tunnel
    service: ssh://localhost:22
  - hostname: skad126.tech
    service: https://127.0.0.1:443
    originRequest:
      noTLSVerify: true
      httpHostHeader: skad126.tech
  - service: http_status:404
```

```bash
cloudflared tunnel route dns --overwrite-dns auto-post skad126.tech
cloudflared tunnel route dns --overwrite-dns auto-post ssh.skad126.tech
sudo cloudflared service install
sudo systemctl enable --now cloudflared
```

### 8.3 nginx 要放行本機

若 nginx 有「只允許 Cloudflare IP」的白名單,tunnel 是從 `127.0.0.1` 連進來的,要加一行:

```nginx
allow 127.0.0.1;
```

### 8.4 之後才能拆公用 IP

順序很重要 —— **先在公用 IP 還活著時把 tunnel 與 SSH over tunnel 都驗證過**,
再從 Azure 入口網站「VM → 網路 → 卸離公用 IP 位址」。拆掉之後:

- 網站照常(走 tunnel)
- SSH 改用 `cloudflared access ssh`(見 `tools/ssh-tunnel.sh`)
- `sslip.io` + Let's Encrypt 的備援站台會失效(不再需要)
- 記得把 NSG 的 80/443 關掉,只剩 Cloudflare 一條路
