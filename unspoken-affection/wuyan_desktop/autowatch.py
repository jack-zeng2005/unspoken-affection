"""Automatic screen-window reading for the desktop auto-reply mode.

This module uses only *the pixels visible inside a rectangle chosen by the
user*.  It never opens WeChat's databases, never injects into WeChat and never
uploads screenshots.  OCR is performed locally by Windows.Media.Ocr; only the
recognised text is passed to the model provider.

The OCR-backed parts need Windows 10/11 and the dependencies from requirements.txt
(64-bit Python 3.8-3.14; run.bat starts it with this project's .venv).  Pure helpers
for interpreting OCR lines are testable without those dependencies.
"""

from __future__ import annotations

import asyncio
import difflib
import io
import re
import sys
import threading
import time
import queue
from dataclasses import dataclass
from typing import Any, Iterable, List, Optional, Sequence, Tuple

try:
    from PIL import Image, ImageGrab  # type: ignore
    _PIL_ERROR: Optional[BaseException] = None
except Exception as exc:  # pragma: no cover - depends on Python version
    Image = None  # type: ignore
    ImageGrab = None  # type: ignore
    _PIL_ERROR = exc

try:
    from winrt.windows.media.ocr import OcrEngine  # type: ignore
    from winrt.windows.globalization import Language  # type: ignore
    from winrt.windows.graphics.imaging import BitmapDecoder  # type: ignore
    from winrt.windows.storage.streams import DataWriter, InMemoryRandomAccessStream  # type: ignore
    _WINRT_ERROR: Optional[BaseException] = None
except Exception as exc:  # pragma: no cover - depends on Python version
    OcrEngine = None  # type: ignore
    Language = None  # type: ignore
    BitmapDecoder = None  # type: ignore
    DataWriter = None  # type: ignore
    InMemoryRandomAccessStream = None  # type: ignore
    _WINRT_ERROR = exc

if sys.version_info < (3, 8):
    _RapidOCR = None  # type: ignore
    _RAPID_ERROR: Optional[BaseException] = RuntimeError("RapidOCR 需要 Python 3.8+")
else:
    try:
        # RapidOCR ships PP-OCRv6 models inside the wheel.  It is the preferred
        # engine because Windows OCR drops very short lines (a lone "哦"/"嗯")
        # and misreads some small screen fonts more often.
        from rapidocr import RapidOCR as _RapidOCR  # type: ignore
        _RAPID_ERROR = None
    except Exception as exc:  # pragma: no cover - depends on Python version
        _RapidOCR = None  # type: ignore
        _RAPID_ERROR = exc


@dataclass(frozen=True)
class OcrLine:
    text: str
    x: float
    y: float
    width: float
    height: float
    # Colour-based speaker cue from the screenshot (True = my green bubble).
    # None means "not determined, use bubble geometry".
    is_me_hint: Optional[bool] = None

    @property
    def right(self) -> float:
        return self.x + self.width

    @property
    def bottom(self) -> float:
        return self.y + self.height

    @property
    def center_y(self) -> float:
        return self.y + self.height / 2.0

    @property
    def center_x(self) -> float:
        return self.x + self.width / 2.0


@dataclass
class ScreenSnapshot:
    width: int
    height: int
    title_ok: bool
    title_text: str
    lines: List[OcrLine]

    def to_messages(self, contact_name: str) -> List[Any]:
        """Convert this snapshot to ChatMessage objects (imported lazily)."""
        from .chat_parser import ChatMessage
        result = []
        for line in self.lines:
            is_me = line_is_me(line, self.width)
            if is_me is None:
                continue
            sender = "我" if is_me else contact_name
            result.append(ChatMessage(sender=sender, text=line.text, time=""))
        return result


def _norm_contact(value: str) -> str:
    return re.sub(r"[\s“”\"'「」『』]+", "", value or "")


def normalize_ocr_text(text: str) -> str:
    """Fix Windows OCR's habit of putting spaces between Chinese characters."""
    value = (text or "").replace("\u200b", "").strip()
    value = re.sub(r"(?<=[\u4e00-\u9fff]) +(?=[\u4e00-\u9fff])", "", value)
    value = re.sub(r"(?<=[\u4e00-\u9fff]) +(?=[，。！？；：、,.!?;:…])", "", value)
    value = re.sub(r"(?<=[，。！？；：、,.!?;:…]) +(?=[\u4e00-\u9fff])", "", value)
    value = re.sub(r"[ \t]+", " ", value)
    return value.strip()


