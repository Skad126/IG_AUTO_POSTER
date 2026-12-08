from __future__ import annotations

import json
import sys
import io
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.ai import AIError, DeepSeekJudge, parse_content, parse_response  # noqa: E402
from app.caption import build_caption  # noqa: E402
from app.config import DEFAULTS, load_config  # noqa: E402
from app.pipeline import evaluate, moderate, normalize  # noqa: E402
from app.publish import imagehost  # noqa: E402
from app.publish.imagehost import ImageHostError, upload_image  # noqa: E402
from unittest import mock  # noqa: E402
from pathlib import Path  # noqa: E402
from app.linebreak import ai_units, validate  # noqa: E402
from app.render import compose, fit_text, load_font, wrap_text  # noqa: E402
from app.render.draw import glue_units, pack_units  # noqa: E402
from app.render.draw import with_layout  # noqa: E402
from app.render.draw import (  # noqa: E402
    _tokenize,
    load_emoji_font,
    measure_text,
    split_runs,
)
from app.sources.google_sheet import parse_rows, parse_submitted_at, pick_column  # noqa: E402
from app.state import Store  # noqa: E402


def test_config() -> dict:
    cfg = load_config(ROOT / "config.example.json")
    # 測試不讀 secrets.json 的真實金鑰,避免真的打到 DeepSeek
    cfg["ai"].update({"enabled": False, "api_key": ""})
    return cfg


class WrapTests(unittest.TestCase):
    def setUp(self) -> None:
        self.font = load_font("C:/Windows/Fonts/msjhbd.ttc", 40)

    def test_wrap_respects_width(self) -> None:
        text = "這是一段很長的中文文字,用來測試自動斷行是否會超過設定的寬度限制。"
        lines = wrap_text(text, self.font, 400)
        self.assertGreater(len(lines), 1)
        for line in lines:
            self.assertLessEqual(self.font.getlength(line), 420)

    def test_no_punctuation_at_line_start(self) -> None:
        text = "他說「我們分手吧」然後就走了,我站在原地很久很久一句話也說不出來"
        for width in (300, 360, 420, 500):
            lines = wrap_text(text, self.font, width)
            for line in lines[1:]:
                self.assertNotIn(line[0], "。,、;:?!」』)")

    def test_preserves_paragraphs(self) -> None:
        lines = wrap_text("第一段\n\n第二段", self.font, 1000)
        self.assertEqual(lines.count(""), 1)

    def test_empty_text(self) -> None:
        self.assertEqual(wrap_text("", self.font, 400), [])


class FitTests(unittest.TestCase):
    def test_long_text_gets_smaller_font(self) -> None:
        short, _, _ = fit_text("短句", "C:/Windows/Fonts/msjhbd.ttc", 800, 500, 30, 90, 1.4)
        long, _, _ = fit_text("長" * 200, "C:/Windows/Fonts/msjhbd.ttc", 800, 500, 30, 90, 1.4)
        self.assertGreater(short.size, long.size)

    def test_never_below_minimum(self) -> None:
        font, _, _ = fit_text("字" * 2000, "C:/Windows/Fonts/msjhbd.ttc", 400, 200, 24, 90, 1.4)
        self.assertGreaterEqual(font.size, 24)


