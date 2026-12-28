import json
import os
import unittest
import uuid
from pathlib import Path
from unittest import mock

from wuyan_desktop.dataset import (
    format_conversation_for_learning,
    load_dataset_files,
    parse_dataset_text,
)
from wuyan_desktop.learning import (
    build_learning_payload,
    get_profile,
    parse_learning_response,
    profile_evidence,
    save_profile,
    profiles_path,
    update_relationship_context,
    voice_profile_evidence,
)
from wuyan_desktop.chat_parser import parse_chat_text
from wuyan_desktop.protocols import build_evidence, reply_system_prompt

ROOT = Path(__file__).resolve().parent.parent
SCRATCH = ROOT / "tests" / "_scratch"

MARKED = """聊天记录（与“小夏”）
说明：绿色气泡为“我”，白色气泡为“她”；【表情包：…】为对表情包的描述。

——— 2022年8月3日 22:27 ———

我：周末有空吗
我：一起看电影
她：有空呀
她：【表情包：开心地点头】
（系统：“小夏”撤回了一条消息）
我：那就周六

——— 2022年8月4日 10:00 ———

她：好的，到时候见
她：我下午先去买票
"""


class DatasetParserTests(unittest.TestCase):
    def test_marked_format(self):
        convs = parse_dataset_text(MARKED)
        self.assertEqual(len(convs), 1)
        conv = convs[0]
        self.assertEqual(conv.contact_name, "小夏")
        self.assertEqual(conv.messages[0].sender, "我")
        self.assertEqual(conv.messages[0].time, "2022-08-03 22:27")
        self.assertEqual(conv.messages[2].sender, "小夏")
        self.assertEqual(conv.messages[2].text, "有空呀")
        self.assertEqual(conv.messages[-1].time, "2022-08-04 10:00")
        self.assertEqual(conv.stats()["messages"], 7)
        self.assertEqual(conv.stats()["mine"], 3)

    def test_multiple_contacts_in_one_file(self):
        text = MARKED + "\n聊天记录（与小张）\n——— 2022年9月1日 09:01 ———\n她：早安\n我：早\n"
        convs = parse_dataset_text(text)
        self.assertEqual([c.contact_name for c in convs], ["小夏", "小张"])
        self.assertEqual(convs[1].messages[0].time, "2022-09-01 09:01")

    def test_plain_timestamp_format_falls_back(self):
        text = "2026-12-23 20:15:03 阿杰：你好\n2026-12-23 20:16:10 小明：你好呀"
        convs = parse_dataset_text(text, fallback_contact="阿杰")
        self.assertEqual(convs[0].contact_name, "阿杰")
        self.assertEqual(len(convs[0].messages), 2)

    def test_long_dataset_is_truncated_for_learning(self):
        text = "聊天记录（与小夏）\n——— 2022年8月3日 22:27 ———\n"
        text += "\n".join("我：这是一条比较长的测试消息用于触发截断处理" for _ in range(3000))
        conv = parse_dataset_text(text)[0]
        excerpt, truncated = format_conversation_for_learning(conv, max_chars=2000)
        self.assertTrue(truncated)
        self.assertLessEqual(len(excerpt), 2300)
        self.assertIn("中间省略", excerpt)


