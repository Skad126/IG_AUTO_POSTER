"""本機審核網站:預覽排版結果、修改文案、核准發文。

啟動後開瀏覽器到 http://127.0.0.1:8765 即可操作,不需要任何雲端服務。
"""

from __future__ import annotations

import html
import io
import json
import os
import threading
import time
import urllib.parse
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable

from ..config import resolve
from ..state import Store
from .settings_page import (
    SAMPLE_AUTHOR,
    SAMPLE_TEXT,
    apply_changes,
    parse_form,
    render_settings,
    validate,
)

STATUS_LABELS = {
    "pending": "待審核",
    "approved": "待發布",
    "posting": "發布中",
    "posted": "已發布",
    "rejected": "已略過",
    "failed": "失敗",
    "skipped": "已略過",
}

STYLE = """
:root{--bg:#f6f5f3;--card:#fff;--line:#e6e2dc;--ink:#1f1d1a;--muted:#8a837a;
--accent:#12100e;--ok:#1f7a4d;--warn:#b45309;--bad:#b42318;--radius:16px}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);
font-family:"Microsoft JhengHei","PingFang TC","Noto Sans TC",system-ui,sans-serif;line-height:1.6}
header{position:sticky;top:0;z-index:10;background:rgba(246,245,243,.92);
backdrop-filter:blur(8px);border-bottom:1px solid var(--line);padding:16px 24px;
display:flex;flex-wrap:wrap;gap:12px;align-items:center;justify-content:space-between}
h1{font-size:18px;margin:0;letter-spacing:.04em}
.stats{display:flex;gap:14px;font-size:13px;color:var(--muted)}
.stats b{color:var(--ink);font-weight:600}
main{max-width:1080px;margin:0 auto;padding:24px 16px 80px}
.grid{display:grid;gap:20px}
.card{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);
overflow:hidden;display:grid;grid-template-columns:320px 1fr;box-shadow:0 1px 2px rgba(0,0,0,.04)}
.card .preview{background:#efece7;display:flex;flex-direction:column;align-items:stretch;justify-content:center;padding:12px;gap:8px}
.card .preview img{width:100%;height:auto;border-radius:10px;display:block}
.shot{position:relative;display:block;width:100%;line-height:0}
.box{position:absolute;border:1.5px dashed rgba(255,255,255,.9);background:rgba(255,255,255,.07);
border-radius:4px;cursor:move;touch-action:none;box-shadow:0 0 0 1px rgba(0,0,0,.25)}
.box .handle{position:absolute;right:-7px;bottom:-7px;width:14px;height:14px;border-radius:50%;
background:#fff;border:1px solid #8a837a;cursor:nwse-resize}
.layout-tools{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:8px;font-size:12px;color:var(--muted)}
.layout-tools input{width:66px;padding:4px 6px;font-size:12px;border:1px solid var(--line);border-radius:8px}
.layout-tools button{padding:5px 10px;font-size:12px;border-radius:9px;border:1px solid var(--line);
background:var(--card);cursor:pointer}
.layout-tools button:hover{border-color:var(--accent)}
button.restore{padding:2px 8px;font-size:12px;line-height:1.4;border-radius:8px;border:1px solid var(--line);
background:var(--card);color:var(--muted);cursor:pointer}
button.restore:hover{border-color:var(--ok);color:var(--ok)}
.card .body{padding:18px 20px;display:flex;flex-direction:column;gap:10px;min-width:0}
.meta{font-size:12px;color:var(--muted);display:flex;gap:10px;flex-wrap:wrap}
.text{margin:8px 0 0;font-size:14px;white-space:pre-wrap;word-break:break-word;
background:#faf9f7;border:1px solid var(--line);border-radius:10px;padding:12px;max-height:220px;overflow:auto}
details summary{cursor:pointer;font-size:12px;color:var(--muted);list-style:none;user-select:none}
details summary::-webkit-details-marker{display:none}
details summary::before{content:"▸ ";color:#b9b1a6}
details[open] summary::before{content:"▾ "}
textarea{width:100%;min-height:120px;resize:vertical;font:inherit;font-size:14px;padding:12px;
border:1px solid var(--line);border-radius:10px;background:#fff;color:var(--ink)}
textarea:focus{outline:2px solid #c9c2b6;outline-offset:1px}
.flabel{font-size:12px;color:var(--muted);margin:10px 0 4px}
.flabel span{color:#b6aea2;margin-left:6px}
.actions{display:flex;gap:10px;flex-wrap:wrap;margin-top:auto}
button{font:inherit;font-size:14px;border-radius:10px;padding:10px 16px;border:1px solid var(--line);
background:#fff;color:var(--ink);cursor:pointer;transition:.15s}
button:hover{border-color:#c9c2b6;background:#faf9f7}
button.primary{background:var(--accent);color:#fff;border-color:var(--accent)}
button.primary:hover{background:#2c2822}
button:disabled{opacity:.45;cursor:not-allowed}
.empty{text-align:center;color:var(--muted);padding:60px 0;border:1px dashed var(--line);border-radius:var(--radius)}
h2{font-size:14px;letter-spacing:.08em;color:var(--muted);margin:36px 0 12px;font-weight:600}
table{width:100%;border-collapse:collapse;font-size:13px;background:var(--card);
border:1px solid var(--line);border-radius:var(--radius);overflow:hidden}
th,td{text-align:left;padding:10px 12px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--muted);font-weight:600;font-size:12px}
tr:last-child td{border-bottom:none}
.badge{display:inline-block;font-size:11px;padding:2px 8px;border-radius:999px;background:#eee9e2;color:#5c554c}
.badge.posted{background:#e6f4ec;color:var(--ok)}
.badge.failed{background:#fdecea;color:var(--bad)}
.badge.approved{background:#fdf3e3;color:var(--warn)}
.ai{display:inline-flex;align-items:center;gap:6px;font-size:12.5px;padding:4px 10px;border-radius:999px;margin:2px 0 6px}
.ai.approve{background:#e6f4ec;color:#0f766e}
.ai.reject{background:#fdecea;color:#b42318}
.ai.error{background:#f2f4f7;color:#475467}
.toast{position:fixed;left:50%;bottom:24px;transform:translateX(-50%) translateY(20px);
background:var(--accent);color:#fff;padding:10px 18px;border-radius:999px;font-size:14px;
opacity:0;transition:.25s;pointer-events:none;z-index:50}
.toast.show{opacity:1;transform:translateX(-50%) translateY(0)}
@media(max-width:760px){.card{grid-template-columns:1fr}.card .preview .shot img{max-height:none;width:100%}}
.h2row{display:flex;align-items:center;justify-content:space-between;gap:12px;margin:28px 0 10px;flex-wrap:wrap}
.h2row h2{margin:0}
.h2actions{display:flex;gap:8px}
.h2actions button{padding:6px 12px;font-size:13px;border-radius:10px;border:1px solid var(--line);background:var(--card);cursor:pointer}
.h2actions button:hover{border-color:var(--bad);color:var(--bad)}
button.del{padding:2px 8px;font-size:12px;line-height:1.4;border-radius:8px;border:1px solid var(--line);background:var(--card);color:var(--muted);cursor:pointer}
button.del:hover{border-color:var(--bad);color:var(--bad)}
"""