_TIME_LABEL_PATTERNS = [
    re.compile(r"^(?:(?:19|20)\d{2}[年./-])?\d{1,2}[月./-]\d{1,2}日?"
               r"(?:上午|下午|中午|晚上|凌晨)?\d{1,2}:\d{2}$"),
    re.compile(r"^(?:昨天|前天|今天)?(?:上午|下午|中午|晚上|凌晨)?\d{1,2}:\d{2}$"),
    re.compile(r"^(?:星期|周)[一二三四五六日天]\d{1,2}:\d{2}$"),
    re.compile(r"^(?:昨天|前天)(?:上午|下午|中午|晚上|凌晨)?\d{1,2}:\d{2}$"),
]


def is_time_label(text: str) -> bool:
    compact = re.sub(r"\s+", "", text or "").replace("：", ":")
    return any(pattern.fullmatch(compact) for pattern in _TIME_LABEL_PATTERNS)


def _is_system_text(text: str) -> bool:
    compact = re.sub(r"\s+", "", text or "")
    return (
        "撤回了一条消息" in compact
        or "以下为新消息" in compact
        or compact.startswith("对方正在输入")
        or compact in {"查看更多消息", "查看全部消息", "消息已发出，但被对方拒收了"}
    )


_SEND_BUTTON = re.compile(r"^发送(?:[（(](?:[Ss]|发送)[)）])?$")


def _input_area_cutoff(lines: Sequence[OcrLine], width: int, height: int) -> Optional[float]:
    """Find the top of WeChat's input area so its buttons/text are not messages.

    The send button lives at the bottom-right of the chat window.  A selected
    rectangle often includes the whole window (title + messages + input box).
    OCR then sees toolbar icons, the send button, and any typed draft as extra
    "messages" below the real conversation.  Those trailing junk lines also
    break the "new lines are appended at the bottom" assumption.  If we find
    the send button, ignore everything from roughly the input-box top downward.
    """
    for line in lines:
        compact = re.sub(r"\s+", "", line.text or "")
        if not _SEND_BUTTON.fullmatch(compact):
            continue
        if line.center_y < height * 0.45 or line.center_x < width * 0.55:
            continue
        return line.y - max(70.0, height * 0.14)
    return None


def line_is_me(line: OcrLine, width: int) -> Optional[bool]:
    """Return True for a right-aligned bubble, False for left, None for centred."""
    if line.is_me_hint is not None:
        return bool(line.is_me_hint)
    left_margin = line.x
    right_margin = width - line.right
    if abs(left_margin - right_margin) < max(18.0, width * 0.06):
        # Short bubbles near the middle: fall back to which half their centre
        # lies in.  Centred time/system labels are filtered before this point.
        if abs(line.center_x - width / 2.0) <= 1.5:
            return None
        return line.center_x > width / 2.0
    return right_margin < left_margin


def _detect_title_line(lines: Sequence[OcrLine], width: int, height: int) -> Optional[OcrLine]:
    """Find the chat title without knowing the contact name in advance."""
    candidates: List[OcrLine] = []
    for line in lines:
        if not (height * 0.035 <= line.center_y <= height * 0.24):
            continue
        if line.x > width * 0.45 or line.width > width * 0.6:
            continue
        if not re.search(r"[\u4e00-\u9fffA-Za-z0-9]", line.text):
            continue
        candidates.append(line)
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item.center_y, item.x))
    return candidates[0]


