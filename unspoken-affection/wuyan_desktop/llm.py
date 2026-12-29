"""A tiny, dependency-free OpenAI-compatible Chat Completions client."""

from __future__ import annotations

import json
import re
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlsplit, urlunsplit

APP_USER_AGENT = "Wuyan/0.1"
MAX_RESPONSE_BYTES = 6 * 1024 * 1024

# Display names and base URLs match the provider list in the Android project.
# Users can type any other OpenAI-compatible endpoint in the custom field.
PROVIDER_PRESETS: List[tuple[str, str]] = [
    ("阿里云百炼", "https://dashscope.aliyuncs.com/compatible-mode/v1"),
    ("DeepSeek", "https://api.deepseek.com/v1"),
    ("OpenAI", "https://api.openai.com/v1"),
    ("豆包 · 火山方舟", "https://ark.cn-beijing.volces.com/api/v3"),
    ("Kimi · 月之暗面", "https://api.moonshot.cn/v1"),
    ("智谱 GLM", "https://open.bigmodel.cn/api/paas/v4"),
    ("小米 MiMo", "https://api.xiaomimimo.com/v1"),
    ("自定义", ""),
]

# Shown as examples only; the exact model IDs available depend on the user's
# cloud account/console.  They are not an account model list.
PROVIDER_MODEL_HINTS: Dict[str, str] = {
    "阿里云百炼": "百炼里不只有千问，也托管 DeepSeek 等模型。模型名填你控制台/模型授权列表里"
                  "那个完整模型 ID（可点名称旁的复制）；只填你的 API Key 有权限调用的模型。"
                  "例如 deepseek-v4.1-flash-1214、deepseek-v4-pro、qwen-plus 等；模型 Code 要原样复制，具体以控制台为准。",
    "DeepSeek": "例如 deepseek-chat（以 DeepSeek 控制台为准）。",
    "OpenAI": "例如 gpt-4o-mini / gpt-4.1 等（以账户可用模型为准）。",
    "Kimi · 月之暗面": "例如 moonshot-v1-8k / kimi-k2.5 等（以月之暗面控制台为准）。",
    "智谱 GLM": "例如 glm-4.5 / glm-4.6 等（以智谱控制台为准）。",
    "豆包 · 火山方舟": "填模型 ID 或 ep- 开头的推理接入点（以火山方舟控制台为准）。",
    "小米 MiMo": "以小米 MiMo 开放平台的模型名为准。",
}


class LLMError(RuntimeError):
    pass


@dataclass
class CompletionResult:
    content: str
    finish_reason: Optional[str]
    usage: Optional[Dict[str, Any]]
    elapsed: float


def _is_private_host(host: Optional[str]) -> bool:
    if not host:
        return False
    host = host.lower()
    return (
        host in {"localhost", "127.0.0.1", "::1"}
        or host.startswith("192.168.")
        or host.startswith("10.")
        or re.match(r"^172\.(1[6-9]|2[0-9]|3[01])\.", host) is not None
    )


def normalize_endpoint(raw: str) -> str:
    """Accept a base URL or a full chat-completions URL and return the full URL."""
    text = (raw or "").strip()
    if not text:
        raise LLMError("还没有填写模型接口地址。")
    if "://" not in text:
        text = "https://" + text
    parts = urlsplit(text)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise LLMError("接口地址需要是完整的 http(s) URL。")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise LLMError("接口地址不能包含账号密码、查询参数或 # 片段。")
    if parts.scheme == "http" and not _is_private_host(parts.hostname):
        raise LLMError("公网地址必须使用 HTTPS；本机或局域网地址才允许 HTTP。")
    path = parts.path.rstrip("/")
    if not path:
        path = "/v1/chat/completions"
    elif not path.endswith("/chat/completions"):
        path = path + "/chat/completions"
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def should_disable_thinking(endpoint: str, model: str) -> bool:
    """Bailian's DeepSeek V4 hybrids think by default; turn that off for replies."""
    host = (urlsplit(endpoint).hostname or "").lower()
    return host.endswith("aliyuncs.com") and "deepseek-v4" in (model or "").lower()