SCRIPT = """
async function call(url, payload){
  const r = await fetch(url, {method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify(payload||{})});
  const data = await r.json().catch(()=>({ok:false,message:'回應格式錯誤'}));
  toast(data.message || (data.ok?'完成':'失敗'));
  if(data.ok){ setTimeout(()=>location.reload(), 700); }
}
function toast(msg){
  const el = document.getElementById('toast');
  el.textContent = msg; el.classList.add('show');
  clearTimeout(el._t); el._t = setTimeout(()=>el.classList.remove('show'), 2600);
}
function autosize(t){ t.style.height='auto'; t.style.height=(t.scrollHeight+4)+'px'; }
document.querySelectorAll('textarea').forEach(t=>{ autosize(t); t.addEventListener('input',()=>autosize(t)); });

// ---- 新投稿通知 ----
let lastSeenId = Number(localStorage.getItem('ap_last_id') || 0);
let notifyPrimed = false;
function bellState(){
  const b = document.getElementById('bell'); if(!b) return;
  const on = localStorage.getItem('ap_notify') === '1' && window.Notification && Notification.permission === 'granted';
  b.textContent = on ? '🔔 通知已開啟' : '🔔 開啟通知';
  b.style.background = on ? '#2f6d3f' : '';
  b.style.color = on ? '#fff' : '';
}
function enableNotify(){
  if(!('Notification' in window)){ toast('這個瀏覽器不支援系統通知'); return; }
  if(Notification.permission === 'granted'){
    const on = localStorage.getItem('ap_notify') === '1';
    localStorage.setItem('ap_notify', on ? '0' : '1');
    bellState();
    toast(on ? '已關閉通知' : '已開啟通知');
    if(!on) new Notification('通知已開啟', {body:'有新投稿時會在這裡提醒你'});
    return;
  }
  Notification.requestPermission().then((perm) => {
    if(perm === 'granted'){
      localStorage.setItem('ap_notify', '1'); bellState(); toast('已開啟通知');
      new Notification('通知已開啟', {body:'有新投稿時會在這裡提醒你'});
    } else {
      toast('通知被封鎖了,請點網址列左邊的鎖頭圖示重新允許');
    }
  });
}
async function checkNew(){
  try{
    const r = await fetch('/api/state', {cache:'no-store'});
    const d = await r.json();
    const list = d.pending || [];
    const maxId = list.reduce((m, p) => Math.max(m, p.id), 0);
    document.title = d.counts.pending ? '(' + d.counts.pending + ') 投稿審核台' : '投稿審核台';
    const q = document.getElementById('quota');
    if(q && d.quota && d.quota.total){ q.textContent = d.quota.usage + '/' + d.quota.total; }
    if(!notifyPrimed){
      lastSeenId = Math.max(lastSeenId, maxId);
      localStorage.setItem('ap_last_id', String(lastSeenId));
      notifyPrimed = true;
      return;
    }
    const fresh = list.filter((p) => p.id > lastSeenId).reverse();
    if(!fresh.length){ return; }
    lastSeenId = Math.max(lastSeenId, maxId);
    localStorage.setItem('ap_last_id', String(lastSeenId));
    if(localStorage.getItem('ap_notify') !== '1' || Notification.permission !== 'granted') return;
    fresh.slice(0, 3).forEach((p) => {
      const title = '新投稿 #' + p.id + (p.author ? ' · ' + p.author : '');
      const n = new Notification(title, {body: p.text, tag: 'ap-' + p.id});
      n.onclick = () => { window.focus(); location.reload(); };
    });
  } catch(err) {}
}
bellState();
checkNew();
setInterval(checkNew, 15000);
document.addEventListener('click', (e)=>{
  const btn = e.target.closest('button'); if(!btn) return;
  const card = btn.closest('.card'); const id = card ? Number(card.dataset.id) : null;
  const capEl = card ? card.querySelector('.captiontext') : null;
  const imgEl = card ? card.querySelector('.imgtext') : null;
  const caption = capEl ? capEl.value : '';
  const imageText = imgEl ? imgEl.value : '';
  if(btn.classList.contains('approve')){ btn.disabled=true; call('/api/approve',{id,caption,image_text:imageText}); }
  if(btn.classList.contains('reject')){ btn.disabled=true; call('/api/reject',{id}); }
  if(btn.classList.contains('rerender')){ btn.disabled=true; call('/api/rerender',{id}); }
  if(btn.classList.contains('retry')){ btn.disabled=true; call('/api/retry',{id}); }
  if(btn.classList.contains('restore')){
    const rid = Number(btn.dataset.id); btn.disabled=true; call('/api/restore',{id:rid}); return;
  }
  if(btn.classList.contains('del')){
    if(!confirm('刪除這筆紀錄?圖片檔也會一起刪除。')) return;
    const rid = Number(btn.dataset.id); btn.disabled=true; call('/api/delete-record',{id:rid});
  }
  if(btn.classList.contains('clear')){
    const scope = btn.dataset.scope;
    const text = scope === 'all'
      ? '清空全部紀錄?包含待審核的投稿,圖片檔也會刪除。\\n(「已封存」紀錄也會清除,之後重新抓取會把試算表上的投稿全部再匯入一次。)'
      : '清空已發布 / 已略過 / 失敗的紀錄?圖片檔也會一起刪除。\\n(略過與刪除過的投稿會留在「已封存」清單,不會再被抓回來。)';
    if(!confirm(text)) return;
    btn.disabled=true; call('/api/clear-records',{scope});
  }
});
function initLayout(){
  document.querySelectorAll(".card").forEach((card)=>{
    const box = card.querySelector(".box"); if(!box) return;
    const shot = box.parentElement;
    const cw = Number(card.dataset.cw || 1080), ch = Number(card.dataset.ch || 1350);
    const read = () => ({
      left: parseFloat(box.style.left) || 0, top: parseFloat(box.style.top) || 0,
      width: parseFloat(box.style.width) || 100, height: parseFloat(box.style.height) || 100,
    });
    const write = (p) => {
      box.style.left = p.left + "%"; box.style.top = p.top + "%";
      box.style.width = p.width + "%"; box.style.height = p.height + "%";
    };
    let drag = null;
    box.addEventListener("pointerdown", (e)=>{
      e.preventDefault();
      const rect = shot.getBoundingClientRect();
      drag = {
        mode: e.target.classList.contains("handle") ? "resize" : "move",
        x: e.clientX, y: e.clientY, w: rect.width, h: rect.height, base: read(),
      };
      box.setPointerCapture && box.setPointerCapture(e.pointerId);
    });
    window.addEventListener("pointermove", (e)=>{
      if(!drag) return;
      const dx = (e.clientX - drag.x) / drag.w * 100;
      const dy = (e.clientY - drag.y) / drag.h * 100;
      const p = Object.assign({}, drag.base);
      if(drag.mode === "move"){ p.left += dx; p.top += dy; }
      else { p.width += dx; p.height += dy; }
      p.width = Math.max(10, Math.min(100, p.width));
      p.height = Math.max(5, Math.min(100, p.height));
      p.left = Math.max(0, Math.min(100 - p.width, p.left));
      p.top = Math.max(0, Math.min(100 - p.height, p.top));
      write(p);
    });
    window.addEventListener("pointerup", ()=>{ drag = null; });

    const apply = card.querySelector(".apply-layout");
    if(apply) apply.addEventListener("click", async ()=>{
      const p = read();
      const fmax = Number(card.querySelector(".fmax").value) || undefined;
      const layout = {
        x: Math.round(p.left / 100 * cw), y: Math.round(p.top / 100 * ch),
        width: Math.round(p.width / 100 * cw), height: Math.round(p.height / 100 * ch),
        font_max: fmax,
      };
      apply.disabled = true;
      const res = await fetch("/api/rerender", {method:"POST",
        headers:{"Content-Type":"application/json"},
        body: JSON.stringify({id: Number(card.dataset.id), layout,
          caption: card.querySelector(".captiontext").value,
          image_text: card.querySelector(".imgtext").value})});
      const data = await res.json();
      apply.disabled = false;
      toast(data.message || "已套用");
      if(data.ok && data.image){
        const img = card.querySelector(".shot img");
        if(img) img.src = data.image;
      }
    });

    const reset = card.querySelector(".reset-layout");
    if(reset) reset.addEventListener("click", async ()=>{
      const res = await fetch("/api/rerender", {method:"POST",
        headers:{"Content-Type":"application/json"},
        body: JSON.stringify({id: Number(card.dataset.id), reset_layout: true,
          caption: card.querySelector(".captiontext").value,
          image_text: card.querySelector(".imgtext").value})});
      const data = await res.json();
      toast(data.message || "已還原");
      if(data.ok) setTimeout(()=>location.reload(), 500);
    });
  });
}
initLayout();

async function pollNow(btn){
  const old = btn.textContent; btn.disabled = true; btn.textContent = '檢查中…';
  try{
    const res = await fetch('/api/poll', {method:'POST', headers:{'Content-Type':'application/json'}, body:'{}'});
    const data = await res.json();
    btn.textContent = data.message || '完成';
    setTimeout(()=>location.reload(), 900);
  }catch(err){
    btn.textContent = old; btn.disabled = false;
    toast('檢查失敗,請看啟動視窗的訊息');
  }
}
"""