class LayoutOverrideTests(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = test_config()

    def test_no_layout_returns_same_config(self) -> None:
        self.assertIs(with_layout(self.cfg, None), self.cfg)

    def test_layout_overrides_box_and_font(self) -> None:
        new = with_layout(self.cfg, {"x": 100, "y": 200, "width": 500, "height": 300, "font_max": 60})
        box = new["template"]["text_box"]
        self.assertEqual((box["x"], box["y"], box["width"], box["height"]), (100, 200, 500, 300))
        self.assertEqual(new["template"]["font_size"]["max"], 60)
        # 原設定不能被改到
        self.assertNotEqual(self.cfg["template"]["text_box"]["x"], 100)

    def test_layout_ignores_bad_values(self) -> None:
        new = with_layout(self.cfg, {"x": "abc", "font_max": None})
        self.assertEqual(new["template"]["text_box"]["x"], self.cfg["template"]["text_box"]["x"])


class EmojiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.font = load_font("C:/Windows/Fonts/msjhbd.ttc", 40)

    def test_split_runs_separates_emoji(self) -> None:
        runs = split_runs("好🫣笑")
        self.assertEqual(runs, [("好", False), ("🫣", True), ("笑", False)])

    def test_emoji_cluster_is_one_token(self) -> None:
        self.assertEqual(_tokenize("飲🫣🫣🫣"), ["飲", "🫣🫣🫣"])

    def test_emoji_not_split_across_lines(self) -> None:
        text = "好似有人喺陸運會嗰一日去大快活食嘢打瀉咗杯嘢飲🫣🫣🫣"
        lines = wrap_text(text, self.font, 480, load_emoji_font(40))
        joined = "".join(lines)
        self.assertEqual(joined.count("🫣"), 3)
        self.assertTrue(any("🫣" in line for line in lines))

    def test_measure_counts_emoji_width(self) -> None:
        width = measure_text("🫣", self.font, load_emoji_font(40))
        self.assertGreater(width, 0)


class ImageHostTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.path = Path(self.tmp.name) / "a.jpg"
        im = Image.new("RGB", (40, 40), (10, 10, 10))
        im.save(self.path)
        im.close()
        self.cfg = {"publish": {"image_host": {"provider": "auto"}}}

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_auto_falls_through_to_next_provider(self) -> None:
        calls = []

        def boom(path, cfg):
            calls.append("catbox")
            raise ImageHostError("被擋")

        def ok(path, cfg):
            calls.append("pomf")
            return "https://example.com/a.jpg"

        with mock.patch.dict(imagehost.PROVIDERS, {"catbox": boom, "pomf": ok}):
            url = upload_image(self.path, self.cfg)
        self.assertEqual(url, "https://example.com/a.jpg")
        self.assertEqual(calls, ["catbox", "pomf"])

    def test_auto_reports_all_failures(self) -> None:
        def boom(path, cfg):
            raise ImageHostError("失敗")

        patched = {name: boom for name in imagehost.AUTO_CHAIN}
        with mock.patch.dict(imagehost.PROVIDERS, patched):
            with self.assertRaises(ImageHostError) as ctx:
                upload_image(self.path, self.cfg)
        self.assertIn("所有圖床都失敗", str(ctx.exception))


class ConsoleTests(unittest.TestCase):
    def test_log_survives_unencodable_stdout(self) -> None:
        """CI 的 Windows runner 用 cp1252,印中文會丟 UnicodeEncodeError(曾讓流程整個掛掉)。"""
        from app.console import log

        raw = io.BytesIO()
        stream = io.TextIOWrapper(raw, encoding="cp1252")
        original = sys.stdout
        sys.stdout = stream
        try:
            log("[ai] 無法判定,改由人工審核")  # 不該拋例外
        finally:
            sys.stdout = original
        stream.flush()
        self.assertTrue(raw.getvalue())

    def test_setup_stdio_is_idempotent(self) -> None:
        from app.console import setup_stdio

        setup_stdio()
        setup_stdio()  # 第二次呼叫不該出錯


class LinebreakTests(unittest.TestCase):
    def test_validate_accepts_exact_units(self) -> None:
        text = "好似有人喺陸運會嗰一日去打瀉咗杯嘢飲"
        units = ["好似有人喺", "陸運會嗰一日", "去打瀉咗", "杯嘢飲"]
        self.assertTrue(validate(text, units, 8))

    def test_validate_rejects_changed_text(self) -> None:
        self.assertFalse(validate("一句話而已", ["一句", "話"], 9))

    def test_validate_rejects_over_long_unit(self) -> None:
        text = "一二三四五六七八九十十一十二"
        self.assertFalse(validate(text, [text], 4))

    def test_ai_units_needs_enabled_ai(self) -> None:
        cfg = {"ai": {"enabled": False, "api_key": "x"}, "template": {"ai_linebreak": True}}
        self.assertIsNone(ai_units("這是一段測試文字", cfg, 8))

    def test_glue_units_keeps_particle(self) -> None:
        self.assertEqual(glue_units(["身邊", "嘅時候"]), ["身邊嘅時候"])
        self.assertEqual(glue_units(["「", "好"]), ["「好"])

    def test_pack_units_never_splits_a_unit(self) -> None:
        font = load_font("C:/Windows/Fonts/msjhbd.ttc", 40)
        units = ["陸運會", "嗰一日", "去打瀉咗"]
        lines = pack_units(units, font, 90)
        joined = "".join(lines)
        self.assertEqual(joined, "".join(units))
        for unit in units:
            self.assertTrue(any(unit in line for line in lines))

class CaptionTests(unittest.TestCase):
    def test_build_caption(self) -> None:
        cfg = test_config()
        cfg["caption"]["hashtags"] = ["#投稿", "#語錄"]
        caption = build_caption("測試內容", "小明", cfg)
        self.assertIn("測試內容", caption)
        self.assertIn("小明", caption)
        self.assertIn("#投稿", caption)

    def test_caption_without_hashtags(self) -> None:
        cfg = test_config()
        cfg["caption"]["hashtags"] = []
        caption = build_caption("測試內容", "小明", cfg)
        self.assertNotIn("#", caption)
        self.assertIn("投稿者:小明", caption)

    def test_caption_truncates(self) -> None:
        cfg = test_config()
        cfg["caption"]["max_length"] = 50
        caption = build_caption("字" * 300, "小明", cfg)
        self.assertLessEqual(len(caption), 50)

    def test_no_author_line_when_anonymous(self) -> None:
        cfg = test_config()
        caption = build_caption("內容", "", cfg)
        self.assertNotIn("投稿者:", caption)


class ModerationTests(unittest.TestCase):
    def test_too_short(self) -> None:
        cfg = test_config()
        ok, _ = moderate("短", cfg)
        self.assertFalse(ok)

    def test_blocked_word(self) -> None:
        cfg = test_config()
        cfg["moderation"]["blocked_words"] = ["廣告"]
        ok, reason = moderate("這裡有廣告內容請點擊", cfg)
        self.assertFalse(ok)
        self.assertIn("廣告", reason)

    def test_pass(self) -> None:
        cfg = test_config()
        ok, _ = moderate("這是一段正常的投稿內容,長度足夠。", cfg)
        self.assertTrue(ok)

    def test_normalize(self) -> None:
        self.assertEqual(normalize("  a\r\n\r\n\r\n\r\nb  "), "a\n\nb")


class SourceTests(unittest.TestCase):
    def test_pick_column(self) -> None:
        headers = ["Timestamp", "投稿者暱稱", "投稿內容", "圖片"]
        self.assertEqual(pick_column(headers, ["投稿內容"]), "投稿內容")
        self.assertEqual(pick_column(headers, ["暱稱"]), "投稿者暱稱")
        self.assertIsNone(pick_column(headers, ["不存在"]))

    def test_parse_rows_with_quoted_newlines(self) -> None:
        csv_text = (
            "Timestamp,暱稱,投稿內容\n"
            '2026-01-01 10:00:00,小美,"第一行\n\n第二行,有逗號"\n'
        )
        subs = parse_rows(csv_text)
        self.assertEqual(len(subs), 1)
        self.assertIn("第二行,有逗號", subs[0].text)
        self.assertEqual(subs[0].author, "小美")

    def test_detect_image_link(self) -> None:
        csv_text = (
            "Timestamp,暱稱,投稿內容,圖片\n"
            '2026-01-01 10:00:00,小美,"有圖的投稿",https://example.com/a.jpg\n'
        )
        subs = parse_rows(csv_text)
        self.assertEqual(subs[0].image_url, "https://example.com/a.jpg")


class StoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.store = Store(Path(self.tmp.name) / "t.db")

    def tearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    def test_dedupe(self) -> None:
        first = self.store.add_submission("abc", "a", "text")
        second = self.store.add_submission("abc", "a", "text")
        self.assertIsNotNone(first)
        self.assertIsNone(second)

    def test_status_flow(self) -> None:
        pid = self.store.add_submission("x", "a", "text")
        self.store.set_status(pid, "approved")
        self.assertEqual(self.store.counts()["approved"], 1)
        self.store.set_status(pid, "posted", posted_at="2026-01-01T10:00:00+08:00")
        self.assertEqual(self.store.counts()["posted"], 1)
        self.assertIsNotNone(self.store.last_posted_at())


class RenderTests(unittest.TestCase):
    def test_compose_output_size(self) -> None:
        cfg = test_config()
        image = compose("今天天氣很好,適合想念一個人。", "小明", cfg)
        self.assertEqual(image.size, (1080, 1350))

    def test_custom_template_size_mismatch(self) -> None:
        cfg = test_config()
        cfg["template"]["canvas"] = {"width": 1080, "height": 1350}
        image = compose("測試", "", cfg)
        self.assertEqual(image.size, (1080, 1350))


class SubmittedAtTests(unittest.TestCase):
    def test_zh_tw_format(self) -> None:
        stamp = parse_submitted_at("2026-12-04 下午09:48:16")
        self.assertEqual((stamp.hour, stamp.minute), (21, 48))

    def test_morning_twelve(self) -> None:
        stamp = parse_submitted_at("2026-9-19 上午12:05:00")
        self.assertEqual(stamp.hour, 0)

    def test_afternoon(self) -> None:
        stamp = parse_submitted_at("2026/12/4 下午 5:22:57")
        self.assertEqual((stamp.month, stamp.day, stamp.hour), (12, 4, 17))

    def test_iso_and_us(self) -> None:
        self.assertEqual(parse_submitted_at("2026-12-04T21:48:16").hour, 21)
        self.assertEqual(parse_submitted_at("12/4/2026 21:48:16").year, 2026)

    def test_garbage(self) -> None:
        self.assertIsNone(parse_submitted_at("昨天晚上"))


class EvaluateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = test_config()
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.store = Store(Path(self.tmp.name) / "s.sqlite3")

    def tearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    def test_min_and_max_chars(self) -> None:
        ok, reason = evaluate("短", self.cfg, store=self.store)
        self.assertFalse(ok)
        self.assertIn("太短", reason)

        cfg = test_config()
        cfg["moderation"]["max_chars"] = 10
        ok, reason = evaluate("這" * 20, cfg, store=self.store)
        self.assertFalse(ok)
        self.assertIn("太長", reason)

    def test_blocked_author(self) -> None:
        self.cfg["moderation"]["blocked_authors"] = ["Spammer"]
        ok, reason = evaluate("這是正常的投稿內容", self.cfg, author="spammer", store=self.store)
        self.assertFalse(ok)
        self.assertIn("封鎖名單", reason)

    def test_skip_links(self) -> None:
        text = "來看看我的網站 https://example.com 吧"
        ok, _ = evaluate(text, self.cfg, store=self.store)
        self.assertTrue(ok)
        self.cfg["moderation"]["skip_links"] = True
        ok, reason = evaluate(text, self.cfg, store=self.store)
        self.assertFalse(ok)
        self.assertIn("連結", reason)

    def test_require_keywords(self) -> None:
        self.cfg["moderation"]["require_keywords"] = ["投稿"]
        ok, reason = evaluate("我今天很開心,想說一個故事", self.cfg, store=self.store)
        self.assertFalse(ok)
        self.assertIn("缺少必要關鍵字", reason)
        ok, _ = evaluate("我要投稿一則故事", self.cfg, store=self.store)
        self.assertTrue(ok)

    def test_skip_if_too_old(self) -> None:
        from datetime import datetime, timedelta

        self.cfg["moderation"]["skip_if_older_than_hours"] = 24
        old = datetime.now() - timedelta(hours=48)
        ok, reason = evaluate("這是兩天前的投稿內容", self.cfg, submitted_at=old, store=self.store)
        self.assertFalse(ok)
        self.assertIn("超過 24 小時", reason)

        fresh = datetime.now() - timedelta(hours=1)
        ok, _ = evaluate("這是剛剛的投稿內容", self.cfg, submitted_at=fresh, store=self.store)
        self.assertTrue(ok)

    def test_skip_duplicates(self) -> None:
        text = "同一句話一直重複投稿"
        post_id = self.store.add_submission("ext-1", "", text)
        self.assertIsNotNone(post_id)
        ok, reason = evaluate(text, self.cfg, store=self.store)
        self.assertFalse(ok)
        self.assertIn("重複投稿", reason)

        self.cfg["moderation"]["skip_duplicates"] = False
        ok, _ = evaluate(text, self.cfg, store=self.store)
        self.assertTrue(ok)


class RateLimitTests(unittest.TestCase):
    def test_classifies_too_many_actions(self) -> None:
        from app.publish.instagram_graph import _is_rate_limit

        self.assertTrue(_is_rate_limit({"code": 9, "error_subcode": 2207042,
                                        "message": "User is performing too many actions"}))
        self.assertTrue(_is_rate_limit({"message": "你发布的帖子数量超过内容发布 API 所允许的上限。"}))
        self.assertFalse(_is_rate_limit({"code": 190, "message": "Invalid OAuth access token"}))

    def test_rate_limit_is_subclass_of_publish_error(self) -> None:
        from app.publish.instagram_graph import PublishError, RateLimitError

        self.assertTrue(issubclass(RateLimitError, PublishError))

    def test_limits_stop_when_quota_full(self) -> None:
        from unittest import mock

        from app.publish import _limits

        store = mock.MagicMock()
        store.posted_since.return_value = 0
        store.last_posted_at.return_value = None
        store.get_meta.side_effect = lambda key: {"quota_checked_at": "", "quota_usage": ""}.get(key)
        cfg = {"publish": {"max_per_day": 100, "min_interval_minutes": 0}}
        with mock.patch("app.publish.quota_status", return_value={"usage": 101, "total": 100}):
            allowed, reason = _limits(cfg, store)
        self.assertFalse(allowed)
        self.assertIn("配額已滿", reason)


class NotifyTests(unittest.TestCase):
    def test_no_topic_is_noop(self) -> None:
        from app import notify

        self.assertFalse(notify.push_new_submission({"id": 1, "text": "x"}, {}))
        self.assertFalse(notify.push_new_submission({"id": 1}, {"notify": {"ntfy_topic": "  "}}))

    def test_posts_to_ntfy(self) -> None:
        from unittest import mock

        from app import notify

        cfg = {"notify": {"ntfy_topic": "my-topic", "ntfy_server": "https://ntfy.example"}}
        post = {"id": 7, "author": "阿晴", "text": "今天好累", "status": "pending"}
        with mock.patch("app.notify.urllib.request.urlopen") as opened:
            opened.return_value.__enter__.return_value.status = 200
            self.assertTrue(notify.push_new_submission(post, cfg))
        request = opened.call_args[0][0]
        self.assertEqual(request.full_url, "https://ntfy.example/my-topic")
        self.assertEqual(request.get_method(), "POST")
        self.assertIn("#7".encode(), request.data)
        self.assertIn("阿晴".encode(), request.data)

    def test_describe(self) -> None:
        from app import notify

        self.assertIn("未設定", notify.describe({}))
        self.assertIn("ntfy.sh/topic1", notify.describe({"notify": {"ntfy_topic": "topic1"}}))


class PageScriptTests(unittest.TestCase):
    def test_no_unbalanced_quotes_in_script(self) -> None:
        # 之前把 \n 寫進 JS 字串,整段 script 語法錯誤,所有按鈕都失效
        from app.review.server import SCRIPT

        bad = []
        for no, line in enumerate(SCRIPT.splitlines(), 1):
            quotes = line.count("'") - line.count("\\'")
            if quotes % 2:
                bad.append((no, line.strip()[:40]))
        self.assertEqual(bad, [])

    def test_confirm_text_keeps_escaped_newline(self) -> None:
        from app.review.server import SCRIPT

        self.assertIn("。\\n(「已封存」", SCRIPT)
        self.assertNotIn("。\n(「已封存」", SCRIPT)


class DeleteRecordsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.store = Store(Path(self.tmp.name) / "state.db")

    def tearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    def _add(self, text: str = "測試投稿內容") -> int:
        return self.store.add_submission(f"ext-{text}", "匿名", text, "", {})

    def test_delete_post_returns_row(self) -> None:
        pid = self._add()
        row = self.store.delete_post(pid)
        self.assertEqual(row["id"], pid)
        self.assertIsNone(self.store.get(pid))
        self.assertIsNone(self.store.delete_post(pid))

    def test_delete_posts_only_given_statuses(self) -> None:
        kept = self._add("留著的")
        gone = self._add("要刪的")
        self.store.set_status(gone, "posted")
        rows = self.store.delete_posts(("posted", "failed", "skipped", "rejected"))
        self.assertEqual([r["id"] for r in rows], [gone])
        self.assertIsNotNone(self.store.get(kept))
        self.assertIsNone(self.store.get(gone))

    def test_delete_posts_rejects_unknown_status(self) -> None:
        self._add()
        self.assertEqual(self.store.delete_posts(("bogus",)), [])
        self.assertEqual(self.store.counts()["pending"], 1)


class SettingsPageTests(unittest.TestCase):
    def test_missing_field_is_not_overwritten(self):
        from app.review.settings_page import parse_form
        changes, errors = parse_form({"template.text_box.x": ["300"]})
        self.assertEqual(errors, [])
        self.assertEqual(changes, {"template.text_box.x": 300})

    def test_full_form_turns_unsent_checkbox_off(self):
        from app.review.settings_page import parse_form
        changes, _ = parse_form({"_full": ["1"], "template.text_box.x": ["300"]})
        self.assertIs(changes["template.author.enabled"], False)
        self.assertIs(changes["moderation.require_review"], False)

    def test_text_keeps_trailing_space(self):
        from app.review.settings_page import parse_form
        changes, _ = parse_form({"template.author.prefix": ["— "]})
        self.assertEqual(changes["template.author.prefix"], "— ")

    def test_validate_rejects_overflowing_box(self):
        from app.review.settings_page import validate
        errors = validate({
            "template.canvas.width": 1220,
            "template.canvas.height": 1220,
            "template.text_box.x": 900,
            "template.text_box.y": 100,
            "template.text_box.width": 600,
            "template.text_box.height": 400,
            "template.font_size.min": 36,
            "template.font_size.max": 84,
            "template.line_spacing": 1.45,
            "moderation.min_chars": 8,
            "moderation.max_chars": 400,
            "publish.max_per_day": 3,
            "publish.min_interval_minutes": 30,
            "source.poll_seconds": 60,
        })
        self.assertTrue(any("超出畫布" in e for e in errors))

    def test_apply_changes_does_not_mutate_base(self):
        from app.review.settings_page import apply_changes
        base = {"template": {"text_box": {"x": 250}}}
        out = apply_changes(base, {"template.text_box.x": 999})
        self.assertEqual(base["template"]["text_box"]["x"], 250)
        self.assertEqual(out["template"]["text_box"]["x"], 999)


class AIParseTests(unittest.TestCase):
    def test_plain_json(self) -> None:
        result = parse_content('{"decision":"approve","reason":"一般抒發","risk":5}')
        self.assertEqual(result["decision"], "approve")
        self.assertEqual(result["risk"], 5)

    def test_fenced_json_with_noise(self) -> None:
        raw = '好的,以下是判斷:\n```json\n{"decision":"reject","reason":"含電話號碼"}\n```'
        result = parse_content(raw)
        self.assertEqual(result["decision"], "reject")
        self.assertEqual(result["reason"], "含電話號碼")

    def test_synonyms_and_risk_clamp(self) -> None:
        self.assertEqual(parse_content('{"decision":"PASS","risk":999}')["risk"], 100)
        self.assertEqual(parse_content('{"decision":"退回"}')["decision"], "reject")

    def test_bad_content_raises(self) -> None:
        with self.assertRaises(AIError):
            parse_content("我覺得可以")
        with self.assertRaises(AIError):
            parse_content('{"decision":"maybe"}')
        with self.assertRaises(AIError):
            parse_response({"choices": []})


class _StubDeepSeek(BaseHTTPRequestHandler):
    reply = {"decision": "approve", "reason": "生活感想", "risk": 3}

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")
        _StubDeepSeek.last_body = body
        payload = {
            "model": body.get("model", "deepseek-chat"),
            "choices": [{"message": {"content": json.dumps(_StubDeepSeek.reply, ensure_ascii=False)}}],
        }
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args) -> None:  # noqa: D401
        return


class AIJudgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _StubDeepSeek)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def _cfg(self, **ai) -> dict:
        cfg = test_config()
        cfg["ai"].update({
            "enabled": True,
            "api_key": "test-key",
            "base_url": f"http://127.0.0.1:{self.port}",
            "model": "deepseek-chat",
        })
        cfg["ai"].update(ai)
        return cfg

    def test_enabled_requires_key(self) -> None:
        cfg = test_config()
        cfg["ai"]["enabled"] = True
        self.assertFalse(DeepSeekJudge(cfg).enabled)
        cfg["ai"]["api_key"] = "k"
        self.assertTrue(DeepSeekJudge(cfg).enabled)

    def test_judge_roundtrip_sends_policy(self) -> None:
        _StubDeepSeek.reply = {"decision": "reject", "reason": "含廣告連結", "risk": 80}
        judge = DeepSeekJudge(self._cfg(policy="不收投資相關"))
        result = judge.judge("點我連結領取優惠", "小明")
        self.assertEqual(result["decision"], "reject")
        self.assertEqual(result["reason"], "含廣告連結")
        body = _StubDeepSeek.last_body
        self.assertEqual(body["response_format"], {"type": "json_object"})
        self.assertIn("不收投資相關", body["messages"][0]["content"])
        self.assertIn("點我連結領取優惠", body["messages"][1]["content"])

    def test_unreachable_api_raises(self) -> None:
        judge = DeepSeekJudge(self._cfg(base_url="http://127.0.0.1:1", timeout=2))
        with self.assertRaises(AIError):
            judge.judge("測試")


class AIPipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _StubDeepSeek)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def _pipeline(self, tmp: Path, reply: dict, **ai):
        from app.pipeline import Pipeline

        _StubDeepSeek.reply = reply
        cfg = test_config()
        cfg["ai"].update({"enabled": True, "api_key": "k", "base_url": f"http://127.0.0.1:{self.port}"})
        cfg["ai"].update(ai)
        cfg["storage"]["database"] = str(tmp / "ai.db")
        cfg["storage"]["output_dir"] = str(tmp / "out")
        store = Store(tmp / "ai.db")
        self.addCleanup(store.close)  # 就算斷言失敗也要把 sqlite 關掉(Windows 才刪得掉檔案)
        return Pipeline(cfg, store), store

    def test_reject_skips_post(self) -> None:
        from app.sources import Submission

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            pipeline, store = self._pipeline(Path(td), {"decision": "reject", "reason": "指名公審", "risk": 90})
            result = pipeline.process_submission(
                Submission("ai-1", "小美", "我想公開罵某個同學,她真的很噁心。", 0)
            )
            post = dict(store.by_external_id("ai-1"))
            self.assertEqual(post["status"], "skipped")
            self.assertEqual(post["ai_decision"], "reject")
            self.assertIn("AI 退回", result["reason"])
            self.assertIn("指名公審", post["error"])
            store.close()

    def test_approve_keeps_pending_until_human(self) -> None:
        from app.sources import Submission

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            pipeline, store = self._pipeline(Path(td), {"decision": "approve", "reason": "情感抒發", "risk": 2})
            result = pipeline.process_submission(
                Submission("ai-2", "阿明", "有些話憋了很久,今天終於說出口了。", 0)
            )
            post = dict(store.by_external_id("ai-2"))
            self.assertEqual(post["status"], "pending")
            self.assertEqual(post["ai_decision"], "approve")
            self.assertIn("AI 建議可發", result["reason"])
            store.close()

    def test_approve_auto_publishes_when_review_off(self) -> None:
        from app.sources import Submission

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            pipeline, store = self._pipeline(
                Path(td), {"decision": "approve", "reason": "情感抒發", "risk": 2}, auto_approve=True
            )
            pipeline.cfg["moderation"]["require_review"] = False
            pipeline.process_submission(Submission("ai-3", "阿明", "深夜的海邊,風很大,但心裡很安靜。", 0))
            self.assertEqual(dict(store.by_external_id("ai-3"))["status"], "approved")
            store.close()

    def test_api_error_falls_back_to_human(self) -> None:
        from app.sources import Submission

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            pipeline, store = self._pipeline(Path(td), {"decision": "approve"}, base_url="http://127.0.0.1:1", timeout=2)
            pipeline.process_submission(Submission("ai-4", "阿明", "今天在便利商店遇到好久不見的同學。", 0))
            post = dict(store.by_external_id("ai-4"))
            self.assertEqual(post["status"], "pending")
            self.assertEqual(post["ai_decision"], "error")
            store.close()