def _colour_speaker_hint(image, line: OcrLine, background: Optional[Tuple[int, int, int]]) -> Optional[bool]:
    """Use the bubble fill colour as a speaker cue when it is unambiguous.

    Default WeChat on Windows: outgoing bubbles are green, incoming bubbles are
    light grey on a near-white window.  Bubbles spanning most of the window
    width break the left/right-margin heuristic, so colour is a useful extra
    signal.  Timestamps on plain window background get no hint (geometry then
    correctly classifies them as centred).
    """
    if image is None:
        return None
    try:
        rgb = image.convert("RGB")
        left = max(0, int(line.x) - 5)
        top = max(0, int(line.y) - 2)
        right = min(rgb.width, int(line.x + line.width) + 5)
        bottom = min(rgb.height, int(line.y + line.height) + 2)
        if right <= left or bottom <= top:
            return None
        crop = rgb.crop((left, top, right, bottom))
        colours = crop.getcolors(maxcolors=crop.width * crop.height)
        if not colours:
            return None
        colours.sort(key=lambda pair: pair[0], reverse=True)
        count, (r, g, b) = colours[0]
        # Green-dominant fill = outgoing bubble in WeChat's light/dark themes.
        if g - r >= 25 and g - b >= 25:
            return True
        if background is not None:
            distance = abs(r - background[0]) + abs(g - background[1]) + abs(b - background[2])
            # A fill clearly different from the window background is a bubble,
            # and it is not green -> incoming.
            if distance >= 18:
                return False
    except Exception:
        return None
    return None


def parse_screen(lines: Sequence[OcrLine], width: int, height: int,
                 expected_contact: str, image=None) -> ScreenSnapshot:
    """Extract title status and message rows from raw OCR lines."""
    cleaned: List[OcrLine] = []
    for line in lines:
        text = normalize_ocr_text(line.text)
        if text:
            cleaned.append(OcrLine(text, line.x, line.y, line.width, line.height))
    cleaned.sort(key=lambda item: (item.y, item.x))

    expected = _norm_contact(expected_contact)
    title_line: Optional[OcrLine] = None
    title_ok = not expected
    background: Optional[Tuple[int, int, int]] = None
    if image is not None:
        try:
            small = image.convert("RGB").resize((60, 60))
            colours = small.getcolors(maxcolors=60 * 60) or []
            colours.sort(key=lambda pair: pair[0], reverse=True)
            if colours:
                background = colours[0][1]
        except Exception:
            background = None
    if image is not None:
        with_hints: List[OcrLine] = []
        for line in cleaned:
            hint = _colour_speaker_hint(image, line, background)
            with_hints.append(OcrLine(line.text, line.x, line.y, line.width, line.height, hint))
        cleaned = with_hints
    if expected:
        for line in cleaned:
            if line.center_y <= height * 0.30 and expected in _norm_contact(line.text):
                title_line = line
                title_ok = True
                break
    else:
        title_line = _detect_title_line(cleaned, width, height)
    title_text = title_line.text if title_line is not None else ""

    input_cutoff = _input_area_cutoff(cleaned, width, height)

    # Lines above the matched title are window chrome.  The first message may
    # start very close to the title, so only skip lines whose centre is above
    # the title line's bottom edge.
    header_bottom = title_line.bottom if title_line is not None else -1.0
    messages: List[OcrLine] = []
    for line in cleaned:
        if title_line is not None and line is title_line:
            continue
        if title_line is not None and line.center_y < header_bottom:
            continue
        if title_line is None and line.center_y < height * 0.045:
            # Without a title match we still exclude only a narrow top strip
            # (some chat windows have title bars partly outside the box).
            continue
        if is_time_label(line.text) or _is_system_text(line.text):
            continue
        if input_cutoff is not None and line.center_y > input_cutoff:
            # Toolbar icons, the send button and draft text in the input box.
            continue
        messages.append(line)

    return ScreenSnapshot(width=width, height=height, title_ok=title_ok,
                          title_text=title_text, lines=messages)


def new_lines(previous: ScreenSnapshot, current: ScreenSnapshot) -> List[OcrLine]:
    """Lines appended at the bottom since the previous OCR snapshot.

    A SequenceMatcher handles the common cases: a new bubble is inserted at the
    bottom, or the list scrolls up (delete old top lines + insert new bottom
    lines).  Only trailing inserted/replaced rows are considered so scrolling
    upward doesn't turn old history into a "new message".
    """
    old = [line.text for line in previous.lines]
    new = [line.text for line in current.lines]
    if not new or old == new:
        return []
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    indices: List[int] = []
    for tag, _i1, _i2, j1, j2 in matcher.get_opcodes():
        if j2 == len(new) and tag in ("insert", "replace"):
            indices.extend(range(j1, j2))
    return [current.lines[index] for index in sorted(set(indices))]