def _e(value: object) -> str:
    return html.escape(str(value or ""), quote=True)


def _ago(iso: str) -> str:
    raw = (iso or "").strip()
    if not raw:
        return ""
    try:
        stamp = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return ""
    if stamp.tzinfo is None:
        delta = datetime.now() - stamp
    else:
        delta = datetime.now().astimezone() - stamp
    minutes = int(delta.total_seconds() // 60)
    if minutes < 1:
        return "剛剛"
    if minutes < 60:
        return f"{minutes} 分鐘前"
    hours = minutes // 60
    if hours < 24:
        return f"{hours} 小時前"
    return f"{hours // 24} 天前"


def _submitted_text(post: dict) -> str:
    """卡片上顯示「表單投稿時間 + 距今多久」,方便判斷是不是放了很久。"""
    raw = (post.get("submitted_at") or "").strip()
    if not raw:
        return _e((post.get("created_at") or "")[:16].replace("T", " "))
    shown = raw[:16].replace("T", " ")
    ago = _ago(raw)
    return f"投稿於 {shown}" + (f"(距今 {ago})" if ago else "")


def _layout_of(post: dict, cfg: dict) -> tuple[dict, int]:
    """回傳這篇要用的文字框與字級上限(有手動排版就用存下來的)。"""
    tpl = cfg.get("template", {})
    box = dict(tpl.get("text_box", {}) or {})
    font_max = int((tpl.get("font_size", {}) or {}).get("max", 84) or 84)
    raw = (post.get("layout") or "").strip()
    if raw:
        try:
            saved = json.loads(raw)
        except (ValueError, TypeError):
            saved = {}
        if isinstance(saved, dict):
            for key in ("x", "y", "width", "height"):
                value = saved.get(key)
                if isinstance(value, (int, float)):
                    box[key] = value
            if isinstance(saved.get("font_max"), (int, float)):
                font_max = int(saved["font_max"])
    return box, font_max


def _card(post: dict, cfg: dict) -> str:
    image = ""
    if post.get("image_path"):
        image = f'<img src="/img/{post["id"]}" alt="預覽">'
    else:
        image = '<div style="color:var(--muted);font-size:13px">尚未產生圖片</div>'
    ai_badge = ""
    decision = (post.get("ai_decision") or "").strip()
    if decision:
        label = {"approve": "AI 判斷:可以發布", "reject": "AI 判斷:不適合",
                 "error": "AI 無法判定"}.get(decision, f"AI:{decision}")
        reason = (post.get("ai_reason") or "").strip()
        ai_badge = (
            f'<div class="ai {_e(decision)}">{label}'
            + (f' · {_e(reason)[:160]}' if reason else "")
            + "</div>"
        )
    error = ""
    if post.get("status") == "failed" and post.get("error"):
        error = (
            f'<div class="meta" style="color:var(--bad)">錯誤:{_e(post["error"])[:300]}</div>'
            f'<div class="actions"><button class="retry">重新發布</button></div>'
        )
    canvas = cfg.get("template", {}).get("canvas", {}) or {}
    canvas_w = int(canvas.get("width", 1080) or 1080)
    canvas_h = int(canvas.get("height", 1350) or 1350)
    box, font_max = _layout_of(post, cfg)
    box_style = ""
    if post.get("image_path"):
        left = float(box.get("x", 0)) / canvas_w * 100
        top = float(box.get("y", 0)) / canvas_h * 100
        width = float(box.get("width", canvas_w)) / canvas_w * 100
        height = float(box.get("height", canvas_h)) / canvas_h * 100
        box_style = (
            f' style="left:{left:.2f}%;top:{top:.2f}%;width:{width:.2f}%;height:{height:.2f}%"'
        )
    tools = ""
    if post.get("image_path"):
        tools = f"""
        <div class="layout-tools">
          <span title="拖曳虛線框可移動,右下角圓點可縮放">拖曳框調整位置 · 字級</span>
          <input type="number" class="fmax" min="16" max="200" step="2" value="{font_max}">
          <button class="apply-layout primary">套用排版</button>
          <button class="reset-layout">還原預設</button>
        </div>"""
    return f"""
    <article class="card" data-id="{post['id']}" data-cw="{canvas_w}" data-ch="{canvas_h}">
      <div class="preview"><div class="shot">{image}<div class="box"{box_style}><i class="handle"></i></div></div>{tools}</div>
      <div class="body">
        <div class="meta"><span>#{post['id']}</span><span>— {_e(post['author']) or '匿名'}</span>
          <span>{_submitted_text(post)}</span>
          <span class="badge {_e(post['status'])}">{STATUS_LABELS.get(post['status'], post['status'])}</span></div>
        <div class="flabel">圖片文字 <span>可直接修改,按 Enter 就是換行</span></div>
        <textarea class="imgtext" placeholder="要放進圖片的文字">{_e(post.get("image_text") or post["text"])}</textarea>
        <div class="flabel">貼文文案 <span>發到 IG 的說明文字</span></div>
        <textarea class="captiontext" placeholder="貼文文案">{_e(post["caption"])}</textarea>
        <div class="actions">
          <button class="primary approve">核准並發布</button>
          <button class="reject">略過這則</button>
          <button class="rerender">重新排版</button>
        </div>
        {ai_badge}
        <details><summary>查看原始投稿文字</summary><pre class="text">{_e(post['text'])}</pre></details>
        {error}
      </div>
    </article>"""


def _history_row(post: dict) -> str:
    link = ""
    if post.get("permalink"):
        link = f'<a href="{_e(post["permalink"])}" target="_blank" rel="noreferrer">查看貼文</a>'
    error = f'<div style="color:var(--bad);font-size:12px">{_e(post["error"])[:160]}</div>' if post.get("error") else ""
    restore = ""
    if post.get("status") in ("rejected", "skipped", "failed", "posted"):
        restore = (
            f'<button class="restore" data-id="{post["id"]}" title="轉回待審核">↩</button>'
        )
    return (
        f"<tr><td>#{post['id']}</td>"
        f'<td><span class="badge {_e(post["status"])}">{STATUS_LABELS.get(post["status"], post["status"])}</span></td>'
        f"<td>{_e(post['author']) or '匿名'}</td>"
        f"<td>{_e(post['text'])[:80]}{'…' if len(post['text'] or '') > 80 else ''}{error}</td>"
        f"<td>{_e((post.get('posted_at') or post.get('created_at') or '')[:16].replace('T', ' '))}</td>"
        f"<td>{link}</td>"
        f'<td class="rowbtns">{restore}'
        f'<button class="del" data-id="{post["id"]}" title="刪除這筆紀錄">✕</button></td>'
        f"</tr>"
    )


def render_page(store: Store, cfg: dict) -> str:
    try:
        from ..publish import quota_status

        quota = quota_status(cfg, store) or {}
        quota_text = f"{quota['usage']}/{quota['total']}" if quota.get("total") else "-"
    except Exception:  # noqa: BLE001
        quota_text = "-"
    counts = store.counts()
    queue = store.list_by_status("pending", limit=50) + store.list_by_status("failed", limit=20)
    queue.sort(key=lambda p: p["id"])
    recent = store.recent(limit=25)

    cards = "".join(_card(p, cfg) for p in queue) or '<div class="empty">目前沒有待審核的投稿 🌿</div>'
    rows = "".join(_history_row(p) for p in recent) or "<tr><td colspan='6'>尚無紀錄</td></tr>"

    return f"""<!doctype html>
<html lang="zh-Hant"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>投稿審核台</title><style>{STYLE}</style></head>
<body>
<header>
  <h1>投稿審核台</h1>
  <div class="stats">
    <span>待審核 <b>{counts['pending']}</b></span>
    <span>今日配額 <b id="quota">{quota_text}</b></span>
    <span>待發布 <b>{counts['approved']}</b></span>
    <span>已發布 <b>{counts['posted']}</b></span>
    <span>失敗 <b>{counts['failed']}</b></span>
    <button onclick="pollNow(this)" style="padding:6px 12px;font-size:13px">立即檢查新投稿</button>
    <button id="bell" onclick="enableNotify()" style="padding:6px 12px;font-size:13px">🔔 開啟通知</button>
    <button onclick="location.href='/settings'" style="padding:6px 12px;font-size:13px">⚙ 設定</button>
    <button onclick="location.reload()" style="padding:6px 12px;font-size:13px">重新整理</button>
  </div>
</header>
<main>
  <div class="grid">{cards}</div>
  <div class="h2row">
    <h2>最近紀錄</h2>
    <div class="h2actions">
      <button class="clear" data-scope="finished" title="刪除已發布/已略過/失敗的紀錄">🗑 清空已完成</button>
      <button class="clear" data-scope="all" title="連待審核也一起刪除(不建議)">清空全部紀錄</button>
    </div>
  </div>
  <table><thead><tr><th>#</th><th>狀態</th><th>投稿者</th><th>內容</th><th>時間</th><th></th><th></th></tr></thead>
  <tbody>{rows}</tbody></table>
</main>
<div class="toast" id="toast"></div>
<script>{SCRIPT}</script>
</body></html>"""


def _remove_images(rows: list[dict], cfg: dict) -> int:
    """刪掉這些紀錄的圖片檔;只動輸出目錄裡的檔案。"""
    out_dir = resolve(cfg["storage"]["output_dir"])
    removed = 0
    for row in rows:
        raw = str(row.get("image_path") or "")
        if not raw:
            continue
        path = Path(raw)
        try:
            if not path.is_file():
                continue
            if out_dir.resolve() not in path.resolve().parents:
                continue
            path.unlink()
            removed += 1
        except OSError:
            pass
    return removed


def make_handler(
    store: Store,
    cfg: dict,
    on_approve: Callable[[dict], None] | None = None,
    token: str = "",
    on_poll: Callable[[], dict] | None = None,
    config_path: Path | str | None = None,
) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "AutoPostReview/0.1"

        # ---------- 工具 ----------
        def _authorized(self) -> bool:
            if not token:
                return True
            parsed = urllib.parse.urlparse(self.path)
            query = urllib.parse.parse_qs(parsed.query)
            if query.get("token", [""])[0] == token:
                return True
            cookie = self.headers.get("Cookie", "")
            return f"review_token={token}" in cookie

        def _send(self, status: int, body: bytes, content_type: str, extra: dict | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for key, value in (extra or {}).items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)

        def _locate_image(self, post: dict) -> "Path | None":
            """找出圖片檔;找不到就用資料庫裡的文字重畫一次(搬機器後絕對路徑會失效)。"""
            from ..render import render_post

            raw = str(post.get("image_path") or "")
            out_dir = resolve(cfg["storage"]["output_dir"])
            candidates = []
            if raw:
                candidates.append(Path(raw))
                candidates.append(out_dir / raw.replace("\\", "/").rsplit("/", 1)[-1])
            for candidate in candidates:
                try:
                    if candidate.is_file():
                        return candidate
                except OSError:
                    continue
            try:
                layout = None
                if post.get("layout"):
                    layout = json.loads(post["layout"])
                new_path = render_post(
                    post.get("image_text") or post.get("text") or "",
                    post.get("author") or "",
                    cfg,
                    filename=f"post-{post['id']}",
                    layout=layout if isinstance(layout, dict) else None,
                )
            except Exception:  # noqa: BLE001
                return None
            try:
                store.update(post["id"], image_path=str(new_path))
            except Exception:  # noqa: BLE001
                pass
            return new_path

        def _json(self, payload: dict, status: int = 200) -> None:
            self._send(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                       "application/json; charset=utf-8")

        def _read_json(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            if not length:
                return {}
            try:
                return json.loads(self.rfile.read(length).decode("utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError):
                return {}

        def _read_form(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            if not length:
                return {}
            raw = self.rfile.read(length).decode("utf-8", "replace")
            return urllib.parse.parse_qs(raw, keep_blank_values=True)

        def _redirect(self, location: str) -> None:
            self.send_response(HTTPStatus.SEE_OTHER)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, fmt: str, *args) -> None:  # 安靜一點
            return

        # ---------- GET ----------
        def do_GET(self) -> None:  # noqa: N802
            if not self._authorized():
                self._send(401, "需要審核密碼:請以 /?token=你的密碼 開啟".encode("utf-8"),
                           "text/plain; charset=utf-8")
                return
            path = urllib.parse.urlparse(self.path).path
            extra = {}
            if token:
                extra["Set-Cookie"] = f"review_token={token}; Path=/; SameSite=Lax"
            if path == "/":
                self._send(200, render_page(store, cfg).encode("utf-8"), "text/html; charset=utf-8", extra)
                return
            if path.startswith("/img/"):
                try:
                    post_id = int(path.rsplit("/", 1)[-1])
                except ValueError:
                    self._send(404, b"not found", "text/plain")
                    return
                post = store.get(post_id)
                if not post:
                    self._send(404, b"post not found", "text/plain; charset=utf-8")
                    return
                image_path = self._locate_image(post)
                if image_path is None:
                    self._send(404, b"image not found", "text/plain; charset=utf-8")
                    return
                self._send(200, image_path.read_bytes(), "image/jpeg")
                return
            if path == "/api/state":
                pending = store.list_by_status("pending", limit=20)
                from ..publish import quota_status

                self._json({
                    "counts": store.counts(),
                    "quota": quota_status(cfg, store) or {},
                    "pending": [
                        {
                            "id": p["id"],
                            "author": p.get("author") or "",
                            "text": (p.get("text") or "")[:80],
                        }
                        for p in pending
                    ],
                })
                return
            if path == "/settings":
                query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                message = "設定已儲存 ✅" if "saved" in query else ""
                error = (query.get("error") or [""])[0]
                body = render_settings(cfg, message=message, error=error).encode("utf-8")
                self._send(200, body, "text/html; charset=utf-8", extra)
                return
            self._send(404, b"not found", "text/plain")

        # ---------- 設定頁 ----------
        def _handle_settings(self) -> None:
            changes, errors = parse_form(self._read_form())
            errors += validate(changes)
            if errors:
                body = render_settings(cfg, error=";".join(errors)).encode("utf-8")
                self._send(200, body, "text/html; charset=utf-8")
                return

            from ..config import CONFIG_PATH, load_config, load_raw, save_raw, set_value

            target = Path(config_path) if config_path else CONFIG_PATH
            try:
                raw = load_raw(target)
                if target.exists():  # 留一份備份,改壞了還能還原
                    try:
                        target.with_name(target.name + ".bak").write_text(
                            target.read_text(encoding="utf-8"), encoding="utf-8"
                        )
                    except OSError:
                        pass
                for key, value in changes.items():
                    set_value(raw, key, value)
                save_raw(raw, target)
                fresh = load_config(target)
            except Exception as exc:  # noqa: BLE001
                body = render_settings(cfg, error=f"儲存失敗:{exc}").encode("utf-8")
                self._send(200, body, "text/html; charset=utf-8")
                return

            cfg.clear()
            cfg.update(fresh)
            self._redirect("/settings?saved=1")

        def _handle_ai_test(self) -> None:
            from ..ai import AIError, DeepSeekJudge

            judge = DeepSeekJudge(cfg)
            if not judge.enabled:
                self._json({"ok": False, "message": "AI 未啟用或沒有金鑰(放 secrets.json 或環境變數 DEEPSEEK_API_KEY)"})
                return
            try:
                verdict = judge.judge(SAMPLE_TEXT, SAMPLE_AUTHOR)
            except AIError as exc:
                self._json({"ok": False, "message": str(exc)[:300]})
                return
            self._json({
                "ok": True,
                "message": f"{verdict['decision']} · {verdict['reason']}(risk {verdict['risk']})",
            })

        def _handle_preview(self) -> None:
            changes, _errors = parse_form(self._read_form())
            preview_cfg = apply_changes(cfg, changes)
            try:
                from ..render import compose, ensure_template

                try:
                    image = compose(SAMPLE_TEXT, SAMPLE_AUTHOR, preview_cfg)
                except FileNotFoundError:
                    ensure_template(preview_cfg)
                    image = compose(SAMPLE_TEXT, SAMPLE_AUTHOR, preview_cfg)
            except Exception as exc:  # noqa: BLE001
                self._json({"ok": False, "message": f"預覽失敗:{exc}"}, 500)
                return
            buf = io.BytesIO()
            image.convert("RGB").save(buf, "JPEG", quality=88)
            self._send(200, buf.getvalue(), "image/jpeg")

        # ---------- POST ----------
        def do_POST(self) -> None:  # noqa: N802
            if not self._authorized():
                self._json({"ok": False, "message": "未授權"}, 401)
                return
            path = urllib.parse.urlparse(self.path).path

            if path == "/api/preview":
                self._handle_preview()
                return
            if path == "/api/settings":
                self._handle_settings()
                return
            if path == "/api/ai-test":
                self._handle_ai_test()
                return

            payload = self._read_json()

            if path == "/api/poll":
                if not on_poll:
                    self._json({"ok": False, "message": "此服務未啟用抓取功能"}, 400)
                    return
                try:
                    summary = on_poll()
                except Exception as exc:  # noqa: BLE001
                    self._json({"ok": False, "message": f"抓取失敗:{exc}"}, 500)
                    return
                self._json({
                    "ok": True,
                    "message": summary.get("message", "檢查完成"),
                    "counts": store.counts(),
                })
                return

            if path == "/api/delete-record":
                try:
                    del_id = int(payload.get("id"))
                except (TypeError, ValueError):
                    self._json({"ok": False, "message": "缺少投稿編號"}, 400)
                    return
                deleted = store.delete_post(del_id)
                if not deleted:
                    self._json({"ok": False, "message": "找不到這筆投稿"}, 404)
                    return
                files = _remove_images([deleted], cfg)
                self._json({
                    "ok": True,
                    "message": f"已刪除 #{del_id}" + (f"(移除 {files} 張圖)" if files else ""),
                })
                return

            if path == "/api/clear-records":
                scope = str(payload.get("scope") or "finished")
                if scope == "all":
                    statuses = ("pending", "approved", "posting", "posted", "rejected", "failed", "skipped")
                else:
                    statuses = ("posted", "rejected", "failed", "skipped")
                deleted_rows = store.delete_posts(statuses)
                files = _remove_images(deleted_rows, cfg)
                # 「清空全部」= 整個重來,連封存紀錄一起清掉,投稿才會重新被匯入
                tomb = store.clear_tombstones() if scope == "all" else 0
                if not deleted_rows and not tomb:
                    self._json({"ok": True, "message": "沒有可清空的紀錄"})
                    return
                extra = ""
                if files:
                    extra += f",移除 {files} 張圖"
                if tomb:
                    extra += f",清除 {tomb} 筆封存紀錄"
                self._json({
                    "ok": True,
                    "message": f"已清空 {len(deleted_rows)} 筆紀錄" + extra,
                })
                return

            try:
                post_id = int(payload.get("id"))
            except (TypeError, ValueError):
                self._json({"ok": False, "message": "缺少投稿編號"}, 400)
                return
            post = store.get(post_id)
            if not post:
                self._json({"ok": False, "message": "找不到這筆投稿"}, 404)
                return

            if path == "/api/restore":
                if post["status"] == "pending":
                    self._json({"ok": True, "message": "這筆已經是待審核了"})
                    return
                store.set_status(post_id, "pending", error="")
                self._json({"ok": True, "message": f"已把 #{post_id} 轉回待審核"})
                return

            if path == "/api/approve":
                from ..render import render_post

                caption = str(payload.get("caption") or post["caption"])
                image_text = str(payload.get("image_text") or "").strip()
                current_text = (post.get("image_text") or post["text"] or "").strip()
                fields: dict = {"caption": caption}
                if image_text and image_text != current_text:
                    try:
                        layout = json.loads(post.get("layout") or "") or None
                    except (ValueError, TypeError):
                        layout = None
                    if not isinstance(layout, dict):
                        layout = None
                    try:
                        new_path = render_post(
                            image_text, post["author"], cfg, filename=f"post-{post_id}",
                            layout=layout,
                        )
                    except Exception as exc:  # noqa: BLE001
                        self._json({"ok": False, "message": f"排版失敗:{exc}"}, 500)
                        return
                    fields["image_text"] = image_text
                    fields["image_path"] = str(new_path)
                store.update(post_id, **fields)
                store.set_status(post_id, "approved", error="")
                if on_approve:
                    threading.Thread(target=on_approve, args=(post_id,), daemon=True).start()
                self._json({"ok": True, "message": "已核准,正在發布…"})
                return

            if path == "/api/reject":
                store.set_status(post_id, "rejected", error="")
                self._json({"ok": True, "message": "已略過"})
                return

            if path == "/api/rerender":
                from ..render import render_post

                layout = payload.get("layout")
                reset_layout = bool(payload.get("reset_layout"))
                if reset_layout:
                    saved_layout = None
                elif isinstance(layout, dict):
                    saved_layout = layout
                else:
                    try:
                        saved_layout = json.loads(post.get("layout") or "") or None
                    except (ValueError, TypeError):
                        saved_layout = None

                caption = str(payload.get("caption") or post["caption"] or "")
                image_text = str(payload.get("image_text") or "").strip()
                render_text = image_text or post.get("image_text") or post["text"]
                try:
                    new_path = render_post(
                        render_text, post["author"], cfg, filename=f"post-{post_id}",
                        layout=saved_layout,
                    )
                except Exception as exc:  # noqa: BLE001
                    self._json({"ok": False, "message": f"排版失敗:{exc}"}, 500)
                    return
                fields: dict = {"image_path": str(new_path)}
                if caption:
                    fields["caption"] = caption
                if image_text:
                    fields["image_text"] = image_text
                if reset_layout:
                    fields["layout"] = ""
                elif isinstance(layout, dict):
                    fields["layout"] = json.dumps(layout, ensure_ascii=False)
                store.update(post_id, **fields)
                if post["status"] in ("failed", "posted", "rejected", "skipped"):
                    store.set_status(post_id, "pending", error="")
                self._json({
                    "ok": True,
                    "message": "已套用排版" if isinstance(layout, dict) else "已重新排版",
                    "image": f"/img/{post_id}?t={int(time.time() * 1000)}",
                })
                return

            if path == "/api/retry":
                store.set_status(post_id, "approved", error="", attempts=0)
                if on_approve:
                    threading.Thread(target=on_approve, args=(post_id,), daemon=True).start()
                self._json({"ok": True, "message": "已重新送入發布佇列"})
                return

            self._json({"ok": False, "message": "未知的操作"}, 404)

    return Handler


class ReviewServer(ThreadingHTTPServer):
    daemon_threads = True
    # Windows 的 SO_REUSEADDR 會讓兩個程式同時綁同一個埠(請求被舊程式接走,很難查),
    # 所以 Windows 關掉;Linux/macOS 保留,否則服務重啟時會撞上 TIME_WAIT 而起不來。
    allow_reuse_address = os.name != "nt"


def serve(
    cfg: dict,
    store: Store,
    on_approve: Callable[[dict], None] | None = None,
    on_poll: Callable[[], dict] | None = None,
    config_path: Path | str | None = None,
) -> ThreadingHTTPServer:
    review_cfg = cfg.get("review", {})
    host = str(review_cfg.get("host", "127.0.0.1"))
    port = int(review_cfg.get("port", 8765))
    token = str(review_cfg.get("token", "") or "")
    handler = make_handler(
        store,
        cfg,
        on_approve=on_approve,
        token=token,
        on_poll=on_poll,
        config_path=config_path,
    )
    try:
        httpd = ReviewServer((host, port), handler)
    except OSError as exc:
        raise SystemExit(
            f"\n無法啟動審核台:{host}:{port} 已經被占用。\n"
            "很可能你已經開過一個審核台視窗了 — 直接用它就好,或先把舊的關掉再啟動。\n"
            f"(系統訊息:{exc})\n"
        ) from exc
    if host not in ("127.0.0.1", "localhost", "::1") and not token:
        print(
            "[review] ⚠ 你開放了對外連線但沒有設定密碼。"
            "任何知道網址的人都能核准/刪除投稿 — 請在 secrets.json 的 review.token 設一組密碼。",
            flush=True,
        )
    print(f"[review] 審核網站已啟動:http://{host}:{port}" + (f"/?token={token}" if token else ""))
    return httpd