class ContentIdTests(unittest.TestCase):
    HEADER = "時間戳記,投稿內容\n"

    def test_id_ignores_row_index(self) -> None:
        base = "2026-01-01 10:00:00,第一則\n2026-01-02 10:00:00,第二則\n"
        shifted = "2026-01-01 09:00:00,插隊\n" + base
        first = {s.text: s.external_id for s in parse_rows(self.HEADER + base)}
        second = {s.text: s.external_id for s in parse_rows(self.HEADER + shifted)}
        for text, ident in first.items():
            self.assertEqual(ident, second[text], f"{text} 的識別碼不該因為列號位移而改變")

    def test_same_content_gives_same_id(self) -> None:
        row = "2026-01-01 10:00:00,同樣的內容\n"
        a = parse_rows(self.HEADER + row)[0]
        b = parse_rows(self.HEADER + row)[0]
        self.assertEqual(a.external_id, b.external_id)
        self.assertEqual(a.stamp, "2026-01-01T10:00:00")


class TombstoneTests(unittest.TestCase):
    def _store(self):
        td = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(td.cleanup)
        store = Store(Path(td.name) / "t.db")
        self.addCleanup(store.close)
        return store

    def test_skipped_post_is_tombstoned(self) -> None:
        store = self._store()
        pid = store.add_submission("ext-1", "a", "內容", "", {}, submitted_at="2026-01-01T10:00:00")
        store.set_status(pid, "skipped", error="略過")
        self.assertTrue(store.is_tombstoned("ext-1"))
        self.assertEqual(store.tombstone_count(), 1)

    def test_rejected_post_is_tombstoned(self) -> None:
        store = self._store()
        pid = store.add_submission("ext-r", "a", "內容", "", {}, submitted_at="2026-01-01T10:00:00")
        store.set_status(pid, "rejected", error="")
        self.assertTrue(store.is_tombstoned("ext-r"))
        store.delete_post(pid)
        self.assertTrue(store.is_tombstoned("ext-r"))

    def test_delete_keeps_tombstone(self) -> None:
        store = self._store()
        pid = store.add_submission("ext-2", "a", "內容", "", {}, submitted_at="2026-01-01T10:00:00")
        store.delete_post(pid)
        self.assertIsNone(store.by_external_id("ext-2"))
        self.assertTrue(store.is_tombstoned("ext-2"))

    def test_restore_clears_tombstone(self) -> None:
        store = self._store()
        pid = store.add_submission("ext-3", "a", "內容", "", {}, submitted_at="2026-01-01T10:00:00")
        store.set_status(pid, "skipped", error="略過")
        store.set_status(pid, "pending", error="")
        self.assertFalse(store.is_tombstoned("ext-3"))

    def test_clear_all_drops_tombstones(self) -> None:
        store = self._store()
        pid = store.add_submission("ext-4", "a", "內容", "", {}, submitted_at="2026-01-01T10:00:00")
        store.set_status(pid, "skipped", error="略過")
        store.clear_tombstones()
        self.assertEqual(store.tombstone_count(), 0)


class PollTombstoneTests(unittest.TestCase):
    def test_poll_skips_tombstoned_submission(self) -> None:
        from app import pipeline as pipeline_module
        from app.pipeline import Pipeline
        from app.sources import Submission

        td = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(td.cleanup)
        db = Path(td.name) / "p.db"
        cfg = test_config()
        cfg["storage"]["database"] = str(db)
        cfg["storage"]["output_dir"] = str(Path(td.name) / "out")
        cfg["ai"]["enabled"] = False
        store = Store(db)
        self.addCleanup(store.close)
        store.set_meta("initialized", "1")
        store.tombstone("keep-out")

        sub = Submission(external_id="keep-out", author="匿名", text="這筆已經封存")
        original = pipeline_module.fetch_submissions
        pipeline_module.fetch_submissions = lambda cfg: [sub]
        try:
            results = Pipeline(cfg, store).poll_once(verbose=False)
        finally:
            pipeline_module.fetch_submissions = original
        self.assertEqual(results, [])
        self.assertIsNone(store.by_external_id("keep-out"))

if __name__ == "__main__":
    unittest.main(verbosity=2)
