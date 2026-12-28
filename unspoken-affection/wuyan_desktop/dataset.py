"""Parsing and storage helpers for the long-form chat dataset.

Besides ordinary timestamped logs, the desktop build understands a common
marked-up chat export format:

    聊天记录（与“小林”）
    说明：绿色气泡为“我”，白色气泡为“她”...
    ——— 2024年1月5日 20:15 ———
    我：周末有空吗
    她：有空呀
    （系统：...撤回了一条消息）

Several conversations may live in one file, or in several files.  They are
grouped by contact name.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Iterable, List, Optional, Sequence

from .chat_parser import ChatMessage, ChatParseError, parse_chat_text


@dataclass
class DatasetConversation:
    contact_name: str
    messages: List[ChatMessage] = field(default_factory=list)
    description: str = ""
    source_files: List[str] = field(default_factory=list)

    def stats(self) -> dict:
        mine = [m for m in self.messages if m.sender == "我" and not is_media_only(m.text)]
        others = [m for m in self.messages if m.sender != "我"]
        times = [m.time for m in self.messages if m.time]
        my_lengths = [len(m.text) for m in mine if m.text.strip()]
        return {
            "messages": len(self.messages),
            "mine": len([m for m in self.messages if m.sender == "我"]),
            "others": len(others),
            "text_messages": len(mine) + len([m for m in others if not is_media_only(m.text)]),
            "avg_my_length": round(sum(my_lengths) / len(my_lengths), 1) if my_lengths else 0,
            "first_time": times[0] if times else "",
            "last_time": times[-1] if times else "",
        }


_HEADER_RE = re.compile(
    r"^\s*聊天记录\s*[（(]\s*(?:与|和)?\s*[“\"「『]?\s*(?P<name>.+?)\s*[”\"」』]?\s*[）)]\s*$"
)
_TIME_SEPARATOR_RE = re.compile(r"^\s*[—\-=]{2,}\s*(?P<value>.+?)\s*[—\-=]{2,}\s*$")
_TIME_FULL_RE = re.compile(
    r"(?P<year>\d{4})年(?P<month>\d{1,2})月(?P<day>\d{1,2})日\s*"
    r"(?P<hour>\d{1,2}):(?P<minute>\d{2})"
)
_MESSAGE_RE = re.compile(r"^(?P<sender>[^：:\n]{1,40})[：:]\s*(?P<text>.*)$")
_SYSTEM_LINE_RE = re.compile(r"^[（(]\s*系统[:：].*[)）]\s*$")
_MEDIA_RE = re.compile(r"^【(?:表情包|图片|语音|视频|文件)[：:].*】$")


def is_media_only(text: str) -> bool:
    return bool(_MEDIA_RE.match((text or "").strip()))


def _clean_contact(name: str) -> str:
    value = (name or "").strip().strip("“”\"'「」『』 ")
    return value or "对方"


def _format_time_label(value: str) -> str:
    match = _TIME_FULL_RE.search(value)
    if match:
        try:
            return datetime(
                int(match.group("year")), int(match.group("month")), int(match.group("day")),
                int(match.group("hour")), int(match.group("minute")),
            ).strftime("%Y-%m-%d %H:%M")
        except ValueError:
            pass
    return value.strip()


def _parse_marked_blocks(text: str) -> List[DatasetConversation]:
    """Parse the header / em-dash timestamp format used by dataset.txt."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").splitlines()
    conversations: List[DatasetConversation] = []
    current: Optional[DatasetConversation] = None
    current_time = ""
    description = ""
    buffer: List[str] = []

    def flush_buffer() -> None:
        nonlocal buffer
        buffer = []

    for raw in lines:
        line = raw.replace("\u200b", "").replace("\ufeff", "").strip()
        if not line:
            continue
        header = _HEADER_RE.match(line)
        if header:
            flush_buffer()
            current = DatasetConversation(contact_name=_clean_contact(header.group("name")),
                                          description=description)
            conversations.append(current)
            current_time = ""
            description = ""
            continue
        if current is None:
            if line.startswith("说明：") or line.startswith("说明:"):
                description = line.split("：", 1)[-1].split(":", 1)[-1].strip()
            continue
        if line.startswith("说明：") or line.startswith("说明:"):
            if not current.description:
                current.description = line.split("：", 1)[-1].split(":", 1)[-1].strip()
            continue
        separator = _TIME_SEPARATOR_RE.match(line)
        if separator and _TIME_FULL_RE.search(separator.group("value")):
            current_time = _format_time_label(separator.group("value"))
            flush_buffer()
            continue
        if _SYSTEM_LINE_RE.match(line) or "撤回了一条消息" in line and line.startswith(("（", "(")):
            continue
        message = _MESSAGE_RE.match(line)
        if message:
            # "说明：..." lines and ordinary prose containing a colon should not
            # become a speaker.  Senders are short names (我 / 她 / 她 / a nickname).
            sender = message.group("sender").strip()
            body = message.group("text").strip()
            if sender in {"说明", "注", "备注"}:
                continue
            if sender in {"她", "他", "TA", "ta"}:
                sender = current.contact_name
            current.messages.append(ChatMessage(sender=sender, text=body, time=current_time))
            continue
        # A continuation of the previous message (multi-line text).
        if current.messages:
            current.messages[-1].text = (current.messages[-1].text + "\n" + line).strip()
        else:
            buffer.append(line)
    return [c for c in conversations if c.messages]


