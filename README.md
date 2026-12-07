# IG 投稿自動化工作流

[![tests](https://github.com/Skad126/IG_AUTO_POSTER/actions/workflows/tests.yml/badge.svg)](https://github.com/Skad126/IG_AUTO_POSTER/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

把「Google 表單投稿」自動變成「IG 貼文」的一條龍工具:抓取投稿 → 內容把關 → 套模板排版成圖片 → 產生文案 → 你在本機審核台按一下 → 自動發佈到 Instagram。

```
Google 表單
   │  投稿者填寫
   ▼
Google 試算表(回覆)
   │  每 3 分鐘自動抓取 CSV
   ▼
內容檢查(字數 / 禁用詞) ──不合格──▶ 略過
   │
   ▼
Pillow 排版:文字自動斷行、自動字級、置中
   │
   ▼
本機審核台 http://127.0.0.1:8765  ◀── 你:改文案 / 核准 / 略過
   │  核准
   ▼
Instagram Graph API(官方)──▶ 貼文上線
```

- 全程免付費、免雲端主機,跑在你自己的電腦上。
- 只用 Python 標準函式庫 + Pillow,沒有複雜框架。
- 預設「先審核再發」,避免自動發錯內容。

---

## 目錄

1. [5 分鐘看到成品](#1-5-分鐘看到成品)
2. [Google 表單 → CSV 連結](#2-google-表單--csv-連結)
3. [模板圖與排版](#3-模板圖與排版)
4. [設定 Instagram 官方 API](#4-設定-instagram-官方-api)
5. [圖片網址(圖床)](#5-圖片網址圖床)
6. [填設定檔並檢查](#6-填設定檔並檢查)
7. [日常使用(審核台、自動略過規則)](#7-日常使用)
8. [設定欄位說明](#8-設定欄位說明)
9. [開機自動啟動](#9-開機自動啟動)
10. [常見問題](#10-常見問題)
11. [風險與限制](#11-風險與限制)
12. [專案結構](#12-專案結構)

---

## 1. 5 分鐘看到成品

不需要 Google 表單、不需要 IG 帳號,先看排版與審核台長什麼樣:

```bat
python -m app demo --reset
python -m app review --open
```

瀏覽器會開啟 <http://127.0.0.1:8765>,你會看到 5 筆示範投稿:左邊是自動排好的圖片,右邊是可編輯的文案。此時按「核准並發布」會失敗,因為還沒設定 IG 憑證——這是正常的。

想單獨測排版:

```bat
python -m app render --text "凌晨三點,我又想起你說過的那句話。" --author "阿晴"
```

輸出圖片在 `output\`,同時會印出文案。

> 沒有安裝 Python?先安裝 <https://www.python.org/downloads/>(勾選 Add python.exe to PATH),或直接雙擊 `setup.bat` / `start.bat`,腳本會自動找可用的 Python 並安裝 Pillow。

---

## 2. Google 表單 → CSV 連結

**不需要 Google Cloud 專案、不需要 API 金鑰。** 只要把回覆表「發布到網路」即可。

1. 開啟表單 → 回應 → 點綠色試算表圖示,開啟回覆試算表。
2. 選單 **檔案 → 共用 → 發布到網路**。
3. 左邊選「**回覆 1**」工作表(不是整份文件),右邊格式選「**逗號分隔值 (.csv)**」。
4. 按「發布」→ 複製產生的網址(長得像 `https://docs.google.com/spreadsheets/d/e/2PACX-.../pub?gid=0&single=true&output=csv`)。
5. 貼進 `config.json` 的 `source.csv_url`。

驗證方式:把網址貼到瀏覽器,應該直接下載或顯示 CSV 內容。

### 兩種 CSV 網址的差別

| 來源 | 網址長相 | 前提 |
| --- | --- | --- |
| 檔案 → 下載 → CSV(複製連結) | `.../spreadsheets/d/<ID>/export?format=csv` | 試算表維持「知道連結的人可以檢視」 |
| 檔案 → 共用 → 發布到網路 | `.../spreadsheets/d/e/2PACX-.../pub?output=csv` | 需要實際按過「發布」 |

兩種都能用。若哪天把共用改回「私人」,第一種會失效,要改用第二種。

### 欄位名稱

程式會自動辨識常見欄位名稱(投稿內容 / 內文 / 內容、暱稱 / 名稱、圖片 / 照片、Timestamp)。若你的表單欄位名稱不同,在設定檔指定:

```json
"columns": { "text": "你想說的話", "author": "怎麼稱呼你", "image": "附圖" }
```

### 只處理「新」投稿

第一次啟動時,程式會把**已存在的舊回覆全部標記為略過**,只處理之後進來的新投稿,避免一次爆量發文。若你想連舊回覆一起處理,把 `source.skip_existing` 設為 `false`,或在啟動前先清空 `state\auto_post.db`。

---

## 3. 模板圖與排版

做法是:把「中央可以放文字」的區域量出來,填進 `template.text_box`。以下是一個 1220 × 1220 的方形模板為例(白底 + 浮水印、中央黑色版面、頂部白色「投稿內容」標籤):

```json
"text_box": { "x": 250, "y": 366, "width": 720, "height": 540 }
"canvas": { "width": 1220, "height": 1220 }
"color": "#FFFFFF"
```

要換模板:

1. 把圖放進 `templates\`(PNG/JPG 皆可,尺寸不限)。
2. 修改 `config.json`:

```json
"template": {
  "image": "templates/我的模板.png",
  "canvas": { "width": 1220, "height": 1220 }
}
```

`canvas` 要跟模板圖一致,否則程式會等比裁切填滿(cover),可能裁掉邊緣。

3. 對位:執行

```bat
python -m app template
```

會產生 `output\template_preview.png`,在你的模板上畫出:

- 🔴 紅色框 = 文字會排進的區域(`text_box`)
- 🔵 藍線 = 作者署名位置(`author.y`)
- 🟢 綠線 = 浮水印位置(`watermark.y`)

用看圖工具量出想要的像素座標(以左上角為原點),填回 `text_box` 的 `x / y / width / height` 即可。改完再跑一次 `python -m app render --text "測試"` 確認。

常用調整:

| 想要 | 改哪裡 |
| --- | --- |
| 字太大/太小 | `font_size.max` / `font_size.min` |
| 行距太鬆 | `line_spacing`(1.35 較緊密,1.5 較鬆) |
| 文字顏色 | `color`(十六進位色碼;黑底請用 `#FFFFFF`) |
| 靠左對齊 | `align: "left"` |
| 文字要描邊(背景花俏時) | `stroke.enabled: true`,`stroke.width: 4` |
| 加陰影 | `shadow.enabled: true` |
| 不要顯示投稿者 | `author.enabled: false` |
| 換字型 | `font` 指向 `.ttf` / `.ttc`,Windows 內建微軟正黑體在 `C:/Windows/Fonts/msjhbd.ttc` |

### 表情符號(emoji)

emoji 會自動用系統的彩色 emoji 字型繪製(Windows 是 `seguiemj.ttf`,macOS 是 Apple Color Emoji,Linux 找 Noto Color Emoji),不會變成空心方框。程式會自動找字型,找不到才退回主字型。

> Linux 的 `NotoColorEmoji.ttf` 是**點陣字型,只支援 109px 這個字級**,程式會自動以該字級繪製再縮放到你要的大小,所以縮小後依然清楚(這就是為什麼在公司伺服器上 emoji 不會變方框)。

排版時 emoji 被視為一個整體,不會被拆到兩行;若某行放不下,它會整組換到下一行。

投稿原文裡的換行會保留(空一行 = 段落間距一半),但程式不會自己發明換行 — 想要分段就在表單裡按 Enter。

### AI 幫文字斷行(不拆詞)

程式預設是「湊滿一行就換行」,中文字沒有空格,很容易把「陸運會」「唔好」「身邊嘅」切成兩行。
開啟 `template.ai_linebreak`(設定頁的「AI 幫文字斷行」)後會多一步:

1. 請 DeepSeek 把文字切成**不可拆的語意單位**(詞、短語),例如 `陸運會` / `嗰一日` / `打瀉咗`
2. 程式再依實際字寬把這些單位塞進每一行,所以「一行能放幾個字」還是由字型決定
3. 單位整體接回原文,必須一字不差(外加的規則:助詞「嘅、咗、喺」會自動黏回前一個單位)

好處是每一行都停在詞的邊界,不會出現「身
邊」這種斷法;代價是每篇多一次 API 呼叫(約 0.5–1 秒)。

AI 沒開、沒金鑰、回應格式不對或字數不符時,**自動退回原本的按字數換行**,不會因此發不出文。
關閉方式:設定頁取消勾選,或把 `template.ai_linebreak` 設成 `false`。


### 文字太長怎麼辦

字級會自動從 `font_size.max` 往下縮到 `font_size.min`,仍放不下時會在**句末**截斷(不會出現半句話),圖片下方不會被切掉。截斷只影響圖片,貼文文案仍是完整內容。

以目前模板為例:約 90 字以內用最大字級,190 字左右開始截斷。若想放更多字,把 `text_box.height` 加大、`font_size.min` 調小(但手機上會變小,不建議低於 34)。

---

## 4. 設定 Instagram 官方 API

> 官方 API **只支援商業帳號 / 創作者帳號**。個人帳號無法使用(見 [風險與限制](#11-風險與限制))。

### 4.0 先選一種登入方式

Meta 現在有兩條官方路線,發文流程一樣,只差「用什麼 token、打哪個網域」:

| 方式 | 需不需要 FB 粉專 | 網域 | 設定區塊 |
| --- | --- | --- | --- |
| `graph_api`(Facebook 登入) | **要** | `graph.facebook.com` | `publish.graph.*` |
| `instagram_login`(Instagram 登入) | **不用** | `graph.instagram.com` | `publish.instagram_login.*` |

兩者都支援。**沒有粉專就選 `instagram_login`**,省掉建粉專與連結的步驟。

### 4.1 確認 / 升級帳號

1. IG App → 個人檔案 → 右上角選單 → **設定和隱私 → 帳號類型和工具 → 帳號類型**。
2. 若顯示「個人帳號」,切換為 **商業帳號**(免費),過程中需要選擇或建立一個 Facebook 粉專。
3. 若還沒有粉專:Facebook → 粉絲專頁 → 建立,填個名字即可(可設為不公開)。

### 4.2 建立 Meta 應用程式

1. 前往 <https://developers.facebook.com/apps/> → **建立應用程式**。
2. 用途選「**其他**」→ 類型選「**商業 (Business)**」。
3. 進入應用程式後,在「新增產品」加入 **Instagram**(Instagram API setup with Facebook login)。
4. 左側 **Instagram → API 設定** → 連結你的粉專與 IG 帳號。
5. 需要的權限:
   - `instagram_basic`
   - `instagram_content_publish`
   - `pages_show_list`
   - `pages_read_engagement`
   - `business_management`(部分帳號需要)

> 應用程式在「開發模式」時,只有被加入「角色 → 測試人員」的帳號能使用。自己開發自己用,把你自己加為管理員即可,不必送審。

### 4.3 取得 Access Token 與 IG 帳號 ID

最省事的方式是用 **Graph API Explorer**:

1. 開啟 <https://developers.facebook.com/tools/explorer/>。
2. 右上角選你的應用程式,按 **Generate Access Token**,勾選上面列出的權限,授權。
3. 在查詢框依序執行(把 `{page-id}` 換成你的粉專 ID):

```
GET /me/accounts
→ 找到你的粉專,複製 id 與 access_token

GET /{page-id}?fields=instagram_business_account
→ 得到 instagram_business_account.id,這就是 ig_user_id
```

4. 這個 token 只有 1 小時。換成長期(60 天)token:

```
GET /oauth/access_token?grant_type=fb_exchange_token
    &client_id={你的 App ID}
    &client_secret={你的 App Secret}
    &fb_exchange_token={剛剛的短效 token}
```

回傳的 `access_token` 就是 60 天有效的長期 token。**請貼進 `config.json` 或 `secrets.json`,不要放上網。**

> **粉專的 Page Access Token 本身通常是長期有效**;若你有拿到 Page Token,也可以直接用它發文。程式兩種都吃。

### 4.3B 已經有系統使用者存取權杖(SUAT)的話

如果你的 App 是「Instagram API(統一登入)」,而且在 **2. 生成訪問口令** 拿到的是 `EAA...` 開頭、到期日「永不」的**系統使用者存取權杖**,可以直接用,不必再走 Facebook 登入流程:

```bat
:: 1. 找出系統使用者被指派的 IG 帳號
GET /v23.0/me/assigned_instagram_accounts?fields=id,username&access_token=你的TOKEN
→ {"data":[{"id":"178414...","username":"你的帳號"}]}

:: 2. 確認發文額度(順便驗證權限)
GET /v23.0/{ig-id}/content_publishing_limit?fields=quota_usage,config&access_token=你的TOKEN
→ {"data":[{"quota_usage":0,"config":{"quota_total":100,"quota_duration":86400}}]}
```

把 `publish.provider` 設為 `graph_api`,token 與 `ig_user_id` 填在 `publish.graph`(或 `secrets.json`)。查詢與發文都走 `graph.facebook.com`,即使 App 的產品名稱寫的是「Instagram 登入」。

> **API 不能刪除已發佈的貼文**。發錯了要到 IG App 手動刪除,程式沒有刪文功能。

### 4.4 填入設定

`config.json`:

```json
"publish": {
  "provider": "graph_api",
  "graph": {
    "ig_user_id": "17841400000000000",
    "access_token": "EAAG...",
    "api_version": "v21.0"
  }
}
```

或改用環境變數(更安全):

```bat
set IG_USER_ID=17841400000000000
set IG_ACCESS_TOKEN=EAAG...
```

---

## 4B. 走 Instagram 登入(不用粉專)

如果你在 Meta 應用程式裡加的是「**Instagram API(統一登入)/ API setup with Instagram login**」,照這個做:

1. 應用程式 → 產品 → **Instagram** → **API setup with Instagram login**。
2. 右上「權限」確認勾了 `instagram_basic`、`instagram_content_publish`(訊息類權限不需要)。
3. 頁面下方 **2. 生成訪問口令** → **添加 Instagram 帳戶** → 用你的 IG 帳號登入並授權。
4. 產生出來的 token 就是 Instagram 使用者 token,有效期 **60 天**。把 token 記下來。
5. 填設定:

```json
"publish": {
  "provider": "instagram_login",
  "instagram_login": {
    "ig_user_id": "",
    "access_token": "IGAA...",
    "api_version": "v21.0"
  }
}
```

`ig_user_id` **可以留空**,程式會用 `GET /me?fields=user_id,username` 自動取得。

> **開發模式**:應用程式還是「開發」狀態時,只有被加入「應用程式角色 → Instagram 測試人員」的帳號能發文。自己的帳號加進去就好,不需要送審。

> **60 天到期**:用
> `GET https://graph.instagram.com/refresh_access_token?grant_type=ig_refresh_token&access_token={token}`
> 可以再續 60 天,程式不會自動續,記得標在行事曆上。

---

## 5. 圖片網址(圖床)

Instagram 的 API 只能讀取**公開的 HTTPS 圖片網址**,不接受本機檔案,所以圖片必須先上傳到圖床。

### 目前使用:auto(自動挑一個能用的)

`config.json` 已設為:

```json
"publish": { "image_host": { "provider": "auto" } }
```

程式會依序嘗試下面幾個免註冊圖床,第一個成功就停:

| 順序 | 圖床 | 網域 | 檔案保留 | 備註 |
| --- | --- | --- | --- | --- |
| 1 | catbox | `files.catbox.moe` | 永久 | 家用網路可用;**資料中心 IP 會被回 `Invalid uploader`** |
| 2 | pomf | `pomf2.lain.la` | 永久 | Azure / VPS 實測可用 |
| 3 | litterbox | `litterbox.catbox.moe` | 72 小時 | catbox 的臨時版 |
| 4 | tmpfiles | `tmpfiles.org` | 1 小時 | 最後手段 |

全部失敗才會回報錯誤(錯誤訊息會列出每個圖床的原因)。想固定用某一個,把 `provider` 改成 `catbox` / `pomf` / `litterbox` / `tmpfiles` / `cloudinary` 即可。

> 注意:第 3、4 個是**會過期**的服務。若你的發文流程是「排好圖 → 過幾小時才按核准」,圖片可能在發布前就失效;家用或 VPS 建議讓順序停在前兩個。

### 想更穩:改用 Cloudinary

Cloudinary 免費方案(25 GB/月)可以管理、刪除、加速圖片,適合長期經營:

1. 註冊 <https://cloudinary.com/users/register_free>(不用信用卡)。
2. 登入後到 **Dashboard**,記下 **Cloud name**。
3. 到 **Settings(齒輪)→ Upload → Upload presets → Add upload preset**。
4. **Signing Mode 選 `Unsigned`**,Preset name 隨便取(例如 `auto_post`),儲存。
5. 填入設定:

```json
"publish": {
  "image_host": {
    "provider": "cloudinary",
    "cloud_name": "你的 cloud name",
    "upload_preset": "auto_post"
  }
}
```

---

## 6. 填設定檔並檢查

```bat
python -m app check
```

會逐項檢查:模板圖、字型、CSV 連結、IG 憑證(會實際呼叫 API 驗證)、圖床設定、資料庫。

全部通過會顯示 `設定檢查通過 ✅`。

> 憑證建議放在 `secrets.json`(已列入 `.gitignore`),格式與 config.json 相同,程式會自動合併:
>
> ```json
> { "publish": { "graph": { "ig_user_id": "...", "access_token": "..." } } }
> ```

---

## 7. 日常使用

### 啟動

雙擊 `start.bat`,或:

```bat
python -m app run
```

程式會:

- 每 `source.poll_seconds` 秒(預設 60 秒)抓一次新投稿並排版;
- 每 30 秒檢查是否有「已核准但還沒發」的貼文並發布;
- 開啟審核台 <http://127.0.0.1:8765>。

不用等自動抓取:審核台右上角的 **立即檢查新投稿** 會馬上連到試算表抓一次(等同 `python -m app poll`)。抓完列表會自動重整。

### 審核台操作

| 按鈕 | 作用 |
| --- | --- |
| **立即檢查新投稿** | 馬上抓一次試算表,不用等下一輪 |
| **核准並發布** | 使用文字框中的文案立即發佈(可先修改文案) |
| **略過這則** | 不發布,永遠不再出現 |
| **重新排版** | 依目前文字重新產生圖片(改了模板設定後很好用) |
| **查看原始投稿文字** | 對照投稿者原文 |
| **拖曳虛線框 + 字級** | 這一篇單獨調整文字位置/大小,按「套用排版」立即重畫 |
| **還原預設** | 取消這一篇的手動排版,回到設定頁的預設值 |
| **🗑 清空已完成** | 刪掉「已發布 / 已略過 / 失敗」的紀錄與圖片檔(待審核的不動) |
| **清空全部紀錄** | 連待審核的也一起刪,適合整個重來 |
| 每列的 **↩** | 把已略過/失敗的投稿**轉回待審核**,重新排進佇列 |
| 每列的 **✕** | 只刪那一筆紀錄(含圖片檔) |

> **略過與刪除都會「封存」**:被略過(含按「略過這則」)或刪除的投稿會記進封存清單,
> 之後抓取時**直接跳過**,就算紀錄被「清空」也一樣——同一則不會再冒出來。
> 想讓它回來,按該列的 **↩**(轉回待審核)就會一併解除封存。
>
> 只有「**清空全部紀錄**」會連封存清單一起清掉(整個重來),之後試算表上的投稿會全部重新匯入一次。

判斷「是不是同一則投稿」靠的是**投稿時間 + 暱稱 + 內容**,不是它在試算表裡第幾列,
所以在表單回應中間插入、刪除或排序任何一列,都不會讓舊投稿變成新投稿。

每張卡片標題列會顯示 **投稿於 2026-12-04 18:44(距今 3 小時前)**,用來判斷這則是不是放了很久、要不要先處理。

### 發文配額與「動作太多」錯誤

Instagram 對**每個帳號**有 24 小時發文上限:**100 篇**(官方文件寫的),超過就會回:

```
HTTP 400 User is performing too many actions
你发布的帖子数量超过内容发布 API 所允许的上限。(code=9, subcode=2207042)
```

程式會把這種錯誤當成「**等一下就好**」,不是失敗:

- 該篇維持在「待發布」,不會被標成失敗
- 標題列會顯示 **今日配額 101/100**,每 10 分鐘自動重查
- 配額一釋出就自動繼續發,不用手動重試

短時間連發十幾篇也容易被判成「動作太快」,建議在設定頁把:

| 設定 | 建議值 | 原因 |
| --- | --- | --- |
| 每日上限 `max_per_day` | 20–30 | 遠低於 IG 的 100,留安全邊際 |
| 兩篇最少間隔 `min_interval_minutes` | 5–10 | 模擬真人發文,避免被當機器人 |

### 新投稿通知

有兩種,可以只用第一種:

**1. 瀏覽器通知(Firefox / Chrome / Edge)**

審核台右上角按 **🔔 開啟通知** → 瀏覽器問你時按「允許」。之後每 15 秒會檢查一次,
有新投稿就跳系統通知(標題是 `新投稿 #123 · 阿晴`,內容是投稿前 80 字),分頁標題也會變成 `(2) 投稿審核台`。

前提:**審核台的分頁要開著**(可以縮到背景或最小化,關掉就收不到)。
如果之前按過「封鎖」,點網址列左邊的鎖頭圖示 → 通知 → 允許,再按一次鈴鐺。

**2. ntfy(關掉瀏覽器也收得到,手機也行)**

1. 想一個主題名稱(等於密碼,知道的人就能訂閱),例如 `skadi-post-8f3k2`
2. Firefox 打開 `https://ntfy.sh/<主題>`,按 Allow notifications 訂閱(手機裝 ntfy App 更方便)
3. 把主題填進設定頁的「通知 → ntfy 主題」,儲存

之後有新投稿,伺服器會直接推一則訊息過去,不用開著審核台。
也可以用 `NTFY_TOPIC` 環境變數設定。不想用別人的伺服器就自架 ntfy:
把 `notify.ntfy_server` 改成自己的網址。

#### 單篇手動排版

每張待審核卡片的預覽圖上有一個**虛線框**,就是文字會被排進去的區域:

- **圖片文字** 文字框 → 直接改圖上要放的字,**按 Enter 就是換行**,空一行就是段落間距
- **拖曳框內** → 移動文字位置
- **拖曳右下角圓點** → 改變文字框大小(框越小,字級會自動縮越小)
- 右邊的 **字級** 數字 → 這一篇的字級上限
- 按 **套用排版** → 用目前框的位置重畫圖片
- 按 **還原預設** → 丟掉手動設定,回到設定頁的預設值

手動排版與圖片文字都只影響**那一篇**(存在資料庫的 `layout` / `image_text` 欄位),不會改到設定頁的全域值,也不會改動投稿原文(「查看原始投稿文字」還是能看到原樣)。之後按「核准並發布」會自動用你改過的文字重畫一次再發。

發布成功後會出現在下方「最近紀錄」,並附上貼文連結。失敗會顯示紅色錯誤訊息與「重新發布」按鈕。

### ⚙ 設定頁(不用開 config.json)

審核台右上角的 **⚙ 設定** 會打開 <http://127.0.0.1:8765/settings>,整個設定都能在瀏覽器改:

| 區塊 | 內容 |
| --- | --- |
| 排版位置 | 畫布尺寸、文字框 X/Y/寬/高、行距、最小/最大字級、顏色、對齊 |
| 署名與模板圖 | 是否顯示署名、署名位置/字級/顏色/前綴、模板圖路徑 |
| 貼文文案 | 文案範本、署名行、hashtags、長度上限 |
| 自動略過規則 | 字數上下限、禁用詞、封鎖名單、必須包含、擋連結、擋重複、超過幾小時略過 |
| 發文頻率 | 每日上限、兩篇最少間隔 |
| 抓取設定 | 試算表 CSV 網址、檢查間隔 |

- 右側 **即時預覽** 會隨著你改數字自動重畫(用示範文案),覺得位置不對直接微調,不用先發一篇測試。
- 按 **儲存** 後立即寫回 `config.json`,並自動留一份 `config.json.bak`,改壞了可以還原。
- 數字不合理(文字框超出畫布、最小字級大於最大字級、間隔小於 15 秒…)會直接在頁面上紅字擋下來。
- **檢查間隔** 要重啟程式才生效,其他都是即時。
- token、密碼這類敏感值**不會**出現在設定頁,仍然只放在 `secrets.json`。

### 自動略過規則

投稿進來時會先過一輪檢查,沒過的就標成「已略過」並寫上原因(不會發出去),全部在 `config.json` 的 `moderation` 區塊:

```json
"moderation": {
  "min_chars": 8,
  "max_chars": 400,
  "blocked_words": [],
  "blocked_authors": [],
  "skip_links": false,
  "require_keywords": [],
  "skip_if_older_than_hours": 0,
  "skip_duplicates": true,
  "require_review": true
}
```

| 欄位 | 說明 |
| --- | --- |
| `min_chars` / `max_chars` | 字數上下限。太短的多半是「test」這種測試資料 |
| `blocked_words` | 禁用詞陣列,內容含任一詞就略過,例如 `["廣告", "加LINE"]` |
| `blocked_authors` | 投稿者黑名單(比對「怎麼稱呼你」那一欄,不分大小寫) |
| `skip_links` | `true` = 內容含 http/https/www 就略過(擋廣告) |
| `require_keywords` | 必須全部出現的關鍵字,例如 `["投稿"]` |
| `skip_if_older_than_hours` | 表單時間距今超過 N 小時就略過;`0` = 不檢查 |
| `skip_duplicates` | `true` = 同樣內容已經處理過就略過(預設開) |
| `require_review` | `false` 才會全自動發布,預設一律人工審核 |

幾個實用組合:

- **只收 24 小時內的投稿**:`"skip_if_older_than_hours": 24` — 你出國一週回來,上週的投稿不會一次全湧進審核台。
- **擋廣告**:`"skip_links": true` + `"blocked_words": ["優惠", "私訊"]`。
- **只收特定主題**:`"require_keywords": ["投稿", "投稿內容"]`(陣列裡每一項都要出現)。

每次略過都會留紀錄,在審核台下方「最近紀錄」可以看到 `已略過` + 原因,例如「內容太短(5 字,至少要 8 字)」「投稿時間超過 24 小時(48.0 小時前)」。

> 補充:程式啟動時會把上次發文途中被中斷(關視窗、斷電)而卡在「發布中」的投稿自動改成「失敗」,按「重新發布」即可,不會永遠卡住。

### AI 預審(DeepSeek,選用)

上面的規則只能抓字面(長度、禁用詞、連結),抓不到「這篇在公審別人」「這篇有電話號碼」。想多一層判斷,可以接 DeepSeek:每篇投稿先送給模型判一次,通過才進審核台,不通過就直接標成「已略過」,並在卡片上寫明原因。

**1. 拿 API 金鑰**

到 <https://platform.deepseek.com/api_keys> 註冊 → 建立 API key → 複製 `sk-...`(只顯示一次)。

**2. 填金鑰**(建議放 `secrets.json`,不會進 git)

```json
{
  "ai": { "api_key": "sk-你的金鑰" }
}
```

或設環境變數 `DEEPSEEK_API_KEY`。

**3. 打開設定**

審核台 → ⚙ 設定 → 「AI 審核」區塊 → 勾「啟用 AI 預審」→ 按「測試 AI 連線」,看到綠字就成功了。

| 設定 | 說明 |
| --- | --- |
| `ai.enabled` | 總開關 |
| `ai.model` | 預設 `deepseek-chat`(便宜、夠用) |
| `ai.base_url` | 預設 `https://api.deepseek.com`;想換成別的 OpenAI 相容服務改這裡 |
| `ai.auto_reject` | `true` = AI 判斷不適合就直接略過(預設);`false` = 只標記,仍然進人工審核 |
| `ai.auto_approve` | `true` = AI 通過就直接發,**必須同時**把 `moderation.require_review` 設 `false` 才會生效 |
| `ai.policy` | 額外規則,例如「不收投資、求職、借錢相關內容」 |

三種結果在審核台長這樣:

| 情況 | 卡片顯示 | 流程 |
| --- | --- | --- |
| AI 認為可以發 | 綠標 `AI 判斷:可以發布 · 原因` | 進待審核,你按一下才發 |
| AI 認為不適合 | (在「最近紀錄」)紅字 `AI 退回:原因` | 直接略過,不占版面 |
| API 掛掉 / 沒金鑰 | 灰標 `AI 無法判定 · 錯誤訊息` | **照常進待審核**,不會因此漏稿 |

> 最後一行是刻意的:AI 只是多一層篩網,判斷不了就以人工為準,不會因為 API 掛掉就停擺。

**成本**:`deepseek-chat` 每篇約 300–400 tokens,一分錢以下;一天 50 篇大概台幣幾毛錢。想省就把 `ai.enabled` 關掉,規則式檢查仍會運作。

**隱私**:開啟後,投稿全文會送到 DeepSeek 的伺服器。如果你們的投稿涉及敏感個資,建議維持關閉,或改用自架模型。

> 換句話說:規則式檢查**不會**呼叫網路、免費、瞬間完成;AI 預審**會**呼叫網路、要金鑰、多花一兩秒。兩者可以疊加使用。

### 其他指令

| 指令 | 用途 |
| --- | --- |
| `python -m app poll` | 手動抓一次投稿(不啟動網站) |
| `python -m app publish` | 發布所有已核准的貼文 |
| `python -m app status` | 查看佇列狀態與最近紀錄 |
| `python -m app render --text "..."` | 測試排版 |
| `python -m app template` | 產生模板對位圖 |
| `python -m app demo --reset` | 匯入示範資料 |

### 保護審核台

預設只監聽 `127.0.0.1`,只有本機能開。若想用手機在同一 Wi-Fi 下審核:

```json
"review": { "host": "0.0.0.0", "port": 8765, "token": "自己取一組密碼" }
```

之後用 `http://你的電腦IP:8765/?token=密碼` 開啟。**請務必設定 token**,否則同網段任何人看得到投稿內容並能發文。

---

## 8. 設定欄位說明

```jsonc
{
  "source": {
    "csv_url": "…",          // 試算表 CSV 發布網址
    "poll_seconds": 180,     // 多久抓一次(秒)
    "columns": { "text": "", "author": "", "image": "", "timestamp": "" }, // 欄位名稱對照,留空自動偵測
    "skip_existing": true    // 首次啟動是否略過舊回覆
  },
  "template": {
    "image": "templates/default.png",
    "canvas": { "width": 1220, "height": 1220 },  // 輸出尺寸,須與模板一致
    "font": "C:/Windows/Fonts/msjhbd.ttc",
    "text_box": { "x": 250, "y": 366, "width": 720, "height": 540 }, // 文字區域(像素)
    "font_size": { "min": 36, "max": 84 },        // 自動字級範圍
    "line_spacing": 1.45,
    "align": "center",       // center / left / right
    "color": "#FFFFFF",      // 黑底用白字
    "author": { "enabled": true, "y": 950, "size": 26, "color": "#A8A8A8", "prefix": "— " }
  },
  "caption": {
    "template": "{text}\n\n{author_line}\n\n{hashtags}",  // 可用 {text} {author} {author_line} {hashtags}
    "author_line": "投稿者:{author}",
    "max_length": 2200,      // IG 上限 2200 字
    "hashtags": ["#投稿", "#語錄"]
  },
  "moderation": {
    "min_chars": 8,          // 太短直接略過
    "max_chars": 400,        // 超過會在圖片句末截斷,文案仍完整
    "blocked_words": ["廣告", "代購"],  // 包含即略過
    "blocked_authors": [],   // 投稿者黑名單
    "skip_links": false,     // true = 含連結就略過
    "require_keywords": [],  // 必須全部出現的關鍵字
    "skip_if_older_than_hours": 0, // >0 = 投稿超過 N 小時就略過
    "skip_duplicates": true, // 同樣內容只收一次
    "require_review": true
  },
  "publish": {
    "provider": "graph_api", // graph_api(官方)或 instagrapi(非官方)
    "max_per_day": 10,       // 每日發文上限
    "min_interval_minutes": 30, // 兩篇之間最少間隔
    "image_host": { "provider": "auto" } // auto=catbox→pomf→litterbox→tmpfiles;也可指定 cloudinary
  }
}
```

---

## 9. 開機自動啟動

1. 開始選單搜尋「**工作排程器**」→ 建立基本工作。
2. 觸發程序:**登入時**。
3. 動作:**啟動程式**
   - 程式或指令碼:`C:\Users\你\Desktop\auto_post\start.bat`
   - 開始位置(很重要):`C:\Users\你\Desktop\auto_post`
4. 完成後在該工作按右鍵 → 內容 → 勾選「**不論使用者是否登入都執行**」(需要輸入 Windows 密碼)。
5. 電腦需保持開機、不進入睡眠(設定 → 系統 → 電源 → 螢幕與睡眠 → 睡眠設為「永不」)。

---

## 10. 常見問題

**Q:發文失敗,錯誤是 `(#10) ... permission` 或 403?**
A:token 權限不足或應用程式仍在開發模式。確認 token 有 `instagram_content_publish`,且你的帳號是 App 的管理員/測試人員。必要時重新用 Graph API Explorer 產生 token。

**Q:錯誤提到 `Media upload has failed` / `image_url` 無法讀取?**
A:IG 抓不到圖片。檢查 Cloudinary 的 cloud_name / upload_preset 是否正確,以及 preset 是否為 **Unsigned**。

**Q:token 過期?**
A:短效 token 只有 1 小時,長期 token 60 天。過期後重新用 4.3 的步驟換一個,填入 config.json。錯誤訊息會是 `Error validating access token: Session has expired`。

**Q:`check` 顯示「找不到投稿內容欄位」?**
A:在 `source.columns.text` 填入你表單的實際欄位名稱(要完全一樣,含空格)。

**Q:圖片上的文字位置不對?**
A:跑 `python -m app template` 產生對位圖,直接量像素;或先用 `render` 指令微調,滿意再上線。

**Q:中文顯示成方框?**
A:`template.font` 指向的字型不存在。Windows 請用 `C:/Windows/Fonts/msjhbd.ttc`(微軟正黑體 Bold)或 `msyh.ttc`(雅黑)。

**Q:電腦關機時投稿會漏掉嗎?**
A:不會。Google 表單的回覆都存在試算表裡,下次開機時會一次補齊(依時間順序處理)。

**Q:可以一次發多張圖(輪播)?**
A:目前是單圖。輪播需要改成 carousel container(多個 `is_carousel_item`),屬於後續擴充;需要的話可以再談。

**Q:投稿者附的圖片呢?**
A:把 `template.use_submission_image` 設為 `true`,程式會下載投稿者附圖當背景,並自動壓暗以確保文字可讀。前提是該圖片連結可公開下載(Google Drive 需設為「知道連結的任何人可檢視」)。

---

## 10.5 部署在 Linux 伺服器

完整步驟見 **[docs/deploy-linux.md](docs/deploy-linux.md)**(systemd + nginx + HTTPS、字型安裝、備份)。

最短版本:

```bash
sudo apt install -y python3 python3-venv fonts-noto-cjk fonts-noto-color-emoji
cd /opt/auto_post && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m app check     # 逐步修正它報的問題
./run.sh                          # 或交給 systemd
```

Linux 上要改的三件事:`template.font` 改 Noto CJK 路徑、`review.token` 一定設、`review.host` 留 `127.0.0.1` 由 nginx 轉發。

## 11. 風險與限制

- **官方 API 只支援商業/創作者帳號**,且必須連結粉專。這是 Meta 的規定,沒有繞過的方法。
- IG API **每 24 小時最多發 25 篇**(官方限制),建議 `max_per_day` 設在 10 以下,避免誤觸。
- **`instagrapi`(非官方)有帳號被鎖的風險**。它是模擬手機登入,不建議用在你有價值的帳號上。若真的只能用個人帳號,建議改成「半自動」:程式產生圖片與文案,你手動上傳——這樣零風險。
- token、帳密請勿提交到 Git(`.gitignore` 已排除 `config.json`、`secrets.json`)。
- 內容審核仍建議保留人工把關(`require_review: true`),自動化只省下排版與上傳的時間。

---

## 12. 專案結構

```
auto_post/
├─ start.bat              # 雙擊啟動(自動找 Python、安裝 Pillow)
├─ setup.bat              # 建立 .venv 環境
├─ config.json            # 你的設定(執行 init 時由範例產生)
├─ config.example.json    # 設定範例
├─ requirements.txt
├─ app/
│  ├─ cli.py              # 命令列:init / run / review / poll / render / template / check / demo
│  ├─ config.py           # 設定載入(含 secrets.json 與環境變數覆寫)
│  ├─ state.py            # SQLite 佇列與狀態機
│  ├─ pipeline.py         # 抓取 → 檢查 → 排版 → 入佇列
│  ├─ caption.py          # 文案產生
│  ├─ sources/google_sheet.py  # Google 表單 CSV 解析
│  ├─ render/draw.py      # 中文斷行、自動字級、模板合成
│  ├─ review/server.py    # 本機審核網站
│  └─ publish/            # IG Graph API / 圖床 / 非官方備援
├─ templates/             # 你的模板圖
├─ demo/                  # 示範投稿 CSV
├─ state/                 # SQLite(執行後產生)
└─ output/                # 排版輸出圖片(執行後產生)
```

執行測試:

```bash
python -m unittest discover -s tests -v
```

CI 會在 GitHub Actions 上跑 Ubuntu / Windows × Python 3.10 / 3.12(見 `.github/workflows/tests.yml`)。

---

## 授權

MIT License,詳見 [LICENSE](LICENSE)。你要拿去改成自己的投稿平台、商用、再發布都可以,只要保留版權聲明。

## 注意

- `config.json`、`secrets.json`、`state/`、`output/` 都已在 `.gitignore`,**不要把含 token 的檔案推上 GitHub**。
- 若你 fork 這個專案,記得先跑 `python -m app init` 產生自己的設定,再把 `secrets.json` 填好(參考 `secrets.example.json`)。
