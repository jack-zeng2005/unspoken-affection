"""Local settings for the desktop app (never chat content)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict

DEFAULTS: Dict[str, Any] = {
    "endpoint": "",
    "model": "",
    "api_key_protected": "",
    "my_name": "",
    "relationship": "unspecified",
    "limit": 30,
    "personal_style": "",
    "save_key": True,
    # Auto-mode choices.  These used to be written into the in-memory dict but
    # silently dropped by this whitelist on save, so the chat target, rect and
    # relationship context were lost every time the app was reopened.
    "auto_contact": "",
    "auto_target": "",
    "auto_rect": [],
    "auto_my_view": "",
    "auto_their_view": "",
    "auto_goal": "",
    "auto_skip_title": False,
    # Per-contact bidirectional positioning, keyed by the chat title read
    # from the screen.  Lets the user switch chats freely without mixing one
    # person's profile/positioning into another person's conversation.
    "auto_contexts": {},
}

SAVE_WARNING_TITLE = "设置暂未保存，可以继续"


def describe_save_failure(error: OSError) -> str:
    """Return a user-facing explanation for a read-only settings directory."""
    return (
        f"{error}\n\n"
        "本次更改已在当前窗口中生效，可以继续使用；关闭窗口后不会保留。\n"
        "若想下次仍记住，请关闭窗口后从 Windows 资源管理器双击 run.bat 启动，"
        "不要从受限终端或沙盒启动。"
    )


def data_dir() -> Path:
    override = os.environ.get("WUYAN_HOME")
    if override:
        return Path(override).expanduser()
    if os.name == "nt":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "Wuyan"


def config_path() -> Path:
    return data_dir() / "config.json"


def load_config() -> Dict[str, Any]:
    result = dict(DEFAULTS)
    path = config_path()
    if not path.is_file():
        return result
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return result
    if not isinstance(loaded, dict):
        return result
    for key in DEFAULTS:
        if key in loaded:
            result[key] = loaded[key]
    try:
        result["limit"] = max(1, min(100, int(result["limit"])))
    except (TypeError, ValueError):
        result["limit"] = 30
    if not isinstance(result.get("personal_style"), str):
        result["personal_style"] = ""
    return result


def save_config(config: Dict[str, Any]) -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {key: config.get(key, DEFAULTS[key]) for key in DEFAULTS}
    # Write atomically so a crash cannot leave a half-written settings file.
    temp = path.with_suffix(".tmp")
    try:
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, path)
    except OSError:
        # A failed write in a restricted launcher must not leave a temp file
        # behind.  Callers decide whether to continue with in-memory settings;
        # they still need the original exception to explain what happened.
        try:
            temp.unlink()
        except OSError:
            pass
        raise