def lines_to_messages(lines: Iterable[OcrLine], width: int, contact_name: str):
    """Convert OCR lines to ChatMessage objects, using bubble side for speaker."""
    from .chat_parser import ChatMessage
    result = []
    for line in lines:
        is_me = line_is_me(line, width)
        if is_me is None:
            continue
        result.append(ChatMessage(sender="我" if is_me else contact_name, text=line.text))
    return result


class OcrUnavailable(RuntimeError):
    pass


def ocr_available() -> Tuple[bool, str]:
    if _RapidOCR is not None:
        try:
            RapidOcr()
            return True, "本地 OCR 已就绪：RapidOCR（PP-OCRv6，离线）"
        except Exception:
            pass
    if _PIL_ERROR is not None:
        return False, f"缺少 Pillow：{_PIL_ERROR}"
    if _WINRT_ERROR is not None:
        return False, f"缺少 Windows OCR 组件：{_WINRT_ERROR}"
    try:
        languages = OcrEngine.available_recognizer_languages
        tags = [languages.get_at(i).language_tag for i in range(languages.size)]
    except Exception as error:  # pragma: no cover - Windows runtime issues
        return False, f"Windows OCR 不可用：{error}"
    if not any(tag.lower().startswith("zh") for tag in tags):
        return False, "系统没有中文 OCR 语言包（可用：" + ", ".join(tags) + "）"
    return True, "Windows OCR 已就绪：" + ", ".join(tags)


class WindowsOcr:
    """Thin synchronous wrapper around Windows.Media.Ocr."""

    def __init__(self) -> None:
        if _PIL_ERROR is not None or _WINRT_ERROR is not None:
            raise OcrUnavailable(ocr_available()[1])
        self._engine = None

    def _get_engine(self):
        if self._engine is None:
            engine = OcrEngine.try_create_from_language(Language("zh-Hans"))
            if engine is None:
                engine = OcrEngine.try_create_from_user_profile_languages()
            if engine is None:
                raise OcrUnavailable("Windows OCR 没有可用的中文识别器。")
            self._engine = engine
        return self._engine

    async def _recognize_async(self, image, scale: float = 1.0) -> List[OcrLine]:
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        data = buffer.getvalue()
        stream = InMemoryRandomAccessStream()
        writer = DataWriter(stream)
        writer.write_bytes(data)
        await writer.store_async()
        writer.detach_stream()
        stream.seek(0)
        decoder = await BitmapDecoder.create_async(stream)
        bitmap = await decoder.get_software_bitmap_async()
        result = await self._get_engine().recognize_async(bitmap)
        out: List[OcrLine] = []
        for line in result.lines:
            text = normalize_ocr_text(line.text)
            if not text:
                continue
            words = list(line.words)
            if not words:
                continue
            left = min(word.bounding_rect.x for word in words)
            top = min(word.bounding_rect.y for word in words)
            right = max(word.bounding_rect.x + word.bounding_rect.width for word in words)
            bottom = max(word.bounding_rect.y + word.bounding_rect.height for word in words)
            # Coordinates stay in the original screenshot's pixel space so the
            # rest of the app can keep using the user's rectangle untouched.
            out.append(OcrLine(
                text=text, x=left / scale, y=top / scale,
                width=(right - left) / scale, height=(bottom - top) / scale,
            ))
        return out

    def recognize(self, image) -> List[OcrLine]:
        # Windows OCR is noticeably less accurate on small screen text.  Feed
        # it a 2x Lanczos upscale where the image size limit allows it, then
        # map the word boxes back to original pixels.
        work = image
        scale = 1.0
        try:
            width, height = image.size
            max_dim = float(OcrEngine.max_image_dimension)
            if width > 0 and height > 0 and max_dim > 0:
                wanted = min(2.0, max_dim / max(width, height))
                if wanted >= 1.15:
                    resized = (max(1, int(round(width * wanted))),
                               max(1, int(round(height * wanted))))
                    work = image.resize(resized, Image.Resampling.LANCZOS).convert("RGB")
                    scale = wanted
        except Exception:
            work, scale = image, 1.0
        return asyncio.run(self._recognize_async(work, scale))

    def capture_and_recognize(self, rect: Tuple[int, int, int, int]):
        if ImageGrab is None:
            raise OcrUnavailable(ocr_available()[1])
        image = ImageGrab.grab(bbox=rect, all_screens=True)
        return image, self.recognize(image)


