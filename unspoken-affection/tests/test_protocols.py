import json
import unittest
from datetime import datetime, timezone, timedelta

from wuyan_desktop.chat_parser import ChatMessage
from wuyan_desktop.protocols import (
    MAX_CHARACTERS,
    ReplyFormatError,
    build_evidence,
    build_reply_payload,
    build_topic_payload,
    parse_reply_content,
    parse_topic_content,
    reply_groups_as_text,
)
from wuyan_desktop import knowledge


MESSAGES = [
    ChatMessage("阿杰", "今天加班到九点，累死了", "2026-12-23 20:15:03"),
    ChatMessage("小明", "辛苦了，吃饭了吗", "2026-12-23 20:16:10"),
    ChatMessage("阿杰", "还没，刚到家", "2026-12-23 20:16:52"),
    ChatMessage("阿杰", "你周末有空吗？", "2026-12-23 20:17:31"),
]


class EvidenceTests(unittest.TestCase):
    def test_context_is_bounded_and_marks_me(self):
        evidence = build_evidence(MESSAGES, "小明", limit=2, target_index=3)
        self.assertEqual(evidence["requested_message_count"], 2)
        self.assertEqual(evidence["actual_message_count"], 2)
        self.assertEqual(evidence["context_trimmed"], True)
        self.assertEqual([m["id"] for m in evidence["messages"]], [3, 4])
        self.assertEqual(evidence["messages"][0]["speaker"], "阿杰")
        self.assertFalse(evidence["messages"][0]["authored_writing"])
        self.assertEqual(evidence["reply_target"]["id"], 4)
        self.assertEqual(evidence["reply_target"]["text"], "你周末有空吗？")
        self.assertEqual(evidence["relationship"]["id"], "unspecified")

    def test_style_examples_and_authored_writing(self):
        evidence = build_evidence(MESSAGES, "小明", limit=100, target_index=3)
        self.assertTrue(evidence["messages"][1]["authored_writing"])
        self.assertFalse(evidence["messages"][0]["authored_writing"])
        self.assertEqual(evidence["style_examples"][0]["my_bubbles"], ["辛苦了，吃饭了吗"])
        self.assertEqual(evidence["style_examples"][0]["incoming"], "今天加班到九点，累死了")

    def test_missing_me_is_rejected(self):
        with self.assertRaises(ValueError):
            build_evidence(MESSAGES, "", limit=10, target_index=3)

    def test_custom_relationship_requires_text(self):
        with self.assertRaises(ValueError):
            build_evidence(MESSAGES, "小明", limit=10, target_index=3, relationship_id="other")
        evidence = build_evidence(MESSAGES, "小明", limit=10, target_index=3,
                                  relationship_id="other", custom_relationship="前同事")
        self.assertEqual(evidence["relationship"]["label"], "前同事")
        self.assertEqual(evidence["relationship"]["id"], "other")

    def test_char_budget_trims_oldest_messages(self):
        long_messages = [
            ChatMessage("阿杰", "旧" * MAX_CHARACTERS, "t1"),
            ChatMessage("小明", "新消息", "t2"),
        ]
        evidence = build_evidence(long_messages, "小明", limit=100, target_index=1)
        self.assertTrue(evidence["context_trimmed"])
        self.assertEqual(evidence["messages"][-1]["text"], "新消息")
        self.assertLessEqual(sum(len(m["text"]) for m in evidence["messages"]), MAX_CHARACTERS)

    def test_topic_evidence_has_calendar_and_avoid(self):
        now = datetime(2026, 12, 23, 20, 15, tzinfo=timezone(timedelta(hours=8)))
        evidence = build_evidence(
            MESSAGES, "小明", limit=100, target_index=3, is_topic=True,
            previous_topics=[{"title": "周末", "replies": ["周末干嘛"]}], now=now,
        )
        self.assertEqual(evidence["task"], "find_topics")
        self.assertEqual(evidence["topic_count"], 5)
        self.assertEqual(evidence["calendar"]["date"], "2026-12-23")
        self.assertEqual(evidence["avoid_topics"][0]["title"], "周末")
        self.assertEqual(evidence["calendar"]["occasions"][0]["name"], "平安夜")

    def test_reply_payload_is_json_and_has_tail_fields(self):
        evidence = build_evidence(MESSAGES, "小明", limit=2, target_index=3,
                                  draft="我周六有事", direction="委婉一点",
                                  personal_style="我说话很短")
        payload = build_reply_payload(evidence, model="test-model", personal_style="我说话很短")
        self.assertEqual(payload["model"], "test-model")
        self.assertEqual(payload["messages"][0]["role"], "system")
        self.assertIn("我说话很短", payload["messages"][0]["content"])
        user = json.loads(payload["messages"][1]["content"])
        self.assertEqual(user["draft"], "我周六有事")
        self.assertEqual(user["direction"], "委婉一点")
        self.assertEqual(user["actual_message_count"], 2)
        self.assertEqual(user["reference_knowledge"], "")
        self.assertIn("ambient", user)

    def test_topic_payload(self):
        evidence = build_evidence(MESSAGES, "小明", limit=2, target_index=3, is_topic=True)
        payload = build_topic_payload(evidence, model="test-model")
        self.assertEqual(payload["max_tokens"], 1400)
        self.assertFalse(payload["stream"])
        self.assertIn("topics", payload["messages"][0]["content"])


class ResponseParsingTests(unittest.TestCase):
    def test_reply_valid_nested_and_string(self):
        text = '{"replies":[["第一句"],["第二句","补一句"]],"reason":"试试"}'
        result = parse_reply_content("```json\n" + text + "\n```")
        self.assertEqual(result["groups"], [["第一句"], ["第二句", "补一句"]])
        self.assertEqual(result["reason"], "试试")

    def test_legacy_single_reply(self):
        result = parse_reply_content('{"reply":"好的"}')
        self.assertEqual(result["groups"], [["好的"]])

    def test_bad_shapes_fail(self):
        for body in [
            "不是 JSON",
            '{"replies": []}',
            '{"replies": [[""]]}',
            '{"replies": [["a"], ["b"], ["c"], ["d"], ["e"], ["f"], ["g"]]}',
            '{"replies": [["a", "b", "c", "d", "e", "f", "g"]]}',
            '{"replies": 3}',
        ]:
            with self.assertRaises(ReplyFormatError):
                parse_reply_content(body)

    def test_topics_valid(self):
        topics = [
            {"title": f"话题{i}", "replies": [f"开场白{i}"], "reason": "理由"}
            for i in range(5)
        ]
        parsed = parse_topic_content(json.dumps({"topics": topics}, ensure_ascii=False))
        self.assertEqual(len(parsed), 5)
        self.assertEqual(parsed[0]["title"], "话题0")

    def test_topics_wrong_count_fails(self):
        topics = [{"title": "话题", "replies": ["一句话"], "reason": ""}] * 4
        with self.assertRaises(ReplyFormatError):
            parse_topic_content(json.dumps({"topics": topics}, ensure_ascii=False))


class KnowledgeTests(unittest.TestCase):
    def test_bundled_assets_exist_and_are_bounded(self):
        full = knowledge.load("friend")
        self.assertGreater(len(full), 1600)
        selected = knowledge.load_for("friend", "我最近工作好累，周末想休息")
        self.assertLessEqual(len(selected), 1600)
        self.assertTrue(selected)

    def test_unknown_relationship_still_loads_common(self):
        self.assertGreater(len(knowledge.load("does-not-exist")), 1600)


if __name__ == "__main__":
    unittest.main()
