"""Capture genuine Wuyan UI screenshots for the promo video.

Everything shown is synthetic demo data created in this script.  The real
dataset.txt is never loaded: auto_ui.load_dataset_files is monkey-patched to
return only our fake conversation, and WUYAN_HOME points to a temporary demo
profile directory.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import threading
import time
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
APP = ROOT
PROMO = ROOT / "docs" / "promo"
OUT = PROMO / "assets" / "screens"
DEMO = PROMO / ".demo_home"
sys.path.insert(0, str(APP))

# Demo-only home; no real key/config/profile is touched.
os.environ["WUYAN_HOME"] = str(DEMO)
if DEMO.exists():
    shutil.rmtree(DEMO)
DEMO.mkdir(parents=True, exist_ok=True)
OUT.mkdir(parents=True, exist_ok=True)

from wuyan_desktop.chat_parser import ChatMessage  # noqa: E402
from wuyan_desktop.dataset import DatasetConversation  # noqa: E402
from wuyan_desktop.learning import save_profile  # noqa: E402

import tkinter as tk  # noqa: E402
from PIL import ImageGrab  # noqa: E402


def demo_conversation() -> DatasetConversation:
    """124 synthetic messages, deliberately unrelated to any real chat."""
    base = datetime(2024, 3, 2, 20, 10)
    mine = [
        "嗯", "今天怎么样", "辛苦了，早点睡", "哈哈哈", "确实", "那挺好的",
        "别熬太晚", "周末有空吗", "我请你喝咖啡", "看到一家新店", "你先忙",
        "行吧", "记得吃饭", "要我去接你吗", "晚安", "笑死",
    ]
    theirs = [
        "刚下班", "还行，有点累", "领导又改需求了", "今天太阳好好", "刚吃完",
        "还没睡", "在加班", "周末看情况", "你也是", "好烦", "嗯嗯", "哈哈",
        "我也想去", "再说吧", "最近一直在赶项目", "先别说了，让我缓缓",
    ]
    messages = []
    for i in range(60):
        stamp = (base + timedelta(days=i, minutes=(i * 7) % 45)).strftime("%Y-%m-%d %H:%M")
        messages.append(ChatMessage(sender="我", text=mine[i % len(mine)], time=stamp))
        messages.append(ChatMessage(sender="小满", text=theirs[i % len(theirs)], time=stamp))
    # A closing beat that matches the synthetic life situation used in the UI.
    t = (base + timedelta(days=60, minutes=10)).strftime("%Y-%m-%d %H:%M")
    messages += [
        ChatMessage(sender="我", text="今天好点了吗", time=t),
        ChatMessage(sender="小满", text="今天被领导说了一顿，有点难受", time=t),
        ChatMessage(sender="我", text="先别往心里去", time=t),
        ChatMessage(sender="小满", text="算了，不说了，你忙吧", time=t),
    ]
    return DatasetConversation(contact_name="小满", messages=messages)


DEMO_PROFILE = {
    "contact_name": "小满",
    "my_style": "句子短，习惯用「嗯」「确实」「行吧」；很少用感叹号，通常一两句说完。",
    "my_phrases": ["嗯", "确实", "行吧", "笑死"],
    "my_personality": "嘴上淡淡，心里其实记着对方说过的事。",
    "my_strengths": ["对方认真说事时，会主动多问一句", "不随便打断，会听完"],
    "my_growth_areas": ["有时只回一两个字，对方接不下去", "着急时会先讲道理，没先接住情绪"],
    "contact_summary": "做设计的小满，最近在赶项目；嘴上说没事，其实希望有人认真听她讲完。",
    "contact_facts": [
        {"topic": "近况", "text": "最近在赶项目，经常加班", "evidence": "最近一直在赶项目", "confidence": "medium"},
        {"topic": "安慰方式", "text": "难受时先想被理解，不喜欢立刻被讲道理", "evidence": "先别说了，让我缓缓", "confidence": "medium"},
        {"topic": "喜好", "text": "喜欢拿铁和肉桂卷，不吃香菜", "evidence": "", "confidence": "low"},
    ],
    "relationship_summary": "互相信任的朋友，平时会互怼，认真说事时都会接住对方。",
    "interaction_tips": [
        "她说累的时候，先接住情绪，别急着给建议",
        "她开玩笑时可以顺着接梗，别太较真",
        "她只回一句时，可以自然补一个具体的小问题",
    ],
}


def grab(win, name: str) -> None:
    win.update_idletasks()
    win.update()
    time.sleep(0.25)
    win.update()
    x, y = win.winfo_rootx(), win.winfo_rooty()
    w, h = win.winfo_width(), win.winfo_height()
    img = ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True)
    path = OUT / name
    img.save(path)
    print("saved", path.name, img.size, flush=True)


def capture_wizard():
    from wuyan_desktop.ui import WuyanApp
    import wuyan_desktop.auto_ui as aui

    conv = demo_conversation()
    save_profile(dict(DEMO_PROFILE))
    # Make the wizard's automatic dataset load return our synthetic sample only.
    aui.load_dataset_files = lambda paths: [conv]

    root = tk.Tk()
    root.withdraw()
    app = WuyanApp(root)
    cfg = app.cfg
    cfg.update({
        "endpoint": "https://example.invalid/v1",
        "model": "DeepSeek",
        "auto_contact": "小满",
        "auto_my_view": "朋友",
        "auto_their_view": "好朋友",
        "auto_goal": "自然地关心她",
        "limit": 30,
    })
    app.api_key = "demo-key-not-real"
    app._refresh_model_label()

    wiz = aui.AutoSetupDialog(app)
    root.update()
    time.sleep(0.3)
    root.update()
    print("wizard convs:", [(c.contact_name, len(c.messages)) for c in wiz.conversations], flush=True)
    wiz.lift()
    grab(wiz, "01_sample.png")

    wiz._show_step(1)
    root.update()
    grab(wiz, "02_profile.png")

    wiz.my_view_var.set("朋友")
    wiz.their_view_var.set("好朋友")
    wiz.goal_var.set("自然地关心她")
    wiz._show_step(2)
    root.update()
    grab(wiz, "03_positioning.png")

    wiz.rect = (260, 160, 842, 801)
    wiz.limit_var.set("30")
    wiz.skip_title_var.set(False)
    wiz._preview_text_cache = (
        "✓ 识别到聊天对象：“小满”（开始后会自动跟随聊天标题切换）\n"
        "识别到 8 行消息文字，其中按左右位置分为：我 2 行 / 对方 6 行。\n"
        "\n"
        "[对方] 今天怎么样\n"
        "[对方] 还行，有点累\n"
        "[我] 辛苦了，早点睡\n"
        "[对方] 今天被领导说了一顿，有点难受\n"
        "[我] 先别往心里去\n"
        "[对方] 算了，不说了，你忙吧\n"
        "\n"
        "这只是识别预览，还没有开始监听。确认上面的文字和说话人正确后，再点“开始监听”。"
    )
    wiz._show_step(3)
    root.update()
    grab(wiz, "04_capture.png")

    wiz.cancel()
    root.update()
    try:
        root.destroy()
    except tk.TclError:
        pass
    print("wizard captures done", flush=True)


REPLY = json.dumps({
    "replies": [
        ["他怎么这样啊？到底说了你什么，跟我说说。"],
        ["这也太气人了。要不要我陪你骂两句？"],
        ["被说了肯定不好受。先歇会儿，想说的时候我听着。"],
    ],
    "reason": "先站到 TA 这边，再问细节",
}, ensure_ascii=False)
REQUEST_COUNT = []


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        REQUEST_COUNT.append(self.rfile.read(n))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for i in range(0, len(REPLY), 23):
            chunk = {"choices": [{"delta": {"content": REPLY[i:i + 23]}, "finish_reason": None}]}
            self.wfile.write(("data: " + json.dumps(chunk, ensure_ascii=False) + "\n\n").encode("utf-8"))
            self.wfile.flush()
            time.sleep(0.08)  # make the "用时 X.Xs" footer look like a real model call
        self.wfile.write(b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n')
        self.wfile.flush()


def capture_session():
    from wuyan_desktop.ui import WuyanApp
    from wuyan_desktop.auto_ui import AutoSessionWindow
    from wuyan_desktop.learning import get_profile

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    root = tk.Tk()
    root.withdraw()
    app = WuyanApp(root)
    app.cfg["endpoint"] = f"http://127.0.0.1:{port}/v1"
    app.cfg["model"] = "DeepSeek"
    app.api_key = "demo-key-not-real"

    fake = tk.Toplevel(root)
    fake.geometry("760x520+40+40")
    fake.configure(bg="#f2f2f2")
    fake.attributes("-topmost", True)
    font = ("Microsoft YaHei UI", 14)
    tk.Label(fake, text="小满", font=("Microsoft YaHei UI", 15), bg="#f2f2f2").place(x=298, y=12)
    tk.Label(fake, text="今天被领导说了一顿，有点难受", font=font, bg="white", padx=10, pady=5).place(x=30, y=70)
    tk.Label(fake, text="先别往心里去", font=font, bg="#95ec69", padx=10, pady=5).place(x=540, y=130)
    tk.Label(fake, text="发送", font=font, bg="#f2f2f2").place(x=680, y=480)
    root.update()
    time.sleep(0.4)
    fake.update()
    rect = (fake.winfo_rootx(), fake.winfo_rooty(),
            fake.winfo_rootx() + fake.winfo_width(), fake.winfo_rooty() + fake.winfo_height())

    profile = get_profile("小满") or dict(DEMO_PROFILE)
    session = AutoSessionWindow(
        app, contact="", profile=profile,
        relationship_context={"my_view_of_them": "朋友", "their_view_of_me": "好朋友",
                              "goal": "自然地关心她"},
        rect=rect, limit=30, skip_title=False,
    )

    def pump(cond, timeout):
        end = time.time() + timeout
        root.update()
        while time.time() < end and not cond():
            root.update()
            time.sleep(0.05)
        root.update()
        return cond()

    assert pump(lambda: session.contact == "小满" and bool(session.live_messages), 25), "no baseline"
    root.update()
    grab(session, "05_session_waiting.png")

    tk.Label(fake, text="算了，不说了，你忙吧", font=font, bg="white", padx=10, pady=5).place(x=30, y=200)
    root.update()
    assert pump(lambda: session.last_result is not None, 35), "no reply"
    root.update()
    time.sleep(0.3)
    root.update()
    grab(session, "06_session_reply.png")
    print("requests:", len(REQUEST_COUNT), "result:", session.last_result, flush=True)

    session.stop()
    root.update()
    time.sleep(0.2)
    try:
        root.destroy()
    except tk.TclError:
        pass
    srv.shutdown()
    srv.server_close()


if __name__ == "__main__":
    capture_wizard()
    capture_session()
    print("capture complete")
