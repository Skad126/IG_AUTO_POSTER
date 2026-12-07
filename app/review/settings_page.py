"""設定頁:直接在瀏覽器改 config.json,不用開文字編輯器。

只暴露「改了有用、改壞了看得出來」的欄位;敏感資料(token、密碼)不在此頁,
仍放在 secrets.json,避免不小心寫進版本控制。
"""

from __future__ import annotations

import copy
import html
from typing import Any

from ..config import get_value, set_value

# 預覽用的示範內容(刻意長短適中,才看得出字級與行距的差別)
SAMPLE_TEXT = "凌晨三點,我又想起你說過的那句話。「有些告別,是為了讓彼此好好長大。」後來我才明白,放下不是忘記。"
SAMPLE_AUTHOR = "小夜"

# kind: int / float / text / bool / color / list / multiline / align
FIELDS: list[tuple[str, list[dict[str, Any]]]] = [
    (
        "排版位置(像素,原點在左上角)",
        [
            {"path": "template.canvas.width", "label": "畫布寬", "kind": "int", "hint": "要和模板圖一致"},
            {"path": "template.canvas.height", "label": "畫布高", "kind": "int", "hint": ""},
            {"path": "template.text_box.x", "label": "文字框 X", "kind": "int", "hint": "左邊界"},
            {"path": "template.text_box.y", "label": "文字框 Y", "kind": "int", "hint": "上邊界"},
            {"path": "template.text_box.width", "label": "文字框寬", "kind": "int", "hint": ""},
            {"path": "template.text_box.height", "label": "文字框高", "kind": "int", "hint": ""},
            {"path": "template.line_spacing", "label": "行距倍數", "kind": "float", "hint": "1.3–1.6 比較好看"},
            {"path": "template.font_size.min", "label": "最小字級", "kind": "int", "hint": "內容多時會縮到這麼小"},
            {"path": "template.font_size.max", "label": "最大字級", "kind": "int", "hint": "內容少時會放大到這麼大"},
            {"path": "template.color", "label": "文字顏色", "kind": "color", "hint": ""},
            {
                "path": "template.align",
                "label": "對齊",
                "kind": "align",
                "hint": "置中 / 靠左 / 靠右",
            },
        ],
    ),
    (
        "署名與模板圖",
        [
            {"path": "template.author.enabled", "label": "顯示署名", "kind": "bool", "hint": "沒有暱稱時會自動留白"},
            {"path": "template.author.y", "label": "署名 Y", "kind": "int", "hint": ""},
            {"path": "template.author.size", "label": "署名字級", "kind": "int", "hint": ""},
            {"path": "template.author.color", "label": "署名顏色", "kind": "color", "hint": ""},
            {"path": "template.author.prefix", "label": "署名前綴", "kind": "text", "hint": "例如「— 」"},
            {"path": "template.image", "label": "模板圖路徑", "kind": "text", "hint": "相對於專案資料夾", "required": True, "wide": True},
        ],
    ),
    (
        "貼文文案",
        [
            {
                "path": "caption.template",
                "label": "文案範本",
                "kind": "multiline",
                "hint": "可用 {text} {author} {author_line} {hashtags}",
            },
            {"path": "caption.author_line", "label": "署名行", "kind": "text", "hint": "投稿者欄位為空時整行會消失"},
            {"path": "caption.hashtags", "label": "Hashtags", "kind": "list", "hint": "用逗號分隔"},
            {"path": "caption.max_length", "label": "文案長度上限", "kind": "int", "hint": "IG 上限 2200"},
        ],
    ),
    (
        "自動略過規則",
        [
            {"path": "moderation.min_chars", "label": "最少字數", "kind": "int", "hint": "太短直接略過"},
            {"path": "moderation.max_chars", "label": "最多字數", "kind": "int", "hint": "圖片會截斷,文案保留"},
            {"path": "moderation.blocked_words", "label": "禁用詞", "kind": "list", "hint": "包含任一詞就略過"},
            {"path": "moderation.blocked_authors", "label": "封鎖的投稿者", "kind": "list", "hint": ""},
            {"path": "moderation.require_keywords", "label": "必須包含", "kind": "list", "hint": "每一項都要出現"},
            {"path": "moderation.skip_links", "label": "內容含連結就略過", "kind": "bool", "hint": "擋廣告"},
            {
                "path": "moderation.skip_if_older_than_hours",
                "label": "投稿超過 N 小時就略過",
                "kind": "float",
                "hint": "0 = 不檢查",
            },
            {"path": "moderation.skip_duplicates", "label": "擋重複內容", "kind": "bool", "hint": ""},
            {"path": "moderation.require_review", "label": "一定要人工審核", "kind": "bool", "hint": "關掉就會自動發布"},
        ],
    ),
    (
        "AI 審核(DeepSeek,選用)",
        [
            {"path": "ai.enabled", "label": "啟用 AI 預審", "kind": "bool",
             "hint": "會多花一次 API 呼叫"},
            {"path": "ai.model", "label": "模型", "kind": "text", "hint": "deepseek-chat 即可"},
            {"path": "ai.base_url", "label": "API 網址", "kind": "text",
             "hint": "https://api.deepseek.com", "wide": True},
            {"path": "ai.timeout", "label": "逾時(秒)", "kind": "int", "hint": ""},
            {"path": "ai.auto_reject", "label": "AI 退回就略過", "kind": "bool",
             "hint": "取消勾選:只標記,仍進人工審核"},
            {"path": "ai.auto_approve", "label": "AI 通過就自動發", "kind": "bool",
             "hint": "需同時關閉「一定要人工審核」"},
            {"path": "ai.policy", "label": "額外規則", "kind": "multiline",
             "hint": "例如:不收投資、求職、借錢相關內容"},
            {"path": "template.ai_linebreak", "label": "AI 幫文字斷行", "kind": "bool",
             "hint": "不把詞拆到兩行;關掉就按字數硬切"},
        ],
    ),    (
        "發文頻率",
        [
            {"path": "publish.max_per_day", "label": "每日上限", "kind": "int", "hint": ""},
            {"path": "publish.min_interval_minutes", "label": "兩篇最少間隔(分鐘)", "kind": "int", "hint": ""},
        ],
    ),
    (
        "通知",
        [
            {"path": "notify.ntfy_topic", "label": "ntfy 主題", "kind": "text",
             "hint": "留空 = 只用網頁通知(分頁要開著)", "wide": True},
        ],
    ),
    (
        "抓取設定",
        [
            {"path": "source.csv_url", "label": "試算表 CSV 網址", "kind": "text", "hint": "", "wide": True},
            {"path": "source.poll_seconds", "label": "檢查間隔(秒)", "kind": "int", "hint": "最小 15"},
        ],
    ),
]


