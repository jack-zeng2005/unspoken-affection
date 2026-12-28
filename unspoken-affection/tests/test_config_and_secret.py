import json
import os
import unittest
import uuid
from unittest import mock
from pathlib import Path

from wuyan_desktop.config import load_config, save_config, config_path
from wuyan_desktop import secret_store

ROOT = Path(__file__).resolve().parent.parent
SCRATCH = ROOT / "tests" / "_scratch"


def scratch_dir() -> str:
    SCRATCH.mkdir(parents=True, exist_ok=True)
    directory = SCRATCH / ("config-" + uuid.uuid4().hex[:10])
    directory.mkdir()
    return str(directory)


class ConfigTests(unittest.TestCase):
    def test_roundtrip_with_override_home(self):
        directory = scratch_dir()
        with mock.patch.dict(os.environ, {"WUYAN_HOME": directory}):
            loaded = load_config()
            loaded["model"] = "abc"
            loaded["limit"] = 50
            save_config(loaded)
            from pathlib import Path as P; self.assertEqual(config_path().parent, P(directory))
            again = load_config()
            self.assertEqual(again["model"], "abc")
            self.assertEqual(again["limit"], 50)
            data = json.loads(config_path().read_text(encoding="utf-8"))
            self.assertEqual(data["model"], "abc")

    def test_out_of_range_limit_is_clamped(self):
        directory = scratch_dir()
        with mock.patch.dict(os.environ, {"WUYAN_HOME": directory}):
            config_path().parent.mkdir(parents=True, exist_ok=True)
            config_path().write_text(json.dumps({"limit": 999}), encoding="utf-8")
            self.assertEqual(load_config()["limit"], 100)

    def test_auto_mode_choices_persist(self):
        directory = scratch_dir()
        with mock.patch.dict(os.environ, {"WUYAN_HOME": directory}):
            config = load_config()
            config.update({
                "auto_contact": "小夏",
                "auto_target": "新的聊天对象",
                "auto_rect": [100, 120, 800, 700],
                "auto_my_view": "朋友",
                "auto_their_view": "普通朋友",
                "auto_goal": "正常聊",
                "auto_skip_title": True,
                "auto_contexts": {"小夏": {"my_view_of_them": "朋友",
                                          "their_view_of_me": "普通朋友", "goal": "保持自然"}},
            })
            save_config(config)
            again = load_config()
            self.assertEqual(again["auto_target"], "新的聊天对象")
            self.assertEqual(again["auto_rect"], [100, 120, 800, 700])
            self.assertEqual(again["auto_my_view"], "朋友")
            self.assertEqual(again["auto_their_view"], "普通朋友")
            self.assertEqual(again["auto_goal"], "正常聊")
            self.assertTrue(again["auto_skip_title"])
            self.assertEqual(again["auto_contexts"]["小夏"]["my_view_of_them"], "朋友")

    def test_failed_save_removes_temp_file(self):
        directory = scratch_dir()
        with mock.patch.dict(os.environ, {"WUYAN_HOME": directory}):
            error = PermissionError(13, "Permission denied", "config.json")
            with mock.patch("wuyan_desktop.config.os.replace", side_effect=error):
                with self.assertRaises(PermissionError):
                    save_config(load_config())
            self.assertFalse(config_path().with_suffix(".tmp").exists())


class SecretStoreTests(unittest.TestCase):
    @unittest.skipUnless(secret_store.available(), "Windows DPAPI only")
    def test_dpapi_roundtrip(self):
        token = secret_store.protect("sk-test-not-a-real-key-123")
        self.assertIsNotNone(token)
        self.assertNotIn("sk-test", token)
        self.assertTrue(token.startswith("dpapi:"))
        self.assertEqual(secret_store.unprotect(token), "sk-test-not-a-real-key-123")

    def test_bad_token_returns_none(self):
        self.assertIsNone(secret_store.unprotect("not-a-token"))
        self.assertIsNone(secret_store.unprotect(""))


if __name__ == "__main__":
    unittest.main()