class RapidOcr:
    """Offline PP-OCRv6 engine (RapidOCR + ONNX Runtime)."""

    def __init__(self) -> None:
        if _RapidOCR is None:
            raise OcrUnavailable(f"RapidOCR 不可用：{_RAPID_ERROR}")
        self._engine = None
        # Initialise eagerly so a broken install is reported by ocr_available
        # and the caller can fall back to Windows OCR.
        self._engine = _RapidOCR()

    def recognize(self, image) -> List[OcrLine]:
        result = self._engine(image)
        texts = getattr(result, "txts", None) or ()
        boxes = getattr(result, "boxes", None)
        scores = getattr(result, "scores", None) or ()
        out: List[OcrLine] = []
        for index, raw_text in enumerate(texts):
            text = normalize_ocr_text(str(raw_text))
            if not text or boxes is None or index >= len(boxes):
                continue
            try:
                score = float(scores[index]) if index < len(scores) else 1.0
            except (TypeError, ValueError):
                score = 1.0
            if score < 0.35:
                # Very low-confidence guesses are worse than no text.
                continue
            try:
                points = list(boxes[index])
                xs = [float(point[0]) for point in points]
                ys = [float(point[1]) for point in points]
            except Exception:
                continue
            if not xs or not ys:
                continue
            left, top = min(xs), min(ys)
            out.append(OcrLine(text=text, x=left, y=top,
                               width=max(xs) - left, height=max(ys) - top))
        return out

    def capture_and_recognize(self, rect: Tuple[int, int, int, int]):
        if ImageGrab is None:
            raise OcrUnavailable(ocr_available()[1])
        image = ImageGrab.grab(bbox=rect, all_screens=True)
        return image, self.recognize(image)


class ScreenOcr:
    """Prefer RapidOCR; fall back to Windows.Media.Ocr when it is not usable."""

    def __init__(self) -> None:
        self.engine_name = ""
        self._impl = None
        try:
            self._impl = RapidOcr()
            self.engine_name = "RapidOCR"
        except Exception:
            self._impl = None
        if self._impl is None:
            self._impl = WindowsOcr()
            self.engine_name = "Windows OCR"

    def recognize(self, image) -> List[OcrLine]:
        try:
            return self._impl.recognize(image)
        except Exception:
            if self.engine_name != "RapidOCR":
                raise
            # If ONNX Runtime fails at recognition time, do not lose the
            # feature: switch this instance to the Windows OCR fallback.
            self._impl = WindowsOcr()
            self.engine_name = "Windows OCR"
            return self._impl.recognize(image)

    def capture_and_recognize(self, rect: Tuple[int, int, int, int]):
        if ImageGrab is None:
            raise OcrUnavailable(ocr_available()[1])
        image = ImageGrab.grab(bbox=rect, all_screens=True)
        return image, self.recognize(image)


