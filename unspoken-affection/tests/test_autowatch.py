import re
import sys
import unittest

from wuyan_desktop import autowatch as _autowatch
from wuyan_desktop.autowatch import (
    OcrLine,
    ScreenSnapshot,
    is_time_label,
    line_is_me,
    new_lines,
    normalize_ocr_text,
    parse_screen,
    ocr_available,
    WindowsOcr,
)


def line(text, x, y, w=200, h=20):
    return OcrLine(text=text, x=x, y=y, width=w, height=h)


class OcrTextProcessingTests(unittest.TestCase):
    def test_normalize_chinese_spaces(self):
        self.assertEqual(normalize_ocr_text("今 天 加 班 到 九 点 ， 累 死 了"), "今天加班到九点，累死了")
        self.assertEqual(normalize_ocr_text("你 好 hello world"), "你好 hello world")

    def test_time_labels(self):
        for value in ["2022年8月3日 22:27", "22:27", "昨天 22:27", "星期三 22:27",
                      "2026 年 12 月 25 日 16 ： 50"]:
            self.assertTrue(is_time_label(value), value)
        self.assertFalse(is_time_label("22:27 到我办公室"))
        self.assertFalse(is_time_label("今天加班"))

    def test_line_left_right(self):
        width = 700
        self.assertFalse(line_is_me(line("左边", 40, 80), width))
        right = line("右边", 440, 80)  # right margin 60, left margin 440
        self.assertTrue(line_is_me(right, width))
        self.assertIsNone(line_is_me(line("居中", 250, 80, 200), width))

    def test_title_matching_and_message_filter(self):
        raw = [
            line("小夏", 250, 15, 150),
            line("你周末有空吗？", 40, 80, 200),
            line("2022年8月3日 22:27", 260, 120, 180),
            line("好呀", 500, 160, 100),
        ]
        snap = parse_screen(raw, 700, 400, "小夏")
        self.assertTrue(snap.title_ok)
        self.assertEqual(snap.title_text, "小夏")
        self.assertEqual([x.text for x in snap.lines], ["你周末有空吗？", "好呀"])
        msgs = snap.to_messages("小夏")
        self.assertEqual([(m.sender, m.text) for m in msgs],
                         [("小夏", "你周末有空吗？"), ("我", "好呀")])

    def test_title_mismatch_marks_false(self):
        snap = parse_screen([line("另一个人", 10, 10), line("你好", 40, 80)], 700, 400, "小夏")
        self.assertFalse(snap.title_ok)

    def test_title_is_detected_without_a_known_contact(self):
        raw = [
            line("4", 420, 6, 17, 20),
            line("小夏", 13, 46, 37, 20),
            line("14:24", 270, 224, 38, 18),
            line("有点累", 79, 116, 37, 22),
            line("周末一起吃饭吧", 350, 382, 120, 20),
        ]
        snap = parse_screen(raw, 600, 600, "")
        self.assertTrue(snap.title_ok)
        self.assertEqual(snap.title_text, "小夏")
        self.assertNotIn("小夏", [x.text for x in snap.lines])

    def test_bubble_colour_hint_overrides_ambiguous_width(self):
        # A very wide right-aligned bubble has almost equal margins; geometry
        # alone would call it "not mine".  The green-fill hint corrects that.
        wide = OcrLine("这是一条很长的我自己发的消息", 80, 100, 400, 20, is_me_hint=True)
        self.assertTrue(line_is_me(wide, 580))
        plain = OcrLine("这是一条很长的我自己发的消息", 80, 100, 400, 20, is_me_hint=False)
        self.assertFalse(line_is_me(plain, 580))

    def test_new_lines_insert_at_bottom(self):
        before = ScreenSnapshot(700, 400, True, "", [line("一", 40, 80), line("二", 40, 120)])
        after = ScreenSnapshot(700, 400, True, "", [line("一", 40, 80), line("二", 40, 120),
                                                   line("三", 40, 160)])
        added = new_lines(before, after)
        self.assertEqual([x.text for x in added], ["三"])

    def test_new_lines_after_scrolling_top(self):
        before = ScreenSnapshot(700, 400, True, "", [line(str(i), 40, 60 + i * 30) for i in range(5)])
        after = ScreenSnapshot(700, 400, True, "", [line(str(i), 40, 60 + i * 30) for i in range(1, 6)])
        added = new_lines(before, after)
        self.assertEqual([x.text for x in added], ["5"])

    def test_no_change_no_new(self):
        snap = ScreenSnapshot(700, 400, True, "", [line("a", 40, 80), line("b", 40, 120)])
        self.assertEqual(new_lines(snap, snap), [])

    def test_scroll_up_does_not_create_bottom_message(self):
        before = ScreenSnapshot(700, 400, True, "", [line(str(i), 40, 60 + (i % 5) * 30) for i in range(5)])
        after = ScreenSnapshot(700, 400, True, "", [line("old", 40, 50)] + [
            line(str(i), 40, 60 + i * 30) for i in range(4)])
        self.assertEqual(new_lines(before, after), [])

    def test_input_box_noise_is_not_treated_as_messages(self):
        # A rectangle that includes the input box also sees toolbar icons, the
        # send button and desktop icons below the window.  They must not become
        # fake chat messages.
        raw = [
            line("小夏", 30, 10, 40, 20),
            line("有点累", 40, 80, 60, 22),
            line("最近在赶项目", 40, 130, 150, 20),
            line("∞", 80, 380, 20, 20),
            line("发送", 500, 470, 40, 20),
            line("network", 480, 540, 60, 20),
        ]
        snap = parse_screen(raw, 600, 600, "小夏")
        self.assertTrue(snap.title_ok)
        self.assertEqual([x.text for x in snap.lines], ["有点累", "最近在赶项目"])

    def test_new_message_before_input_noise_is_detected_automatically(self):
        # Regression: input-box OCR junk used to come after the conversation,
        # so a newly appended TA message was a middle insertion and new_lines()
        # ignored it -> no automatic generation until "重新生成" was clicked.
        noise = [line("∞", 80, 380, 20, 20), line("发送", 500, 470, 40, 20)]
        before = [line("小夏", 30, 10, 40, 20), line("有点累", 40, 80, 60, 22)] + noise
        after = [line("小夏", 30, 10, 40, 20), line("有点累", 40, 80, 60, 22),
                 line("这个项目事情真多", 40, 140, 200, 20),
                 line("这两天有点忙不过来", 40, 165, 200, 20)] + noise
        prev = parse_screen(before, 600, 600, "小夏")
        cur = parse_screen(after, 600, 600, "小夏")
        added = new_lines(prev, cur)
        self.assertEqual([x.text for x in added], ["这个项目事情真多", "这两天有点忙不过来"])
        self.assertNotIn("发送", [x.text for x in cur.lines])