def _value(cfg: dict, field: dict[str, Any]) -> Any:
    return get_value(cfg, field["path"], "")


def _input(field: dict[str, Any], cfg: dict) -> str:
    path = field["path"]
    kind = field["kind"]
    value = _value(cfg, field)
    name = html.escape(path, quote=True)
    if kind == "bool":
        checked = " checked" if value else ""
        return (
            f'<label class="switch"><input type="checkbox" name="{name}" value="1"{checked}>'
            f"<span>{html.escape(field['label'])}</span></label>"
        )
    if kind == "multiline":
        return (
            f'<label class="wide"><span>{html.escape(field["label"])}</span>'
            f'<textarea name="{name}" rows="6">{html.escape(str(value or ""))}</textarea></label>'
        )
    if kind == "list":
        if isinstance(value, list):
            value = ", ".join(str(v) for v in value)
        return (
            f'<label><span>{html.escape(field["label"])}</span>'
            f'<input type="text" name="{name}" value="{html.escape(str(value or ""), quote=True)}"></label>'
        )
    if kind == "align":
        options = [("center", "置中"), ("left", "靠左"), ("right", "靠右")]
        opts = "".join(
            f'<option value="{v}"{" selected" if str(value) == v else ""}>{label}</option>'
            for v, label in options
        )
        return (
            f'<label><span>{html.escape(field["label"])}</span>'
            f'<select name="{name}">{opts}</select></label>'
        )
    if kind == "color":
        val = str(value or "#FFFFFF")
        return (
            f'<label><span>{html.escape(field["label"])}</span>'
            f'<input type="color" name="{name}" value="{html.escape(val, quote=True)}" '
            f'style="width:100%;height:38px;padding:2px"></label>'
        )
    if kind in ("int", "float"):
        step = ' step="0.01"' if kind == "float" else ""
        return (
            f'<label><span>{html.escape(field["label"])}</span>'
            f'<input type="number"{step} name="{name}" '
            f'value="{html.escape(str(value if value != "" else ""), quote=True)}"></label>'
        )
    return (
        f'<label><span>{html.escape(field["label"])}</span>'
        f'<input type="text" name="{name}" '
        f'value="{html.escape(str(value if value is not None else ""), quote=True)}"></label>'
    )