class ScreenMonitor(threading.Thread):
    """Background screenshot watcher.

    Emits queue messages:
      ("error", message)
      ("baseline", ScreenSnapshot)
      ("snapshot", ScreenSnapshot)   # only when the picture changed
      ("new", [OcrLine, ...], ScreenSnapshot)
      ("stopped",)
    """

    def __init__(self, rect: Tuple[int, int, int, int], expected_contact: str,
                 out_queue: "queue.Queue[tuple]", interval: float = 0.45,
                 stop_event: Optional[threading.Event] = None) -> None:
        super().__init__(daemon=True, name="wuyan-screen-monitor")
        self.rect = tuple(int(v) for v in rect)
        self.expected_contact = expected_contact
        self.queue = out_queue
        self.interval = interval
        self.stop_event = stop_event or threading.Event()
        self._last_signature: Optional[bytes] = None

    def stop(self) -> None:
        self.stop_event.set()

    @staticmethod
    def _signature(image) -> bytes:
        # A coarse perceptual signature.  Cursor blink inside the input box
        # (which is outside the chosen message region) and tiny antialiasing
        # changes do not trigger OCR, while new text does.
        # 256x256 (instead of the old 96x96) keeps a single short bubble visible
        # even when the user framed a large region.  With 96x96 a new "哦"
        # could change fewer than the threshold's 12 pixels and be missed.
        small = image.convert("L").resize((256, 256), Image.Resampling.LANCZOS)
        return small.tobytes()

    def _signature_changed(self, signature: bytes) -> bool:
        if self._last_signature is None:
            self._last_signature = signature
            return True
        old = self._last_signature
        if old == signature:
            return False
        # tolerate tiny compression/antialiasing differences
        changed = sum(1 for a, b in zip(old, signature) if abs(a - b) > 12)
        if changed < 4:
            return False
        self._last_signature = signature
        return True

    def run(self) -> None:
        try:
            if ImageGrab is None or _PIL_ERROR is not None:
                raise OcrUnavailable(ocr_available()[1])
            ocr = ScreenOcr()
        except Exception as error:  # external dependencies may be missing
            self.queue.put(("error", str(error)))
            return

        previous: Optional[ScreenSnapshot] = None
        title_bad = False
        while not self.stop_event.is_set():
            started = time.monotonic()
            needs_title_retry = False
            try:
                image = ImageGrab.grab(bbox=self.rect, all_screens=True)
                signature = self._signature(image)
                if self._signature_changed(signature):
                    raw_lines = ocr.recognize(image)
                    snapshot = parse_screen(raw_lines, image.width, image.height,
                                            self.expected_contact, image=image)
                    if not snapshot.title_ok:
                        # A single bad OCR frame must not freeze the monitor:
                        # re-OCR on the next tick even if the picture itself no
                        # longer changes (the old signature would otherwise
                        # suppress all further recognition).
                        if not title_bad and (previous is not None or self.expected_contact):
                            self.queue.put(("title_mismatch", snapshot))
                        title_bad = True
                        previous = None
                        needs_title_retry = True
                        self._last_signature = None
                    else:
                        title_bad = False
                        if previous is None:
                            previous = snapshot
                            self.queue.put(("baseline", snapshot))
                        else:
                            added = new_lines(previous, snapshot)
                            previous = snapshot
                            self.queue.put(("snapshot", snapshot))
                            if added:
                                self.queue.put(("new", added, snapshot))
            except OcrUnavailable as error:
                self.queue.put(("error", str(error)))
                return
            except Exception as error:
                # A single screenshot/OCR failure should not kill the watcher;
                # report it, wait, and try the next frame.
                self.queue.put(("warn", f"{type(error).__name__}: {error}"))
            elapsed = time.monotonic() - started
            delay = max(0.12, self.interval - elapsed)
            if needs_title_retry:
                # Retry quickly once or twice for a transient OCR glitch, then
                # back off so a genuinely different chat is not OCR'd in a hot
                # loop.
                delay = max(0.6, delay)
            self.stop_event.wait(delay)
        self.queue.put(("stopped",))