class WindowsOcrTests(unittest.TestCase):
    @unittest.skipUnless(ocr_available()[0] and _autowatch._WINRT_ERROR is None, "Windows Chinese OCR not available")
    def test_synthetic_chinese_chat_image(self):
        try:
            from PIL import Image, ImageDraw, ImageFont
        except Exception as error:
            self.skipTest(f"Pillow unavailable: {error}")
        font_path = r"C:\Windows\Fonts\msyh.ttc"
        try:
            font = ImageFont.truetype(font_path, 22)
        except OSError:
            self.skipTest("Microsoft YaHei font unavailable")
        image = Image.new("RGB", (720, 340), "#F4F4F4")
        draw = ImageDraw.Draw(image)
        draw.text((250, 12), "小夏", font=font, fill="black")
        draw.rounded_rectangle((40, 70, 430, 112), 10, fill="white")
        draw.text((52, 78), "你周末有空吗？", font=font, fill="black")
        draw.rounded_rectangle((300, 150, 690, 192), 10, fill="#95EC69")
        draw.text((312, 158), "周六下午可以", font=font, fill="black")

        ocr = WindowsOcr()
        raw = ocr.recognize(image)
        snapshot = parse_screen(raw, image.width, image.height, "小夏")
        self.assertTrue(snapshot.title_ok)
        self.assertIn("小夏", snapshot.title_text)
        texts = "\n".join(line.text for line in snapshot.lines)
        self.assertIn("周末有", texts)
        self.assertIn("周六下午可以", texts)
        messages = snapshot.to_messages("小夏")
        self.assertTrue(any(m.sender == "小夏" and "周末有" in m.text for m in messages))
        self.assertTrue(any(m.sender == "我" and "周六下午可以" in m.text for m in messages))


class RapidOcrTests(unittest.TestCase):
    def test_single_character_bubble_is_recognized(self):
        from wuyan_desktop import autowatch
        if getattr(autowatch, "_RapidOCR", None) is None:
            self.skipTest("RapidOCR runtime unavailable")
        try:
            from PIL import Image, ImageDraw, ImageFont
        except Exception as error:
            self.skipTest(f"Pillow unavailable: {error}")
        try:
            font = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 14)
        except OSError:
            self.skipTest("Microsoft YaHei font unavailable")
        image = Image.new("RGB", (420, 180), "white")
        draw = ImageDraw.Draw(image)
        draw.text((30, 20), "哦", font=font, fill="black")
        draw.text((30, 80), "好的", font=font, fill="black")
        draw.text((30, 140), "你周末有空吗？", font=font, fill="black")
        ocr = autowatch.RapidOcr()
        texts = [line.text for line in ocr.recognize(image)]
        self.assertIn("哦", texts)
        self.assertIn("好的", texts)
        self.assertIn("你周末有空吗？", texts)


if __name__ == "__main__":
    unittest.main()