CSS = """
:root{--bg:#F7F8FA;--card:#FFF;--line:#E6E8EC;--ink:#16181D;--muted:#6B7280;--accent:#16181D;--ok:#0F766E;--bad:#B42318}
*{box-sizing:border-box}
body{margin:0;font:15px/1.6 -apple-system,"Segoe UI","Microsoft JhengHei",sans-serif;background:var(--bg);color:var(--ink)}
header{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:14px 22px;background:#fff;border-bottom:1px solid var(--line);position:sticky;top:0;z-index:5}
header h1{margin:0;font-size:17px}
header a{color:var(--muted);text-decoration:none;font-size:13px}
.wrap{display:grid;grid-template-columns:minmax(0,1fr) 380px;gap:22px;padding:22px;align-items:start}
section{background:#fff;border:1px solid var(--line);border-radius:14px;padding:16px 18px;margin-bottom:18px}
section h2{font-size:14px;margin:0 0 12px;color:var(--muted);font-weight:600;letter-spacing:.02em}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:14px 12px}
.field{display:flex;flex-direction:column;gap:5px;min-width:0}
.field.wide{grid-column:1/-1}
.field > label,.field > .switch{display:flex;flex-direction:column;gap:5px;font-size:13px;color:var(--muted)}
.field > .switch{flex-direction:row;align-items:center;gap:8px;color:var(--ink);background:#F7F8FA;border:1px solid var(--line);border-radius:9px;padding:8px 10px}
.field > .switch input{width:16px;height:16px;margin:0}
input[type=text],input[type=number],textarea,select{border:1px solid var(--line);border-radius:9px;padding:8px 10px;font:inherit;font-size:14px;color:var(--ink);background:#fff;width:100%}
textarea{resize:vertical}
.switch{flex-direction:row;align-items:center;gap:8px;color:var(--ink);background:#F7F8FA;border:1px solid var(--line);border-radius:9px;padding:8px 10px}
.switch input{width:16px;height:16px;margin:0}
.hint{font-size:12px;color:#98A2B3;margin-top:-2px}
.actions{display:flex;gap:10px;align-items:center}
button{border:1px solid var(--line);background:#fff;border-radius:10px;padding:9px 16px;font:inherit;font-size:14px;cursor:pointer}
button.primary{background:var(--accent);color:#fff;border-color:var(--accent)}
.preview{background:#fff;border:1px solid var(--line);border-radius:14px;padding:14px;position:sticky;top:76px}
.preview img{width:100%;border-radius:10px;background:#F1F2F4;display:block;min-height:120px}
.preview h2{font-size:14px;margin:0 0 10px;color:var(--muted)}
.msg{padding:10px 14px;border-radius:10px;margin:0 22px 0;font-size:14px}
.msg.ok{background:#ECFDF3;color:#05603A}
.msg.err{background:#FEF3F2;color:var(--bad)}
"""

