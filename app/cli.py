"""命令列入口。

常用指令:
    python -m app init        建立設定檔與資料夾
    python -m app run         正式啟動(監控投稿 + 審核網站)
    python -m app review      只開審核網站
    python -m app poll        手動抓一次新投稿
    python -m app render ...  測試排版(不進資料庫)
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
import webbrowser
from pathlib import Path

from .caption import build_caption
from .console import setup_stdio
from .config import CONFIG_PATH, ROOT, bootstrap, load_config, resolve
from .pipeline import Pipeline
from .render import ensure_template, render_post
from .state import Store


def _utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def _store(cfg: dict) -> Store:
    return Store(resolve(cfg["storage"]["database"]))


def cmd_init(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    bootstrap(Path(args.config) if args.config else CONFIG_PATH)
    for key in ("output_dir",):
        resolve(cfg["storage"][key]).mkdir(parents=True, exist_ok=True)
    resolve(cfg["storage"]["database"]).parent.mkdir(parents=True, exist_ok=True)
    template = ensure_template(cfg)
    print("已建立:")
    print(f"  設定檔  {Path(args.config) if args.config else CONFIG_PATH}")
    print(f"  模板圖  {template}")
    print(f"  資料庫  {resolve(cfg['storage']['database'])}")
    print("\n下一步:")
    print("  1) 編輯 config.json,填入 Google 試算表 CSV 連結與 IG 憑證")
    print("  2) 把 config.json 中的 template.image 換成你的模板圖路徑")
    print("  3) 執行 python -m app review 先看排版效果")
    return 0


def cmd_poll(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    store = _store(cfg)
    pipeline = Pipeline(cfg, store)
    try:
        results = pipeline.poll_once()
    except Exception as exc:  # noqa: BLE001
        print(f"[poll] 失敗:{exc}")
        return 1
    print(f"[poll] 完成,新增 {sum(1 for r in results if r['added'])} 筆")
    return 0


def cmd_render(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    text = args.text or "這是一段測試文字,用來確認模板的文字框位置、字級與斷行是否正確。\n\n第二段測試:中文標點,「引號」、逗號,還有英文 words like this."
    author = args.author or "測試投稿者"
    path = render_post(text, author, cfg)
    caption = build_caption(text, author, cfg)
    preview = Path(args.out) if args.out else path
    if args.out:
        import shutil

        shutil.copyfile(path, preview)
    print(f"已輸出:{preview}")
    print("--- 文案預覽 ---")
    print(caption)
    return 0


def cmd_publish(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    store = _store(cfg)
    Pipeline(cfg, store).publish_now()
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    store = _store(cfg)
    counts = store.counts()
    print("狀態統計:", " / ".join(f"{k}={v}" for k, v in counts.items()))
    print("\n最近 10 筆:")
    for post in store.recent(10):
        text = (post["text"] or "").replace("\n", " ")[:40]
        print(f"  #{post['id']:<4} [{post['status']:<8}] {post['author'] or '匿名':<10} {text}")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    from .ai import AIError, DeepSeekJudge

    cfg = load_config(args.config)
    problems = 0

    template = resolve(cfg["template"]["image"])
    if not template.exists():
        print(f"[!] 模板圖不存在:{template}(執行 python -m app init 會自動產生預設模板)")
        problems += 1
    else:
        print(f"[ok] 模板圖:{template}")

    font = Path(cfg["template"]["font"])
    if not font.exists():
        from .render.draw import FONT_FALLBACKS

        found = next((Path(f) for f in FONT_FALLBACKS if Path(f).exists()), None)
        if found:
            print(f"[!] 設定的字型不存在:{font} → 會自動改用 {found}")
        else:
            print(f"[!] 找不到任何中文字型:{font}(Debian/Ubuntu 可 apt install fonts-noto-cjk)")
            problems += 1
    else:
        print(f"[ok] 字型:{font}")

    from .render.draw import EMOJI_FONTS

    emoji_font = next((Path(f) for f in EMOJI_FONTS if Path(f).exists()), None)
    if emoji_font:
        print(f"[ok] emoji 字型:{emoji_font}")
    else:
        print("[!] 找不到彩色 emoji 字型,表情符號會變方框(apt install fonts-noto-color-emoji)")

    if not cfg["source"].get("csv_url"):
        print("[!] 尚未設定 source.csv_url(Google 表單回覆表的 CSV 連結)")
        problems += 1
    else:
        print(f"[ok] 投稿來源:{cfg['source']['csv_url'][:60]}…")

    publisher_name = cfg["publish"].get("provider", "graph_api")
    if publisher_name in ("graph_api", "instagram_login"):
        section = "graph" if publisher_name == "graph_api" else "instagram_login"
        conf = cfg["publish"].get(section, {}) or {}
        token = str(conf.get("access_token", "")).strip()
        user_id = str(conf.get("ig_user_id", "")).strip()
        label = "Instagram API(Facebook 登入)" if section == "graph" else "Instagram API(Instagram 登入)"
        if not token or (section == "graph" and not user_id):
            print(f"[!] {label}憑證未設定(publish.{section}.access_token / ig_user_id)")
            problems += 1
        else:
            try:
                from .publish import get_publisher

                info = get_publisher(cfg).check_account()
                who = info.get("username") or info.get("user_id") or info.get("id") or "?"
                print(f"[ok] {label}:{who}")
            except Exception as exc:  # noqa: BLE001
                print(f"[!] Instagram 驗證失敗:{exc}")
                problems += 1
        host = cfg["publish"].get("image_host", {}) or {}
        if host.get("provider") == "cloudinary" and not (host.get("cloud_name") and host.get("upload_preset")):
            print("[!] Cloudinary 圖床未設定(貼文圖片必須有公開網址)")
            problems += 1
        elif host.get("provider") == "custom" and not host.get("custom_url"):
            print("[!] 圖片上傳網址未設定(publish.image_host.custom_url)")
            problems += 1
        else:
            print(f"[ok] 圖床:{host.get('provider', 'catbox')}")
    elif publisher_name == "instagrapi":
        try:
            import instagrapi  # noqa: F401

            print("[ok] instagrapi 已安裝")
        except ImportError:
            print("[!] 尚未安裝 instagrapi:pip install instagrapi")
            problems += 1

    judge = DeepSeekJudge(cfg)
    ai_cfg = cfg.get("ai", {}) or {}
    if not ai_cfg.get("enabled"):
        print("[ok] AI 預審:未啟用")
    elif not judge.api_key:
        print("[!] AI 預審已啟用但沒有 API 金鑰(secrets.json 的 ai.api_key 或環境變數 DEEPSEEK_API_KEY)")
        problems += 1
    else:
        try:
            verdict = judge.judge("今天下班後下了一場雨,突然很想念很久沒聯絡的朋友。")
            print(f"[ok] AI 預審:{judge.model} → {verdict['decision']}({verdict['reason']})")
        except AIError as exc:
            print(f"[!] AI 預審失敗:{exc}")
            problems += 1
    from .notify import describe as describe_notify

    print(f"[ok] 新投稿通知:{describe_notify(cfg)}")
    from .publish import quota_status as _quota_status

    quota = _quota_status(cfg, _store(cfg), max_age_minutes=0)
    if quota and quota.get("total"):
        flag = "[!]" if quota["usage"] >= quota["total"] else "[ok]"
        note = "(已滿,等配額釋出)" if quota["usage"] >= quota["total"] else ""
        print(f"{flag} Instagram 24 小時發文配額:{quota['usage']}/{quota['total']}{note}")
    store = _store(cfg)
    print(f"[ok] 資料庫:{store.path}")
    print(f"\n共 {problems} 個待處理項目" if problems else "\n設定檢查通過 ✅")
    return 0 if problems == 0 else 1


def _poll_summary(pipeline: Pipeline) -> dict:
    """給審核台「立即檢查新投稿」按鈕用:順手回一句人話。"""
    try:
        results = pipeline.poll_once(verbose=False)
    except Exception as exc:  # noqa: BLE001
        return {"message": f"抓取失敗:{exc}", "added": 0}
    if not results:
        return {"message": "沒有新投稿", "added": 0}
    added = sum(1 for r in results if r.get("reason") == "ok")
    skipped = len(results) - added
    message = f"新增 {added} 筆"
    if skipped:
        message += f",略過 {skipped} 筆"
    return {"message": message, "added": added}


def _bind_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--host", default="", help="綁定位址(預設取設定檔,127.0.0.1;要對外開放用 0.0.0.0)")
    p.add_argument("--port", type=int, default=0, help="連接埠(預設取設定檔 8765)")


def _apply_bind(cfg: dict, args: argparse.Namespace) -> None:
    if args.host:
        cfg["review"]["host"] = args.host
    if args.port:
        cfg["review"]["port"] = int(args.port)


def cmd_review(args: argparse.Namespace) -> int:
    from .review import serve

    cfg = load_config(args.config)
    _apply_bind(cfg, args)
    store = _store(cfg)
    pipeline = Pipeline(cfg, store)
    httpd = serve(
        cfg,
        store,
        on_approve=pipeline.publish_now,
        on_poll=lambda: _poll_summary(pipeline),
        config_path=args.config,
    )
    # 只開著審核台也要持續抓新投稿,否則使用者會以為沒人投稿
    threading.Thread(target=pipeline.run_forever, daemon=True).start()
    url = f"http://{cfg['review'].get('host', '127.0.0.1')}:{cfg['review'].get('port', 8765)}/"
    if args.open:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[review] 已停止")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    from .review import serve

    cfg = load_config(args.config)
    _apply_bind(cfg, args)
    store = _store(cfg)
    pipeline = Pipeline(cfg, store)

    httpd = serve(
        cfg,
        store,
        on_approve=pipeline.publish_now,
        on_poll=lambda: _poll_summary(pipeline),
        config_path=args.config,
    )
    worker = threading.Thread(target=pipeline.run_forever, daemon=True)
    worker.start()

    url = f"http://{cfg['review'].get('host', '127.0.0.1')}:{cfg['review'].get('port', 8765)}/"
    if not args.no_open:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[run] 已停止")
    finally:
        httpd.server_close()
    return 0


def cmd_template(args: argparse.Namespace) -> int:
    """在模板圖上畫出文字框與格線,方便對位。"""
    from PIL import Image, ImageDraw

    cfg = load_config(args.config)
    path = ensure_template(cfg)
    img = Image.open(path).convert("RGB")
    draw = ImageDraw.Draw(img, "RGBA")
    step = 50
    for x in range(0, img.width, step):
        draw.line((x, 0, x, img.height), fill=(0, 0, 0, 18) if x % 100 else (0, 0, 0, 34), width=1)
    for y in range(0, img.height, step):
        draw.line((0, y, img.width, y), fill=(0, 0, 0, 18) if y % 100 else (0, 0, 0, 34), width=1)

    box = cfg["template"]["text_box"]
    draw.rectangle(
        (box["x"], box["y"], box["x"] + box["width"], box["y"] + box["height"]),
        outline=(220, 38, 38, 255),
        width=4,
    )
    author_y = int(cfg["template"]["author"].get("y", 0))
    draw.line((0, author_y, img.width, author_y), fill=(37, 99, 235, 255), width=3)
    wm_y = int(cfg["template"]["watermark"].get("y", 0))
    draw.line((0, wm_y, img.width, wm_y), fill=(16, 185, 129, 255), width=3)

    out = resolve(cfg["storage"]["output_dir"]) / "template_preview.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    print(f"模板尺寸:{img.width} x {img.height}")
    print(f"畫布設定:template.canvas = {{width: {img.width}, height: {img.height}}}")
    print(f"文字框: red 框;作者行: blue 線;浮水印: green 線")
    print(f"已輸出:{out}")
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    """用內建的示範 CSV 走一遍流程,不需要 Google 表單也能先看效果。"""
    cfg = load_config(args.config)
    cfg["source"]["csv_url"] = str(ROOT / "demo" / "demo_responses.csv")
    cfg["source"]["skip_existing"] = False
    if args.reset:
        db = resolve(cfg["storage"]["database"])
        if db.exists():
            db.unlink()
    store = _store(cfg)
    store.set_meta("initialized", "1")
    results = Pipeline(cfg, store).poll_once()
    added = sum(1 for r in results if r["added"])
    print(f"\n已匯入 {added} 筆示範投稿,接著執行:")
    print("  python -m app review --open")
    print("即可在瀏覽器看到審核畫面(發文需要先設定 IG 憑證)。")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="auto_post", description="IG 投稿自動化工作流")
    parser.add_argument("--config", default=None, help="設定檔路徑(預設 config.json)")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="建立設定檔與資料夾")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("poll", help="手動抓取一次新投稿")
    p.set_defaults(func=cmd_poll)

    p = sub.add_parser("render", help="測試排版,輸出圖片與文案")
    p.add_argument("--text", default="")
    p.add_argument("--author", default="")
    p.add_argument("--out", default="")
    p.set_defaults(func=cmd_render)

    p = sub.add_parser("review", help="開啟本機審核網站")
    p.add_argument("--open", action="store_true", help="自動開啟瀏覽器")
    _bind_args(p)
    p.set_defaults(func=cmd_review)

    p = sub.add_parser("run", help="啟動完整流程(監控 + 審核網站)")
    p.add_argument("--no-open", action="store_true", help="不要自動開啟瀏覽器")
    _bind_args(p)
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("publish", help="發布所有已核准的貼文")
    p.set_defaults(func=cmd_publish)

    p = sub.add_parser("status", help="查看佇列狀態")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("check", help="檢查設定與憑證")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("demo", help="用示範資料跑一遍流程")
    p.add_argument("--reset", action="store_true", help="先清空資料庫再匯入")
    p.set_defaults(func=cmd_demo)

    p = sub.add_parser("template", help="輸出模板對位圖(畫出文字框與格線)")
    p.set_defaults(func=cmd_template)
    return parser


def main(argv: list[str] | None = None) -> int:
    setup_stdio()
    _utf8_console()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        print("\n已中止")
        return 130
    except Exception as exc:  # noqa: BLE001
        print(f"錯誤:{exc}")
        if os.environ.get("AUTO_POST_DEBUG"):
            raise
        return 1