def _error_detail(raw: bytes) -> str:
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        text = raw.decode("utf-8", "replace").strip()
        return text[:500]
    if isinstance(data, dict):
        error = data.get("error")
        if isinstance(error, dict):
            message = error.get("message") or error.get("code") or error.get("type")
            if message:
                code = str(error.get("code") or "").strip()
                text = str(message)
                if code and code.lower() not in text.lower():
                    text = f"{code}: {text}"
                return text[:500]
        elif isinstance(error, str):
            return error[:500]
        detail = data.get("message") or data.get("detail")
        if isinstance(detail, str):
            return detail[:500]
    return ""


def _raise_for_api_error(payload: Any) -> None:
    if isinstance(payload, dict) and payload.get("error") not in (None, "", False):
        error = payload.get("error")
        if isinstance(error, dict):
            message = error.get("message") or error.get("code") or "模型接口返回错误"
        else:
            message = str(error)
        raise LLMError("模型接口返回错误：" + str(message)[:500])


class OpenAICompatibleClient:
    def __init__(self, endpoint: str, api_key: str, model: str, timeout: float = 120.0):
        self.endpoint = normalize_endpoint(endpoint)
        self.api_key = (api_key or "").strip()
        self.model = (model or "").strip()
        if not self.api_key:
            raise LLMError("还没有填写 API Key。")
        if not self.model:
            raise LLMError("还没有填写模型名。")
        self.timeout = timeout

    def _headers(self, stream: bool) -> Dict[str, str]:
        return {
            "Content-Type": "application/json; charset=utf-8",
            "Accept": "text/event-stream, application/json" if stream else "application/json",
            "Authorization": "Bearer " + self.api_key,
            "User-Agent": APP_USER_AGENT,
        }

    def complete(self, messages: List[Dict[str, str]], *, max_tokens: int = 1200,
                 temperature: float = 0.7, stream: bool = True,
                 progress: Optional[Callable[[str], None]] = None) -> CompletionResult:
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "max_tokens": int(max_tokens),
            "temperature": float(temperature),
            "stream": bool(stream),
        }
        if should_disable_thinking(self.endpoint, self.model):
            # Bailian's DeepSeek V4 hybrid models enable "thinking" by default.
            # For reply suggestions that would waste tokens (and a small
            # max_tokens can leave no final content at all), so ask the
            # service for the direct-answer mode via its documented parameter.
            payload["enable_thinking"] = False
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            self.endpoint, data=body, headers=self._headers(stream), method="POST",
        )
        started = time.monotonic()
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                content_type = (response.headers.get("Content-Type") or "").lower()
                if stream and "text/event-stream" in content_type:
                    content, finish_reason, usage = self._read_sse(response, progress)
                else:
                    content, finish_reason, usage = self._read_plain(response)
        except urllib.error.HTTPError as error:
            raw = b""
            try:
                raw = error.read(128 * 1024)
            except Exception:
                pass
            detail = _error_detail(raw)
            suffix = ("：" + detail) if detail else ""
            raise LLMError(f"接口返回 HTTP {error.code}{suffix}") from None
        except urllib.error.URLError as error:
            reason = getattr(error, "reason", error)
            if isinstance(reason, (socket.timeout, TimeoutError)):
                raise LLMError("连接模型接口超时，请检查网络或稍后重试。") from None
            raise LLMError(f"连接模型接口失败：{reason}") from None
        except (socket.timeout, TimeoutError):
            raise LLMError("模型接口响应超时，请检查网络或稍后重试。") from None
        except LLMError:
            raise
        except OSError as error:
            raise LLMError(f"网络请求失败：{error}") from None

        elapsed = time.monotonic() - started
        text = (content or "").strip()
        if not text:
            raise LLMError("模型返回了空内容，请重试或换一个模型。")
        if finish_reason == "length":
            raise LLMError("模型输出被截断（max_tokens 不够），请重试或换用输出更长的模型。")
        if finish_reason not in (None, "stop"):
            raise LLMError(f"模型没有正常结束（finish_reason={finish_reason}）。")
        return CompletionResult(content=text, finish_reason=finish_reason, usage=usage, elapsed=elapsed)

    def _read_plain(self, response) -> tuple[str, Optional[str], Optional[Dict[str, Any]]]:
        raw = response.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            raise LLMError("模型返回内容过大，已中止读取。")
        try:
            data = json.loads(raw.decode("utf-8", "replace"))
        except json.JSONDecodeError as error:
            raise LLMError("模型接口返回的不是合法 JSON。") from error
        _raise_for_api_error(data)
        choices = data.get("choices") if isinstance(data, dict) else None
        if not isinstance(choices, list) or not choices:
            raise LLMError("模型接口返回里没有 choices。")
        choice = choices[0] if isinstance(choices[0], dict) else {}
        message = choice.get("message") if isinstance(choice.get("message"), dict) else {}
        if message.get("refusal"):
            raise LLMError("模型拒绝了这次请求。")
        content = message.get("content")
        if not isinstance(content, str):
            content = ""
        return content, choice.get("finish_reason"), data.get("usage") if isinstance(data.get("usage"), dict) else None

    def _read_sse(self, response, progress: Optional[Callable[[str], None]]) -> tuple[str, Optional[str], Optional[Dict[str, Any]]]:
        content_parts: List[str] = []
        finish_reason: Optional[str] = None
        usage: Optional[Dict[str, Any]] = None
        done = False
        size = 0
        last_progress = 0

        for raw_line in response:
            size += len(raw_line)
            if size > MAX_RESPONSE_BYTES:
                raise LLMError("模型返回内容过大，已中止读取。")
            line = raw_line.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            data_text = line[5:].strip()
            if data_text == "[DONE]":
                done = True
                break
            if not data_text:
                continue
            try:
                data = json.loads(data_text)
            except json.JSONDecodeError:
                continue
            _raise_for_api_error(data)
            if isinstance(data.get("usage"), dict):
                usage = data["usage"]
            choices = data.get("choices")
            if not isinstance(choices, list) or not choices:
                continue
            choice = choices[0] if isinstance(choices[0], dict) else {}
            if choice.get("finish_reason") is not None:
                finish_reason = choice.get("finish_reason")
            delta = choice.get("delta")
            if not isinstance(delta, dict):
                delta = choice.get("message") if isinstance(choice.get("message"), dict) else {}
            if delta.get("refusal"):
                raise LLMError("模型拒绝了这次请求。")
            piece = delta.get("content")
            if isinstance(piece, str) and piece:
                content_parts.append(piece)
                total = sum(len(part) for part in content_parts)
                if progress is not None and total - last_progress >= 160:
                    last_progress = total
                    try:
                        progress("".join(content_parts))
                    except Exception:
                        pass
        if progress is not None and content_parts:
            try:
                progress("".join(content_parts))
            except Exception:
                pass
        if not content_parts:
            raise LLMError("流式响应中没有收到模型正文。")
        if finish_reason == "length":
            raise LLMError("模型输出被截断（max_tokens 不够），请重试或换用输出更长的模型。")
        if not done and finish_reason is None:
            raise LLMError("流式响应提前结束，未收到完整结果。")
        return "".join(content_parts), finish_reason, usage


def test_connection(endpoint: str, api_key: str, model: str, timeout: float = 45.0) -> str:
    client = OpenAICompatibleClient(endpoint, api_key, model, timeout=timeout)
    result = client.complete(
        [{"role": "user", "content": "请只回复两个大写字母：OK"}],
        max_tokens=64, temperature=0.0, stream=False,
    )
    return result.content.strip()[:120]


def estimate_usage_text(usage: Optional[Dict[str, Any]]) -> str:
    if not isinstance(usage, dict):
        return ""
    prompt = usage.get("prompt_tokens")
    completion = usage.get("completion_tokens")
    total = usage.get("total_tokens")
    if prompt is None and completion is None and total is None:
        return ""
    pieces = []
    if prompt is not None:
        pieces.append(f"输入 {prompt}")
    if completion is not None:
        pieces.append(f"输出 {completion}")
    if total is not None:
        pieces.append(f"合计 {total}")
    return " · token " + " / ".join(pieces)
