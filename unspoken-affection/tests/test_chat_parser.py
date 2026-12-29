import json
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRATCH = ROOT / "tests" / "_scratch"

from wuyan_desktop.chat_parser import (
    ChatParseError,
    parse_chat_file,
    parse_chat_text,
)


class PlainTextParserTests(unittest.TestCase):
    def test_inline_datetime_and_colon(self):
        result = parse_chat_text(
            "2026-12-23 20:15:03 阿杰：今天加班到九点，累死了\n"
            "2026-12-23 20:16:10 小明: 辛苦了，吃饭了吗"
        )
        self.assertEqual(result.fmt, "text")
        self.assertEqual([m.sender for m in result.messages], ["阿杰", "小明"])
        self.assertEqual(result.messages[0].text, "今天加班到九点，累死了")
        self.assertEqual(result.messages[1].time, "2026-12-23 20:16:10")

    def test_bracket_timestamp(self):
        result = parse_chat_text("[2026-12-23 20:15] 阿杰：周末有空吗\n[20:16:00] 小明：有啊")
        self.assertEqual(len(result.messages), 2)
        self.assertEqual(result.messages[1].time, "20:16:00")
        self.assertEqual(result.messages[1].text, "有啊")

    def test_timestamp_sender_header_with_multiline_body(self):
        result = parse_chat_text(
            "2026-12-23 20:15:03 阿杰\n今天加班到九点，累死了\n明天还要早起\n"
            "2026-12-23 20:16:10 小明\n辛苦了，吃饭了吗"
        )
        self.assertEqual(len(result.messages), 2)
        self.assertEqual(result.messages[0].text, "今天加班到九点，累死了\n明天还要早起")
        self.assertEqual(result.messages[1].sender, "小明")

    def test_name_then_datetime_header(self):
        result = parse_chat_text("阿杰 2026/12/23 20:15:03\n今天好累\n小明 2026/12/23 20:16:00\n早点休息")
        self.assertEqual(len(result.messages), 2)
        self.assertEqual(result.messages[0].sender, "阿杰")
        self.assertEqual(result.messages[0].text, "今天好累")
        self.assertEqual(result.messages[1].text, "早点休息")

    def test_simple_name_colon_and_continuation(self):
        result = parse_chat_text("阿杰：你看看这个\n这个周末的展\n小明：我看看\n好的")
        self.assertEqual(len(result.messages), 2)
        self.assertEqual(result.messages[0].text, "你看看这个\n这个周末的展")
        self.assertEqual(result.messages[1].text, "我看看\n好的")

    def test_chinese_date_and_name_colon_without_body(self):
        result = parse_chat_text("2026年12月23日 20:15 阿杰：\n我想周六去看电影")
        self.assertEqual(len(result.messages), 1)
        self.assertEqual(result.messages[0].sender, "阿杰")
        self.assertEqual(result.messages[0].text, "我想周六去看电影")

    def test_empty_or_unrecognisable_raises(self):
        with self.assertRaises(ChatParseError):
            parse_chat_text("   ")
        self.assertEqual(len(parse_chat_text("完全没有格式的两行\n第二行").messages), 1)

    def test_unknown_sender_is_reported(self):
        result = parse_chat_text("没有冒号的一行\n第二行")
        self.assertEqual(result.messages[0].sender, "未知")
        self.assertEqual(result.messages[0].text, "没有冒号的一行\n第二行")
        self.assertTrue(result.warnings)


class StructuredParserTests(unittest.TestCase):
    def test_json_messages_list(self):
        data = {
            "my_name": "小明",
            "messages": [
                {"time": "2026-12-23 20:15", "sender": "阿杰", "text": "在吗"},
                {"time": "2026-12-23 20:16", "sender": "小明", "content": "在的"},
            ],
        }
        result = parse_chat_text(json.dumps(data, ensure_ascii=False))
        self.assertEqual(result.fmt, "json")
        self.assertEqual(result.suggested_me, "小明")
        self.assertEqual([m.text for m in result.messages], ["在吗", "在的"])

    def test_is_send_shape_becomes_me_and_other(self):
        data = [
            {"isSend": 0, "content": "hi", "createTime": 1766500000},
            {"isSend": 1, "content": "hello", "createTime": 1766500001},
        ]
        result = parse_chat_text(json.dumps(data))
        self.assertEqual([m.sender for m in result.messages], ["对方", "我"])
        self.assertEqual(result.suggested_me, "我")

    def test_csv_with_chinese_headers(self):
        result = parse_chat_text("时间,发送人,内容\n2026-12-23 20:15,阿杰,你好\n2026-12-23 20:16,小明,你好呀\n")
        self.assertEqual(result.fmt, "csv")
        self.assertEqual(result.senders, ["阿杰", "小明"])

    def test_file_utf8_and_gb18030(self):
        text = "2026-12-23 20:15:03 阿杰：你好"
        SCRATCH.mkdir(parents=True, exist_ok=True)
        suffix = uuid.uuid4().hex[:10]
        utf8_path = SCRATCH / f"chat-{suffix}.txt"
        utf8_path.write_text(text, encoding="utf-8-sig")
        self.assertEqual(parse_chat_file(utf8_path).messages[0].text, "你好")
        gbk_path = SCRATCH / f"chat-gbk-{suffix}.txt"
        gbk_path.write_bytes(text.encode("gb18030"))
        self.assertEqual(parse_chat_file(gbk_path).messages[0].sender, "阿杰")

    def test_jsonl(self):
        result = parse_chat_text(
            '{"sender":"阿杰","text":"hi","time":"20:15"}\n'
            '{"speaker":"小明","content":"hello"}',
            hint="jsonl",
        )
        self.assertEqual(len(result.messages), 2)
        self.assertEqual(result.messages[1].sender, "小明")

    def test_bad_json_hint_reports_error(self):
        with self.assertRaises(ChatParseError):
            parse_chat_text('{"messages": [}', hint="json")


if __name__ == "__main__":
    unittest.main()