class RegionSelector:
    """Full-screen, top-most rectangle selector.

    Drag a new rectangle, drag inside it to move, drag the highlighted bottom-
    right corner to resize.  Enter confirms, Esc cancels.  Coordinates are
    screen coordinates and are compatible with ImageGrab(..., all_screens=True).
    """

    def __init__(self, master, initial: Optional[Sequence[int]] = None) -> None:
        import tkinter as tk

        self._tk = tk
        self.top = tk.Toplevel(master)
        self.top.withdraw()
        self.top.overrideredirect(True)
        self.top.attributes("-topmost", True)
        self.top.attributes("-alpha", 0.35)
        self.top.configure(bg="black")
        self.sw = self.top.winfo_screenwidth()
        self.sh = self.top.winfo_screenheight()
        self.top.geometry(f"{self.sw}x{self.sh}+0+0")
        self.canvas = tk.Canvas(self.top, bg="black", highlightthickness=0, cursor="crosshair")
        self.canvas.pack(fill="both", expand=True)

        self.rect: Optional[List[int]] = list(map(int, initial)) if initial and len(initial) == 4 else None
        self.result: Optional[Tuple[int, int, int, int]] = None
        self._mode: Optional[str] = None
        self._origin = (0, 0)
        self._original_rect: Optional[List[int]] = None
        self._rect_id = None
        self._handle_id = None
        self._hint_id = None
        self._draw_hint()
        self._redraw()
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.top.bind("<Return>", lambda _e: self._confirm())
        self.top.bind("<Escape>", lambda _e: self._cancel())
        self.top.protocol("WM_DELETE_WINDOW", self._cancel)
        self.top.deiconify()
        self.top.lift()
        self.top.focus_force()
        try:
            self.top.grab_set()
        except Exception:
            pass

    def _draw_hint(self) -> None:
        text = "拖动鼠标画出聊天窗口区域（含顶部标题）｜松开后可拖动内部移动 / 拖右下角调整｜Enter 确认，Esc 取消"
        if self._hint_id is None:
            self._hint_id = self.canvas.create_text(
                self.sw // 2, 32, text=text, fill="white",
                font=("Microsoft YaHei UI", 15, "bold"), anchor="center",
            )

    def _redraw(self) -> None:
        if self._rect_id is not None:
            self.canvas.delete(self._rect_id)
            self._rect_id = None
        if self._handle_id is not None:
            self.canvas.delete(self._handle_id)
            self._handle_id = None
        if not self.rect:
            return
        x1, y1, x2, y2 = self.rect
        self._rect_id = self.canvas.create_rectangle(
            x1, y1, x2, y2, outline="#00FF99", width=3, tags="selection",
        )
        self._handle_id = self.canvas.create_rectangle(
            x2 - 9, y2 - 9, x2 + 9, y2 + 9, fill="#00FF99", outline="white",
        )

    def _normal(self, x1: int, y1: int, x2: int, y2: int) -> List[int]:
        x1, x2 = sorted((max(0, x1), min(self.sw, x2)))
        y1, y2 = sorted((max(0, y1), min(self.sh, y2)))
        return [x1, y1, x2, y2]

    def _on_press(self, event) -> None:
        x, y = int(event.x_root), int(event.y_root)
        self._origin = (x, y)
        if self.rect:
            x1, y1, x2, y2 = self.rect
            if abs(x - x2) <= 16 and abs(y - y2) <= 16:
                self._mode = "resize"
                self._original_rect = list(self.rect)
                return
            if x1 <= x <= x2 and y1 <= y <= y2:
                self._mode = "move"
                self._original_rect = list(self.rect)
                return
        self._mode = "new"
        self.rect = [x, y, x, y]

    def _on_drag(self, event) -> None:
        x, y = int(event.x_root), int(event.y_root)
        if self._mode == "new":
            self.rect = self._normal(*self._origin, x, y)
        elif self._mode == "move" and self._original_rect:
            x1, y1, x2, y2 = self._original_rect
            dx, dy = x - self._origin[0], y - self._origin[1]
            w, h = x2 - x1, y2 - y1
            nx = max(0, min(self.sw - w, x1 + dx))
            ny = max(0, min(self.sh - h, y1 + dy))
            self.rect = [nx, ny, nx + w, ny + h]
        elif self._mode == "resize" and self._original_rect:
            x1, y1, _x2, _y2 = self._original_rect
            self.rect = self._normal(x1, y1, x, y)
        self._redraw()

    def _on_release(self, _event) -> None:
        self._mode = None
        self._original_rect = None
        if self.rect:
            x1, y1, x2, y2 = self._normal(*self.rect)
            self.rect = [x1, y1, x2, y2]
            self._redraw()

    def _confirm(self) -> None:
        if not self.rect:
            return
        x1, y1, x2, y2 = self.rect
        if x2 - x1 < 40 or y2 - y1 < 40:
            self.canvas.delete("hint_small")
            self.canvas.create_text(self.sw // 2, 70, text="选区太小了，请重新拖动",
                                    fill="#FFAA66", font=("Microsoft YaHei UI", 14, "bold"),
                                    tags="hint_small")
            return
        self.result = (int(x1), int(y1), int(x2), int(y2))
        try:
            self.top.grab_release()
        except Exception:
            pass
        self.top.destroy()

    def _cancel(self) -> None:
        self.result = None
        try:
            self.top.grab_release()
        except Exception:
            pass
        self.top.destroy()