SCRIPT = """
const form = document.getElementById('settings-form');
const img = document.getElementById('preview-img');
let timer = null;
function refresh(){
  const body = new URLSearchParams(new FormData(form));
  clearTimeout(timer);
  timer = setTimeout(async () => {
    try{
      const res = await fetch('/api/preview', {method:'POST', body, headers:{'Content-Type':'application/x-www-form-urlencoded'}});
      if(!res.ok){ img.style.opacity = .4; return; }
      const blob = await res.blob();
      img.src = URL.createObjectURL(blob);
      img.style.opacity = 1;
    }catch(e){}
  }, 350);
}
form.addEventListener('input', refresh);
form.addEventListener('change', refresh);
window.addEventListener('load', refresh);
const aiBtn = document.getElementById('ai-test');
if (aiBtn) aiBtn.addEventListener('click', async () => {
  const out = document.getElementById('ai-test-result');
  out.textContent = '測試中…';
  try {
    const res = await fetch('/api/ai-test', {method:'POST', headers:{'Content-Type':'application/json'}, body:'{}'});
    const data = await res.json();
    out.textContent = (data.ok ? '✅ ' : '❌ ') + (data.message || '');
  } catch (e) { out.textContent = '❌ ' + e; }
});
"""


def render_settings(cfg: dict, message: str = "", error: str = "") -> str:
    blocks = []
    for title, fields in FIELDS:
        cells = []
        for field in fields:
            cell = _input(field, cfg)
            hint = f'<div class="hint">{html.escape(field["hint"])}</div>' if field.get("hint") else ""
            wide = " wide" if field["kind"] == "multiline" or field.get("wide") else ""
            cells.append(f'<div class="field{wide}">{cell}{hint}</div>')
        extra = ""
        if title.startswith("AI 審核"):
            extra = (
                '<div class="actions" style="margin-top:14px">'
                '<button type="button" id="ai-test">測試 AI 連線</button>'
                '<span id="ai-test-result" class="hint"></span></div>'
            )
        blocks.append(f"<section><h2>{html.escape(title)}</h2><div class='grid'>{''.join(cells)}</div>{extra}</section>")

    banner = ""
    if message:
        banner = f'<div class="msg ok">{html.escape(message)}</div><div style="height:14px"></div>'
    if error:
        banner = f'<div class="msg err">{html.escape(error)}</div><div style="height:14px"></div>'

    return f"""<!doctype html>
<html lang="zh-Hant"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>設定 · 投稿自動化</title><style>{CSS}</style></head>
<body>
<header>
  <h1>設定</h1>
  <div class="actions">
    <a href="/">← 回審核台</a>
    <button class="primary" type="submit" form="settings-form">儲存</button>
  </div>
</header>
{banner}
<main class="wrap">
  <form id="settings-form" method="post" action="/api/settings">
    <input type="hidden" name="_full" value="1">
    {''.join(blocks)}
    <div class="actions"><button class="primary" type="submit">儲存設定</button>
      <span class="hint">改完按儲存,立即生效(抓取間隔除外,需重啟)</span></div>
  </form>
  <aside class="preview">
    <h2>即時預覽</h2>
    <img id="preview-img" alt="排版預覽">
    <div class="hint" style="margin-top:8px">改任何數值都會自動重畫,資料不會存檔直到你按儲存。</div>
  </aside>
</main>
<script>{SCRIPT}</script>
</body></html>"""


