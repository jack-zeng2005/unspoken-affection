"""Parse text chat logs into a small, UI-friendly message model.

The desktop build deliberately does not touch WeChat, its database or its UI.
It accepts chat text the user copied or exported:

* plain text in several common timestamp / "name: text" layouts
* JSON (a list of message objects, or a wrapper object with a messages list)
* CSV / TSV with columns such as time, sender, content

Only text is supported. Images, voice and system events are not interpreted.
"""

from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, List, Optional, Sequence, Tuple


class ChatParseError(ValueError):
    """Raised when a text cannot be recognised as a chat log."""


@dataclass
class ChatMessage:
    sender: str
    text: str
    time: str = ""


@dataclass
class ParseResult:
    messages: List[ChatMessage]
    fmt: str
    warnings: List[str] = field(default_factory=list)
    suggested_me: Optional[str] = None

    @property
    def senders(self) -> List[str]:
        seen: set[str] = set()
        result: List[str] = []
        for message in self.messages:
            if message.sender not in seen:
                seen.add(message.sender)
                result.append(message.sender)
        return result


_DATE = r"(?:19|20)\d{2}[-/.年]\d{1,2}[-/.月]\d{1,2}日?"
_TIME = r"\d{1,2}:\d{2}(?::\d{2})?"
_DATETIME = rf"{_DATE}\s*[ T]\s*{_TIME}"

_BRACKET_HEAD = re.compile(
    rf"^[\[【(（]\s*(?P<time>{_DATETIME}|{_TIME})\s*[\]】)）]\s*(?P<rest>.*)$"
)
_LEADING_HEAD = re.compile(rf"^(?P<time>{_DATETIME}|{_TIME})(?:\s+|[-—]\s*)(?P<rest>.*)$")
_NAME_TIME = re.compile(
    rf"^(?P<name>[^:：\[\]【】\n]{{1,40}}?)\s+(?P<time>{_DATETIME})\s*[:：]?\s*(?P<text>.*)$"
)
_NAME_COLON = re.compile(r"^(?P<name>[^:：\n]{1,40})[:：]\s*(?P<text>.*)$")
_SEPARATOR = re.compile(r"^[=\-—_*·\s]{3,}$")
_SYSTEM_NOTICE = re.compile(
    r"^(?:[—-]{2,}\s*)?(?:以下为新消息|以下为聊天记录|你撤回了一条消息|对方撤回了一条消息|"
    r"你已将对方添加到通讯录|以上是打招呼的内容)(?:\s*[—-]{2,})?$"
)
_PUNCTUATION = set("，。！？；,.!?;…")


def _valid_name(value: str) -> bool:
    value = value.strip()
    if not (1 <= len(value) <= 40):
        return False
    if "://" in value or value.lower() in {"http", "https"}:
        return False
    if any(ch in value for ch in "\r\n\t"):
        return False
    return True


def _could_be_name(value: str) -> bool:
    value = value.strip()
    if not _valid_name(value):
        return False
    if len(value) > 30:
        return False
    if any(ch in _PUNCTUATION for ch in value):
        return False
    return True


def _clean_message(sender: str, text: str, time: str) -> Optional[ChatMessage]:
    sender = (sender or "").strip() or "未知"
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return None
    return ChatMessage(sender=sender, text=text, time=(time or "").strip())


def _is_ignored_line(line: str) -> bool:
    return bool(_SEPARATOR.match(line) or _SYSTEM_NOTICE.match(line))


def _parse_plain(text: str) -> ParseResult:
    messages: List[ChatMessage] = []
    warnings: List[str] = []

    def add(sender: str, body: str, time: str) -> None:
        message = _clean_message(sender, body, time)
        if message is not None:
            messages.append(message)

    for raw_line in text.splitlines():
        line = raw_line.replace("\u200b", "").replace("\ufeff", "").rstrip()
        stripped = line.strip()
        if not stripped:
            continue
        if _is_ignored_line(stripped):
            continue

        match = _BRACKET_HEAD.match(stripped) or _LEADING_HEAD.match(stripped)
        if match is not None:
            time = match.group("time").strip()
            rest = match.group("rest").strip()
            if rest:
                name_match = _NAME_COLON.match(rest)
                if name_match is not None and _valid_name(name_match.group("name")):
                    sender = name_match.group("name")
                    body = name_match.group("text")
                    if body.strip():
                        add(sender, body, time)
                    else:
                        messages.append(ChatMessage(sender=sender, text="", time=time))
                    continue
                if _could_be_name(rest):
                    # Timestamp followed by a bare sender name. The message body is
                    # on following lines and gets appended as a continuation below.
                    messages.append(ChatMessage(sender=rest, text="", time=time))
                    continue
            # A timestamp followed by text without a recognisable sender.
            if rest:
                warnings.append("有一行只有时间/正文、没有识别出说话人")
                add("未知", rest, time)
            continue

        name_time = _NAME_TIME.match(stripped)
        if name_time is not None and _could_be_name(name_time.group("name")):
            sender = name_time.group("name")
            body = name_time.group("text")
            if body.strip():
                add(sender, body, name_time.group("time"))
            else:
                messages.append(ChatMessage(sender=sender, text="", time=name_time.group("time")))
            continue

        name_colon = _NAME_COLON.match(stripped)
        if name_colon is not None and _valid_name(name_colon.group("name")):
            sender = name_colon.group("name")
            body = name_colon.group("text")
            if body.strip():
                add(sender, body, "")
            else:
                messages.append(ChatMessage(sender=sender, text="", time=""))
            continue

        # Continuation of the previous message (a multi-line message body).
        if messages:
            previous = messages[-1]
            if previous.text:
                previous.text = previous.text.rstrip() + "\n" + stripped
            else:
                previous.text = stripped
        else:
            warnings.append("开头有无法识别说话人的文本，已标为“未知”")
            add("未知", stripped, "")

    # Remove placeholder messages created for a timestamp-only sender line.
    messages = [m for m in messages if m.text.strip()]
    if not messages:
        raise ChatParseError("没有识别到任何聊天消息。请检查文本是否包含“时间 + 说话人 + 内容”或“说话人：内容”。")
    return ParseResult(messages=messages, fmt="text", warnings=warnings)