def parse_dataset_text(text: str, fallback_contact: str = "对方") -> List[DatasetConversation]:
    """Parse a dataset string into one or more contact conversations.

    Marked-up exports (with the "聊天记录（与“...”）" header) are preferred.
    If there is no such header, the general chat parser is used and the contact
    name comes from the caller (often the file name).
    """
    cleaned = (text or "").replace("\ufeff", "")
    if not cleaned.strip():
        raise ChatParseError("数据集是空的。")
    if any(_HEADER_RE.match(line.strip()) for line in cleaned.splitlines()):
        conversations = _parse_marked_blocks(cleaned)
        if not conversations:
            raise ChatParseError("疑似微信导出格式，但没有解析到消息。")
        return conversations
    result = parse_chat_text(cleaned)
    return [DatasetConversation(contact_name=fallback_contact, messages=list(result.messages))]


def _decode_file(path: Path) -> str:
    raw = path.read_bytes()
    if len(raw) > 30 * 1024 * 1024:
        raise ChatParseError("数据集文件超过 30 MB，请拆分或截取后重试。")
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16")
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def load_dataset_files(paths: Sequence[str | Path]) -> List[DatasetConversation]:
    """Read files and merge conversations that share the same contact name."""
    merged: dict[str, DatasetConversation] = {}
    for item in paths:
        path = Path(item)
        if not path.is_file():
            raise ChatParseError(f"找不到数据集文件：{path}")
        fallback = re.sub(r"\.(txt|md|json|jsonl|csv|tsv|log)$", "", path.name, flags=re.IGNORECASE)
        text = _decode_file(path)
        conversations = parse_dataset_text(text, fallback_contact=fallback)
        for conversation in conversations:
            conversation.source_files.append(str(path))
            key = conversation.contact_name
            if key in merged:
                target = merged[key]
                target.messages.extend(conversation.messages)
                if not target.description:
                    target.description = conversation.description
                target.source_files.extend(conversation.source_files)
            else:
                merged[key] = conversation
    return list(merged.values())


def format_conversation_for_learning(conversation: DatasetConversation,
                                     max_chars: int = 50_000) -> tuple[str, bool]:
    """Return a chronological training excerpt and whether it was truncated."""
    lines: List[str] = []
    for message in conversation.messages:
        speaker = "我" if message.sender == "我" else "对方"
        stamp = f"[{message.time}] " if message.time else ""
        lines.append(f"{stamp}{speaker}：{message.text}")
    full = "\n".join(lines)
    if len(full) <= max_chars:
        return full, False

    # Keep the earliest and the most recent parts; the middle is represented by
    # a marker.  This favours recent style / relationship facts while retaining
    # the beginning of the story.
    per_side = max(1000, (max_chars - 200) // 2)
    head: List[str] = []
    used = 0
    for line in lines:
        if used + len(line) + 1 > per_side:
            break
        head.append(line)
        used += len(line) + 1
    tail: List[str] = []
    used = 0
    for line in reversed(lines):
        if used + len(line) + 1 > per_side:
            break
        tail.append(line)
        used += len(line) + 1
    tail.reverse()
    omitted = max(0, len(lines) - len(head) - len(tail))
    return "\n".join(head + [f"……（中间省略 {omitted} 条消息）……"] + tail), True
