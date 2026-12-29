import os
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

try:
    import tkinter as tk
    from wuyan_desktop.ui import WuyanApp
    from wuyan_desktop.chat_parser import parse_chat_file
except Exception as _import_error:  # tkinter may be missing on stripped Python builds
    tk = None
    _IMPORT_ERROR = _import_error


@unittest.skipUnless(tk is not None, "Tkinter unavailable")
class UiSmokeTests(unittest.TestCase):
    def test_parse_select_and_render(self):
        scratch = ROOT / "tests" / "_scratch"
        scratch.mkdir(parents=True, exist_ok=True)
        home = scratch / ("ui-" + uuid.uuid4().hex[:8])
        old = os.environ.get("WUYAN_HOME")
        os.environ["WUYAN_HOME"] = str(home)
        root = tk.Tk()
        root.withdraw()
        try:
            app = WuyanApp(root)
            root.update()
            self.assertEqual(len(app.messages), 0)
            app._apply_parse(parse_chat_file(ROOT / "samples" / "chat_sample.txt"), "sample", None)
            root.update()
            self.assertEqual(len(app.messages), 6)
            self.assertEqual(app.senders, ["阿杰", "小明"])
            app.me_var.set("小明")
            app._on_me_changed()
            root.update()
            self.assertEqual(app._me_name(), "小明")
            self.assertEqual(app.messages[app.target_index].sender, "阿杰")
            self.assertIn("我 2", app.records_label.cget("text"))
            app._show_reply_results(
                {"reason": "示例理由", "groups": [["第一句"], ["第二句", "补一句"]]},
                1.2, {"total_tokens": 9},
            )
            root.update()
            self.assertGreater(len(app.results.inner.winfo_children()), 0)
            app._show_topic_results(
                [{"title": f"话题{i}", "replies": [f"开场{i}"], "reason": "理由"} for i in range(5)],
                1.0, None,
            )
            root.update()
            self.assertGreater(len(app.results.inner.winfo_children()), 0)
        finally:
            try:
                root.destroy()
            except Exception:
                pass
            if old is None:
                os.environ.pop("WUYAN_HOME", None)
            else:
                os.environ["WUYAN_HOME"] = old


if __name__ == "__main__":
    unittest.main()