def parse_form(form: dict[str, list[str]]) -> tuple[dict[str, Any], list[str]]:
    """把表單轉成 {點號路徑: 值},並回傳錯誤清單。

    設定頁的表單會帶一個隱藏欄位 `_full=1`,代表「所有欄位都在裡面」;
    那時沒出現的 checkbox 就真的是沒勾。若是局部表單(例如只送幾個欄位),
    沒帶到的欄位一律視為「不改」,避免把其他設定清空。
    """
    full_form = "_full" in form
    changes: dict[str, Any] = {}
    errors: list[str] = []
    for _title, fields in FIELDS:
        for field in fields:
            path = field["path"]
            kind = field["kind"]
            if kind == "bool":  # 未勾選的 checkbox 不會送出
                if path in form:
                    changes[path] = True
                elif full_form:
                    changes[path] = False
                continue
            if path not in form:  # 表單沒帶的欄位代表「不改」
                continue
            raw = (form.get(path) or [""])[0]
            if kind in ("int", "float", "list"):
                raw = raw.strip()  # 文字類不清空前後空白(署名後綴「— 」需要那個空格)
            if field.get("required") and not raw.strip():
                errors.append(f"{field['label']}不可空白")
                continue
            if kind == "int":
                try:
                    changes[path] = int(raw)
                except ValueError:
                    errors.append(f"{field['label']}必須是整數")
            elif kind == "float":
                try:
                    changes[path] = float(raw or 0)
                except ValueError:
                    errors.append(f"{field['label']}必須是數字")
            elif kind == "list":
                parts = [p.strip() for p in raw.replace("、", ",").split(",")]
                changes[path] = [p for p in parts if p]
            elif kind == "color":
                changes[path] = raw or "#FFFFFF"
            else:
                changes[path] = raw
    return changes, errors


def validate(changes: dict[str, Any]) -> list[str]:
    """擋掉明顯會把版型弄壞的數值。"""
    errors: list[str] = []
    canvas_w = int(changes.get("template.canvas.width", 1080) or 0)
    canvas_h = int(changes.get("template.canvas.height", 1350) or 0)
    x = int(changes.get("template.text_box.x", 0) or 0)
    y = int(changes.get("template.text_box.y", 0) or 0)
    w = int(changes.get("template.text_box.width", 0) or 0)
    h = int(changes.get("template.text_box.height", 0) or 0)
    if canvas_w < 100 or canvas_h < 100:
        errors.append("畫布尺寸太小")
    if w <= 0 or h <= 0:
        errors.append("文字框寬高必須大於 0")
    if x < 0 or y < 0:
        errors.append("文字框位置不可為負數")
    if x + w > canvas_w or y + h > canvas_h:
        errors.append("文字框超出畫布範圍")

    size_min = int(changes.get("template.font_size.min", 0) or 0)
    size_max = int(changes.get("template.font_size.max", 0) or 0)
    if size_min < 8 or size_max > 200:
        errors.append("字級請介於 8–200")
    if size_min > size_max:
        errors.append("最小字級不可大於最大字級")

    spacing = float(changes.get("template.line_spacing", 1.4) or 0)
    if not 0.9 <= spacing <= 3.0:
        errors.append("行距請介於 0.9–3.0")

    min_chars = int(changes.get("moderation.min_chars", 0) or 0)
    max_chars = int(changes.get("moderation.max_chars", 0) or 0)
    if max_chars and min_chars > max_chars:
        errors.append("最少字數不可大於最多字數")

    if int(changes.get("publish.max_per_day", 1) or 0) < 1:
        errors.append("每日上限至少 1")
    if int(changes.get("publish.min_interval_minutes", 0) or 0) < 0:
        errors.append("發文間隔不可為負")
    if int(changes.get("source.poll_seconds", 60) or 0) < 15:
        errors.append("檢查間隔至少 15 秒")
    return errors


def apply_changes(base: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    """回傳套用後的設定副本(不影響原物件)。"""
    result = copy.deepcopy(base)
    for path, value in changes.items():
        set_value(result, path, value)
    return result