_CONTENT_KEYS = ("text", "content", "message", "msg", "body", "msgcontent", "msg_content")
_SENDER_KEYS = (
    "sender", "from", "speaker", "name", "nickname", "author", "username",
    "sender_name", "talker_name",
)
_TIME_KEYS = (
    "time", "timestamp", "date", "datetime", "createtime", "create_time",
    "created_at", "createdat", "ts",
)
_ME_KEYS = ("is_me", "is_self", "from_me", "fromme", "is_send", "issend", "self")


def _first_value(lower: dict[str, Any], keys: Sequence[str]) -> Any:
    for key in keys:
        if key in lower and lower[key] is not None:
            return lower[key]
    return None


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y", "me", "self", "我"}
    return bool(value)


def _coerce_time(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (int, float)):
        try:
            number = float(value)
            if number > 10_000_000_000:  # epoch milliseconds
                number /= 1000.0
            if 100_000_000 <= number <= 4_102_444_800:
                return datetime.fromtimestamp(number).strftime("%Y-%m-%d %H:%M:%S")
        except (OverflowError, OSError, ValueError):
            pass
    text = str(value).strip()
    if re.fullmatch(r"\d{10,13}", text):
        try:
            number = int(text)
            if number > 10_000_000_000:
                number //= 1000
            return datetime.fromtimestamp(number).strftime("%Y-%m-%d %H:%M:%S")
        except (OverflowError, OSError, ValueError):
            pass
    return text


def _content_to_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts: List[str] = []
        for part in value:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict):
                text = part.get("text") or part.get("content")
                if isinstance(text, str):
                    parts.append(text)
        return "\n".join(p for p in parts if p)
    return ""


def _record_to_message(record: Any) -> Optional[ChatMessage]:
    if not isinstance(record, dict):
        return None
    lower = {str(k).lower(): v for k, v in record.items()}
    content = _content_to_text(_first_value(lower, _CONTENT_KEYS))
    if not content.strip():
        return None

    is_me_value = _first_value(lower, _ME_KEYS)
    sender = ""
    if is_me_value is not None:
        sender = "我" if _truthy(is_me_value) else "对方"
    else:
        raw_sender = _first_value(lower, _SENDER_KEYS)
        if raw_sender is not None and not isinstance(raw_sender, (dict, list)):
            sender = str(raw_sender).strip()
        role = lower.get("role")
        if not sender and isinstance(role, str):
            sender = role.strip()
    if not sender:
        sender = "未知"
    return _clean_message(sender, content, _coerce_time(_first_value(lower, _TIME_KEYS)))


def _find_records(data: Any) -> Optional[List[Any]]:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("messages", "data", "items", "records", "chat", "history"):
            value = data.get(key)
            if isinstance(value, list):
                return value
        if any(k in data for k in ("text", "content", "message", "msg", "body")):
            return [data]
    return None


def _parse_json(data: Any) -> ParseResult:
    records = _find_records(data)
    if records is None:
        raise ChatParseError("JSON 里没有找到消息列表（需要 messages / data / items，或顶层数组）。")
    messages = [m for m in (_record_to_message(record) for record in records) if m is not None]
    if not messages:
        raise ChatParseError("JSON 里没有找到包含 text/content 字段的非空消息。")
    senders = []
    seen = set()
    for message in messages:
        if message.sender not in seen:
            seen.add(message.sender)
            senders.append(message.sender)
    suggested: Optional[str] = None
    if isinstance(data, dict):
        raw_me = data.get("my_name") or data.get("me") or data.get("self_name")
        if isinstance(raw_me, str) and raw_me in seen:
            suggested = raw_me
    if suggested is None and "我" in seen:
        suggested = "我"
    return ParseResult(messages=messages, fmt="json", suggested_me=suggested)