class LearningResponseTests(unittest.TestCase):
    def setUp(self):
        self.conv = parse_dataset_text(MARKED)[0]

    def test_parse_profile_filters_hallucinated_phrases_and_marks_evidence(self):
        raw = json.dumps({
            "my_style": "句子简短，语气直接。",
            "my_phrases": ["周末有空吗", "完全不存在的口头禅"],
            "my_personality": "主动、爱开玩笑",
            "my_strengths": ["会主动关心对方"],
            "my_growth_areas": ["有时只顾自己说，忽略了对方的情绪"],
            "contact_summary": "小夏是朋友。",
            "contact_facts": [
                {"topic": "周末安排", "text": "周六有空看电影", "evidence": "有空呀", "confidence": "high"},
                {"topic": "爱好", "text": "喜欢旅行", "evidence": "这句话不在记录里", "confidence": "high"},
            ],
            "relationship_summary": "相处轻松。",
            "interaction_tips": ["说话简单直接"],
        }, ensure_ascii=False)
        profile = parse_learning_response(raw, self.conv)
        self.assertEqual(profile["my_style"], "句子简短，语气直接。")
        self.assertEqual(profile["my_phrases"], ["周末有空吗"])
        self.assertEqual(profile["contact_facts"][0]["confidence"], "high")
        self.assertEqual(profile["contact_facts"][1]["confidence"], "low")
        self.assertEqual(profile["contact_name"], "小夏")
        self.assertEqual(profile["my_strengths"], ["会主动关心对方"])
        self.assertEqual(profile["my_growth_areas"], ["有时只顾自己说，忽略了对方的情绪"])

    def test_learning_payload_contains_system_and_dataset(self):
        payload = build_learning_payload(self.conv, model="m")
        self.assertEqual(payload["messages"][0]["role"], "system")
        self.assertIn("小夏", payload["messages"][1]["content"])
        self.assertIn("周末有空吗", payload["messages"][1]["content"])
        self.assertFalse(payload["stream"])
        self.assertIn("my_growth_areas", payload["messages"][0]["content"])
        self.assertIn("不是逐字模仿", payload["messages"][0]["content"])

    def test_missing_json_raises(self):
        with self.assertRaises(Exception):
            parse_learning_response("没有 JSON", self.conv)

    def test_profile_store_and_context(self):
        directory = SCRATCH / ("learn-" + uuid.uuid4().hex[:10])
        directory.mkdir(parents=True, exist_ok=True)
        with mock.patch.dict(os.environ, {"WUYAN_HOME": str(directory)}):
            profile = {
                "contact_name": "小夏",
                "my_style": "直接",
                "contact_facts": [],
            }
            save_profile(profile)
            self.assertEqual(get_profile("小夏")["my_style"], "直接")
            update_relationship_context("小夏", "好朋友", "普通朋友", "保持自然")
            stored = get_profile("小夏")
            self.assertEqual(stored["relationship_context"]["my_view_of_them"], "好朋友")
            self.assertEqual(stored["relationship_context"]["their_view_of_me"], "普通朋友")
            self.assertEqual(stored["relationship_context"]["goal"], "保持自然")
            self.assertTrue(profiles_path().is_file())

    def test_profile_evidence_is_bounded(self):
        profile = {"my_style": "短", "my_phrases": [str(i) for i in range(30)],
                   "contact_facts": [{"topic": str(i), "text": "t"} for i in range(40)]}
        evidence = profile_evidence(profile)
        self.assertEqual(len(evidence["my_phrases"]), 12)
        self.assertEqual(len(evidence["contact_facts"]), 24)

    def test_voice_profile_evidence_does_not_leak_source_contact(self):
        source = {
            "contact_name": "小夏", "my_style": "短句", "my_phrases": ["嗯", "行"],
            "my_personality": "直接", "contact_summary": "样本来源对象的信息",
            "contact_facts": [{"topic": "生日", "text": "样本来源对象的生日"}],
            "interaction_tips": ["样本来源对象的相处提醒"],
        }
        voice = voice_profile_evidence(source)
        self.assertEqual(set(voice), {"my_style", "my_phrases", "my_personality",
                                      "my_strengths", "my_growth_areas"})
        self.assertNotIn("样本来源对象", json.dumps(voice, ensure_ascii=False))


class EvidenceNewFieldsTests(unittest.TestCase):
    def test_relationship_context_and_learned_profile_are_in_evidence(self):
        messages = parse_dataset_text(MARKED)[0].messages
        evidence = build_evidence(
            messages, "我", limit=10, target_index=len(messages) - 1,
            relationship_context={"my_view_of_them": "好朋友", "their_view_of_me": "普通朋友",
                                  "goal": "保持自然"},
            learned_profile={"my_style": "短句"},
        )
        self.assertEqual(evidence["relationship_context"]["my_view_of_them"], "好朋友")
        self.assertEqual(evidence["relationship_context"]["their_view_of_me"], "普通朋友")
        self.assertEqual(evidence["learned_profile"]["my_style"], "短句")
        prompt = reply_system_prompt("短句")
        self.assertIn("their_view_of_me", prompt)
        self.assertIn("learned_profile", prompt)
        self.assertIn("情商", prompt)
        self.assertIn("my_growth_areas", prompt)
        self.assertNotIn("严格模仿对话口吻", prompt)
        # Read the other person's tone: jokes/teasing must not get a literal,
        # overly serious response; candidates should include a playful option.
        self.assertIn("玩笑", prompt)
        self.assertIn("不要较真", prompt)
        self.assertIn("接梗", prompt)


if __name__ == "__main__":
    unittest.main()