_CSV_HEADER_HINTS = {
    "sender", "from", "speaker", "name", "nickname", "author", "username",
    "text", "content", "message", "msg", "body",
    "time", "timestamp", "date", "datetime", "createtime", "create_time", "created_at", "ts",
}

_CSV_HEADER_ALIASES = {
    "发送人": "sender", "发送者": "sender", "说话人": "sender", "昵称": "sender",
    "姓名": "sender", "发送方": "sender", "用户": "sender",
    "内容": "content", "消息": "content", "消息内容": "content", "文本": "content",
    "正文": "content",
    "时间": "time", "日期": "time", "发送时间": "time", "日期时间": "time", "时间戳": "time",
}


def _looks_like_csv(text: str) -> bool:
    first_line = next((line for line in text.splitlines() if line.strip()), "")
    if "," not in first_line and "\t" not in first_line:
        return False
    try:
        reader = csv.reader(io.StringIO(first_line))
        header = next(reader)
    except StopIteration:
        return False
    normalized = {_CSV_HEADER_ALIASES.get(cell.strip(), cell.strip().lower()) for cell in header}
    return bool(normalized & _CSV_HEADER_HINTS)


def _parse_csv(text: str) -> ParseResult:
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    messages: List[ChatMessage] = []
    for row in reader:
        if not row:
            continue
        normalized = {}
        for key, value in row.items():
            if key is None:
                continue
            name = str(key).strip()
            normalized[_CSV_HEADER_ALIASES.get(name, name.lower())] = value
        message = _record_to_message(normalized)
        if message is not None:
            messages.append(message)
    if not messages:
        raise ChatParseError("CSV/TSV 中没有识别到消息。表头至少需要 content/text 和一个说话人字段。")
    return ParseResult(messages=messages, fmt="csv")


def parse_chat_text(text: str, hint: Optional[str] = None) -> ParseResult:
    """Auto-detect JSON, CSV, JSONL or plain text.

    ``hint`` is one of ``json``, ``jsonl``, ``csv`` or ``text`` (usually from the
    file extension). Text hint only prefers the plain parser; a file that still
    begins with JSON is retried as JSON so extension mistakes remain harmless.
    """

    if text is None:
        raise ChatParseError("没有内容。")
    cleaned = text.replace("\ufeff", "")
    if not cleaned.strip():
        raise ChatParseError("聊天记录是空的。")

    hint = (hint or "").lower() or None
    if hint == "jsonl":
        rows: List[Any] = []
        for line in cleaned.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as error:
                raise ChatParseError(f"JSONL 第 {len(rows) + 1} 行不是合法 JSON：{error.msg}") from error
        return _parse_json(rows)

    if hint in ("json", None):
        prefix = cleaned.lstrip()
        if hint == "json" or prefix[:1] in "[{":
            try:
                return _parse_json(json.loads(cleaned))
            except json.JSONDecodeError as error:
                if hint == "json":
                    raise ChatParseError(f"JSON 格式错误：{error.msg}（第 {error.lineno} 行）") from error
            except ChatParseError:
                if hint == "json":
                    raise

    if hint in ("csv", None) and _looks_like_csv(cleaned):
        try:
            return _parse_csv(cleaned)
        except ChatParseError:
            if hint == "csv":
                raise

    return _parse_plain(cleaned)


def _decode_file(path: Path) -> str:
    raw = path.read_bytes()
    if len(raw) > 20 * 1024 * 1024:
        raise ChatParseError("聊天记录文件超过 20 MB，请先截取需要的部分。")
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16")
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def parse_chat_file(path: str | Path) -> ParseResult:
    file_path = Path(path)
    if not file_path.is_file():
        raise ChatParseError(f"找不到文件：{file_path}")
    suffix = file_path.suffix.lower()
    hint = {
        ".json": "json",
        ".jsonl": "jsonl",
        ".ndjson": "jsonl",
        ".csv": "csv",
        ".tsv": "csv",
        ".txt": "text",
        ".md": "text",
        ".log": "text",
    }.get(suffix)
    if hint == "text":
        text = _decode_file(file_path)
        stripped = text.lstrip("\ufeff \t\r\n")
        if stripped[:1] in "[{":
            try:
                return _parse_json(json.loads(text))
            except Exception:
                pass
        return _parse_plain(text)
    return parse_chat_text(_decode_file(file_path), hint=hint)


def sender_counts(messages: Iterable[ChatMessage]) -> List[Tuple[str, int]]:
    counts: dict[str, int] = {}
    for message in messages:
        counts[message.sender] = counts.get(message.sender, 0) + 1
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))
