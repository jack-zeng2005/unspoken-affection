"""Tkinter desktop UI for 无言（Wuyan）."""

from __future__ import annotations

import json
import queue
import threading
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any, Dict, List, Optional

from . import __version__
from .chat_parser import (
    ChatMessage,
    ChatParseError,
    ParseResult,
    parse_chat_file,
    parse_chat_text,
    sender_counts,
)
from .config import SAVE_WARNING_TITLE, describe_save_failure, load_config, save_config
from . import knowledge, secret_store
from .llm import (
    LLMError,
    PROVIDER_MODEL_HINTS,
    PROVIDER_PRESETS,
    OpenAICompatibleClient,
    estimate_usage_text,
    normalize_endpoint,
    test_connection,
)
from .protocols import (
    RELATIONSHIPS,
    ReplyFormatError,
    build_evidence,
    build_reply_payload,
    build_topic_payload,
    display_relationship,
    get_relationship,
    parse_reply_content,
    parse_topic_content,
    reply_groups_as_text,
    reply_system_prompt,
)

BG = "#FAFAF6"
PANEL = "#FFFFFF"
INK = "#202C28"
GREEN = "#235A49"
GREEN_DARK = "#184234"
MIST = "#DFEDE5"
OAT = "#F0ECD9"
MUTED = "#68736E"
BORDER = "#D8DFD9"
WHITE = "#FFFFFF"
ERROR = "#9B2C2C"
WARN = "#8A5A00"
SELECT = "#CDE3D5"
UNSELECTED = "（未选择）"


class ScrollableFrame(tk.Frame):
    """A vertical-only scrollable frame."""

    def __init__(self, master: tk.Misc, background: str = BG, **kwargs: Any) -> None:
        super().__init__(master, bg=background, **kwargs)
        self._background = background
        self.canvas = tk.Canvas(self, bg=background, highlightthickness=0, bd=0)
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.scrollbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=background)
        self._window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", self._inner_configure)
        self.canvas.bind("<Configure>", self._canvas_configure)
        self.canvas.bind_all("<MouseWheel>", self._wheel, add="+")
        self.canvas.bind_all("<Button-4>", self._wheel, add="+")
        self.canvas.bind_all("<Button-5>", self._wheel, add="+")

    def _inner_configure(self, _event: Any) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _canvas_configure(self, event: Any) -> None:
        self.canvas.itemconfigure(self._window, width=event.width)

    def _wheel(self, event: Any) -> None:
        widget = self.canvas.winfo_containing(event.x_root, event.y_root)
        inside = False
        while widget is not None:
            if widget is self.canvas:
                inside = True
                break
            widget = getattr(widget, "master", None)
        if not inside:
            return
        if getattr(event, "num", None) == 4:
            amount = -1
        elif getattr(event, "num", None) == 5:
            amount = 1
        else:
            amount = int(-event.delta / 120)
        if amount:
            self.canvas.yview_scroll(amount, "units")

    def clear(self) -> None:
        for child in self.inner.winfo_children():
            child.destroy()
        self.canvas.yview_moveto(0)
        self.canvas.configure(scrollregion=(0, 0, 0, 0))

    def reset(self) -> None:
        self.clear()


class SettingsDialog(tk.Toplevel):
    """Model endpoint / API key settings dialog."""

    def __init__(self, parent: tk.Misc, config: Dict[str, Any], api_key: str) -> None:
        super().__init__(parent)
        self.title("回复模型设置")
        self.configure(bg=BG)
        self.resizable(False, False)
        self.config_source = dict(config)
        self.result: Optional[Dict[str, Any]] = None
        self._testing = False
        self._queue: "queue.Queue[tuple[str, str]]" = queue.Queue()
        self._font = "Microsoft YaHei UI"
        self._build(api_key)
        self.transient(parent)
        self.grab_set()
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.bind("<Escape>", lambda _e: self._cancel())
        self.update_idletasks()
        try:
            x = parent.winfo_rootx() + max(20, (parent.winfo_width() - self.winfo_width()) // 2)
            y = parent.winfo_rooty() + max(20, (parent.winfo_height() - self.winfo_height()) // 2)
            self.geometry("+%d+%d" % (x, y))
        except tk.TclError:
            pass
        self._poll_test()

    def _build(self, api_key: str) -> None:
        wrap = tk.Frame(self, bg=BG, padx=24, pady=18)
        wrap.pack(fill="both", expand=True)
        tk.Label(wrap, text="回复模型设置", font=(self._font, 17, "bold"),
                 bg=BG, fg=GREEN).pack(anchor="w")
        tk.Label(wrap, text="支持阿里云百炼等 OpenAI 兼容接口。设置只保存在本机。回复会保留你的说话习惯，并按更高情商优化表达。",
                 bg=BG, fg=MUTED, font=(self._font, 9)).pack(anchor="w", pady=(2, 12))
        tk.Label(wrap, text="接口地址 = 服务商 API 的 Base URL；模型名 = 模型 ID（例如百炼里的 DeepSeek 模型 ID）。"
                            "两者都不是 API Key，也不是控制台网页地址。"
                            "阿里云百炼的 ws-… 专属地址只接受该业务空间的 Key；报 403 时改用通用地址 "
                            "https://dashscope.aliyuncs.com/compatible-mode/v1。",
                 bg=BG, fg=MUTED, font=(self._font, 9), justify="left",
                 wraplength=560).pack(anchor="w", pady=(0, 10))

        form = tk.Frame(wrap, bg=BG)
        form.pack(fill="x")
        form.grid_columnconfigure(1, weight=1)

        def label(row: int, text: str) -> None:
            tk.Label(form, text=text, bg=BG, fg=INK, font=(self._font, 10)).grid(
                row=row, column=0, sticky="w", padx=(0, 10), pady=(0, 9))

        label(0, "供应商")
        endpoint = str(self.config_source.get("endpoint", ""))
        preset_name = "自定义"
        for name, url in PROVIDER_PRESETS:
            if url and endpoint and (endpoint.rstrip("/") == url.rstrip("/") or
                                     endpoint.startswith(url.rstrip("/") + "/chat/completions")):
                preset_name = name
                break
        if (preset_name == "自定义" and "aliyuncs.com" in endpoint.lower()
                and "compatible-mode" in endpoint.lower()):
            # Bailian gives each workspace its own ws-… Base URL. Treat it as
            # the same provider preset instead of calling it 自定义.
            preset_name = "阿里云百炼"
        self.preset_var = tk.StringVar(value=preset_name)
        preset_combo = ttk.Combobox(form, textvariable=self.preset_var, state="readonly",
                                    values=[name for name, _ in PROVIDER_PRESETS],
                                    width=36, font=(self._font, 10))
        preset_combo.grid(row=0, column=1, sticky="ew", pady=(0, 9))
        preset_combo.bind("<<ComboboxSelected>>", self._preset_changed)

        label(1, "接口地址（Base URL）")
        self.endpoint_var = tk.StringVar(value=endpoint)
        tk.Entry(form, textvariable=self.endpoint_var, font=("Consolas", 10),
                 relief="solid", bd=1, highlightthickness=0).grid(
            row=1, column=1, sticky="ew", pady=(0, 9))

        label(2, "模型名（模型 ID）")
        self.model_var = tk.StringVar(value=str(self.config_source.get("model", "")))
        tk.Entry(form, textvariable=self.model_var, font=("Consolas", 10),
                 relief="solid", bd=1, highlightthickness=0).grid(
            row=2, column=1, sticky="ew", pady=(0, 9))

        label(3, "API Key")
        key_row = tk.Frame(form, bg=BG)
        key_row.grid(row=3, column=1, sticky="ew", pady=(0, 3))
        key_row.grid_columnconfigure(0, weight=1)
        self.key_var = tk.StringVar(value=api_key or "")
        self.key_entry = tk.Entry(key_row, textvariable=self.key_var, show="•",
                                  font=("Consolas", 10), relief="solid", bd=1,
                                  highlightthickness=0)
        self.key_entry.grid(row=0, column=0, sticky="ew")
        self.show_key_var = tk.BooleanVar(value=False)
        tk.Checkbutton(key_row, text="显示", variable=self.show_key_var,
                       command=self._toggle_key, bg=BG, activebackground=BG,
                       selectcolor=BG, font=(self._font, 9)).grid(
            row=0, column=1, padx=(8, 0))

        self.save_key_var = tk.BooleanVar(value=bool(self.config_source.get("save_key", True)))
        tk.Checkbutton(form, text="在本机保存 API Key（Windows DPAPI 加密，不写明文）",
                       variable=self.save_key_var, bg=BG, activebackground=BG,
                       selectcolor=BG, font=(self._font, 9), fg=MUTED).grid(
            row=4, column=1, sticky="w", pady=(0, 10))

        label(5, "我的说话习惯")
        self.style_text = tk.Text(form, height=4, width=50, wrap="word",
                                  font=(self._font, 10), bg=WHITE, fg=INK,
                                  relief="solid", bd=1, highlightthickness=0)
        self.style_text.grid(row=5, column=1, sticky="ew", pady=(0, 4))
        self.style_text.insert("1.0", str(self.config_source.get("personal_style", "")))
        tk.Label(form, text="可选（≤2000 字）。如：我说话短、少用感叹号、习惯用“嗯/行”。",
                 bg=BG, fg=MUTED, font=(self._font, 9)).grid(
            row=6, column=1, sticky="w", pady=(0, 8))

        self.model_hint_var = tk.StringVar(value="")
        tk.Label(wrap, textvariable=self.model_hint_var, bg=BG, fg="#235A49",
                 font=(self._font, 9), justify="left", anchor="w",
                 wraplength=560).pack(fill="x", pady=(0, 4))
        self._update_model_hint()
        tk.Label(wrap, text="生成时会把你选中的聊天片段、提示词和当前草稿发到上面的模型接口。"
                            "本程序没有作者服务器，也不会上传到其他地址。",
                 bg=BG, fg=MUTED, font=(self._font, 9), justify="left",
                 wraplength=560).pack(anchor="w", pady=(6, 4))
        self.test_status = tk.Label(wrap, text="", bg=BG, fg=MUTED,
                                    font=(self._font, 9), justify="left",
                                    wraplength=560, anchor="w")
        self.test_status.pack(anchor="w", fill="x", pady=(0, 8))

        buttons = tk.Frame(wrap, bg=BG)
        buttons.pack(fill="x", pady=(4, 0))
        self.test_btn = ttk.Button(buttons, text="测试连接", command=self._start_test)
        self.test_btn.pack(side="left")
        tk.Button(buttons, text="取消", command=self._cancel, bg=BG, fg=INK,
                  activebackground=MIST, relief="flat", padx=10, pady=4,
                  font=(self._font, 10)).pack(side="right")
        self.save_btn = ttk.Button(buttons, text="保存设置", style="Accent.TButton",
                                   command=self._save)
        self.save_btn.pack(side="right", padx=(0, 8))
        self.bind("<Return>", lambda _e: self._save())

    def _preset_changed(self, _event: Any = None) -> None:
        selected = self.preset_var.get()
        current_endpoint = self.endpoint_var.get().strip().lower()
        for name, url in PROVIDER_PRESETS:
            if name == selected and url:
                # Keep a workspace-specific Bailian Base URL (ws-…maas.aliyuncs.com)
                # when re-selecting the Alibaba preset. Overwriting it with the
                # generic dashscope URL is a common cause of 403 errors.
                if not (name == "阿里云百炼" and "aliyuncs.com" in current_endpoint
                        and "compatible-mode" in current_endpoint):
                    self.endpoint_var.set(url)
                break
        self._update_model_hint()

    def _update_model_hint(self) -> None:
        name = self.preset_var.get()
        hint = PROVIDER_MODEL_HINTS.get(name, "")
        if not hint:
            hint = "模型名填服务商 API 里的模型 ID（不是 API Key）。接口地址填它对应的 Base URL。"
        self.model_hint_var.set(hint)

    def _toggle_key(self) -> None:
        self.key_entry.configure(show="" if self.show_key_var.get() else "•")

    def _current(self) -> tuple[str, str, str, str, bool]:
        return (
            self.endpoint_var.get().strip(),
            self.model_var.get().strip(),
            self.key_var.get().strip(),
            self.style_text.get("1.0", "end-1c").strip(),
            bool(self.save_key_var.get()),
        )

    def _validate(self) -> Optional[tuple[str, str, str, str, bool]]:
        endpoint, model, key, style, save_key = self._current()
        if not endpoint:
            messagebox.showinfo("缺少接口地址", "请填写模型接口地址。", parent=self)
            return None
        try:
            endpoint = normalize_endpoint(endpoint)
        except LLMError as error:
            messagebox.showerror("接口地址不对", str(error), parent=self)
            return None
        if not model:
            messagebox.showinfo("缺少模型名", "请填写模型名。", parent=self)
            return None
        if not key:
            messagebox.showinfo("缺少 API Key", "请填写 API Key。", parent=self)
            return None
        if len(style) > 2000:
            messagebox.showerror("文字太长", "我的说话习惯请控制在 2000 字以内。", parent=self)
            return None
        return endpoint, model, key, style, save_key

    def _save(self) -> None:
        if self._testing:
            return
        values = self._validate()
        if values is None:
            return
        endpoint, model, key, style, save_key = values
        token = ""
        if save_key:
            token = secret_store.protect(key) or ""
            if not token:
                messagebox.showerror(
                    "无法保存 API Key",
                    "系统加密保存失败。请取消勾选“在本机保存 API Key”后只保存地址和模型；"
                    "API Key 本次仍会保留在内存里。",
                    parent=self,
                )
                return
        updated = dict(self.config_source)
        updated.update({
            "endpoint": endpoint,
            "model": model,
            "api_key_protected": token,
            "save_key": save_key,
            "personal_style": style,
        })
        persisted = True
        try:
            save_config(updated)
        except OSError as error:
            # A restricted launcher may make %APPDATA%\Wuyan read-only.  Keep
            # the new settings for this session instead of trapping the user
            # in the settings dialog, and explain how to make them persist.
            persisted = False
            messagebox.showwarning(
                SAVE_WARNING_TITLE, describe_save_failure(error), parent=self
            )
        self.result = {"config": updated, "api_key": key, "persisted": persisted}
        self.destroy()

    def _cancel(self) -> None:
        self.result = None
        self.destroy()

    def _start_test(self) -> None:
        if self._testing:
            return
        values = self._validate()
        if values is None:
            return
        endpoint, model, key, _style, _save_key = values
        self._testing = True
        self.test_btn.state(["disabled"])
        self.save_btn.state(["disabled"])
        self.test_status.configure(text="正在测试连接（会发一条很短的消息，消耗少量额度）…", fg=MUTED)

        def worker() -> None:
            try:
                reply = test_connection(endpoint, key, model, timeout=45.0)
                self._queue.put(("ok", reply))
            except Exception as error:  # LLMError or unexpected SDK error
                self._queue.put(("error", str(error)))

        threading.Thread(target=worker, daemon=True).start()

    def _poll_test(self) -> None:
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        try:
            kind, value = self._queue.get_nowait()
        except queue.Empty:
            self.after(100, self._poll_test)
            return
        self._testing = False
        self.test_btn.state(["!disabled"])
        self.save_btn.state(["!disabled"])
        if kind == "ok":
            short = value.replace("\n", " ").strip()[:60]
            self.test_status.configure(text=f"连接成功，模型回复：{short}", fg=GREEN)
        else:
            message = f"连接失败：{value}"
            lower = str(value).lower()
            if "workspace endpoint access denied" in lower or "endpoint.accessdenied" in lower:
                message += (
                    "\n排查：如果你填的是 ws-… 专属地址，它只接受所属业务空间的 Key。"
                    "请改用百炼通用地址 https://dashscope.aliyuncs.com/compatible-mode/v1 再试"
                    "（官方文档写明通用 DashScope 域名支持跨业务空间 Key）。"
                    "如果已经是通用地址，请确认模型名可用，或换另一个 DeepSeek 模型。"
                )
            elif "workspace.accessdenied" in lower or "model.accessdenied" in lower:
                message += (
                    "\n这个 Key 没有该工作空间/模型的权限。请到百炼 API-KEY 管理的「编辑」里检查授权模型，"
                    "或用主账号的 Key。"
                )
            self.test_status.configure(text=message, fg=ERROR)
        # Keep polling: after the first result the user may press "测试连接"
        # again.  Previously this loop stopped here, so a second attempt stayed
        # "testing" forever with disabled buttons.
        try:
            self.after(100, self._poll_test)
        except tk.TclError:
            pass


class WuyanApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("无言")
        self.root.configure(bg=BG)
        self.root.geometry("1360x880")
        self.root.minsize(1100, 760)
        self._font = self._pick_font()
        self._configure_styles()
        self.cfg = load_config()
        self.auto_only = False
        self.api_key = self._load_api_key()
        self.messages: List[ChatMessage] = []
        self.senders: List[str] = []
        self.target_index: Optional[int] = None
        self._target_manual = False
        self._expected_select_index: Optional[int] = None
        self._busy = False
        self._busy_kind = ""
        self._queue: "queue.Queue[tuple]" = queue.Queue()
        self.last_reply: Optional[Dict[str, Any]] = None
        self.last_reply_serial = -1
        self.last_topics: List[Dict[str, Any]] = []
        self.last_topics_serial = -1
        self._parse_serial = 0
        self._source_name = ""
        self._build_ui()
        self._refresh_model_label()
        self._update_records_summary()
        self._update_target_label()
        self._show_placeholder()
        self._poll_queue()
        self.root.bind("<Control-o>", lambda _e: self.open_file())
        self.root.bind("<Control-v>", self._ctrl_v)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _pick_font(self) -> str:
        try:
            families = set(tkfont.families(self.root))
            for candidate in ("Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "Segoe UI"):
                if candidate in families:
                    return candidate
        except tk.TclError:
            pass
        return "TkDefaultFont"

    def _configure_styles(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        font = self._font
        style.configure(".", background=BG, foreground=INK, font=(font, 10))
        style.configure("TLabel", background=BG, foreground=INK, font=(font, 10))
        style.configure("Muted.TLabel", foreground=MUTED, background=BG, font=(font, 9))
        style.configure("H1.TLabel", foreground=GREEN, background=BG, font=(font, 24, "bold"))
        style.configure("H2.TLabel", foreground=INK, background=BG, font=(font, 12, "bold"))
        style.configure("Accent.TButton", background=GREEN, foreground="white",
                        padding=(15, 8), borderwidth=0, font=(font, 10, "bold"))
        style.map("Accent.TButton",
                  background=[("disabled", "#9CB3A8"), ("active", GREEN_DARK)],
                  foreground=[("disabled", "#F4F6F3")])
        style.configure("TButton", padding=(10, 6), font=(font, 10))
        style.map("TButton", background=[("active", MIST)])
        style.configure("Ghost.TButton", padding=(10, 5), font=(font, 10))
        style.configure("Soft.TButton", background="#FFFFFF", foreground=GREEN,
                        bordercolor=BORDER, padding=(12, 7), font=(font, 10))
        style.map("Soft.TButton",
                  background=[("active", MIST), ("pressed", "#CFE3D8")],
                  foreground=[("disabled", "#9BA8A0")])
        style.configure("Danger.TButton", background="#FBEFEF", foreground="#9B2C2C",
                        bordercolor="#EAD3D3", padding=(12, 7), font=(font, 10))
        style.map("Danger.TButton",
                  background=[("active", "#F3DADA"), ("pressed", "#EBCACA")],
                  foreground=[("disabled", "#B9A3A3")])
        style.configure("Treeview", background=WHITE, fieldbackground=WHITE, foreground=INK,
                        rowheight=30, font=(font, 10), borderwidth=0)
        style.configure("Treeview.Heading", background="#E8EEE9", foreground=INK,
                        font=(font, 10, "bold"), relief="flat", padding=(6, 6))
        style.map("Treeview", background=[("selected", SELECT)], foreground=[("selected", INK)])
        style.configure("TLabelframe", background=BG, bordercolor=BORDER)
        style.configure("TLabelframe.Label", background=BG, foreground=GREEN, font=(font, 10, "bold"))
        style.configure("TCombobox", padding=(3, 3), font=(font, 10))
        style.configure("Vertical.TScrollbar", background="#E4E9E5")

    def _load_api_key(self) -> str:
        token = str(self.cfg.get("api_key_protected") or "")
        if not token:
            return ""
        value = secret_store.unprotect(token)
        return value or ""

    # ---------- layout ----------

    def _build_ui(self) -> None:
        font = self._font
        header = tk.Frame(self.root, bg=BG)
        header.pack(fill="x", padx=26, pady=(18, 2))

        title_block = tk.Frame(header, bg=BG)
        title_block.pack(side="left")
        tk.Label(title_block, text="无言", font=(font, 24, "bold"),
                 bg=BG, fg=GREEN).pack(anchor="w")
        tk.Label(title_block, text="本地文字聊天记录 → 回复建议 · 不自动发送",
                 font=(font, 10), bg=BG, fg=MUTED).pack(anchor="w", pady=(1, 0))

        right_block = tk.Frame(header, bg=BG)
        right_block.pack(side="right", anchor="e")
        self.model_label = tk.Label(right_block, text="", bg=BG, fg=MUTED,
                                    font=(font, 9), anchor="e")
        self.model_label.pack(side="left", padx=(0, 10))
        self.settings_btn = ttk.Button(right_block, text="设置", style="Ghost.TButton",
                                       command=self.open_settings)
        self.settings_btn.pack(side="left")

        rule = tk.Frame(self.root, bg=BORDER, height=1)
        rule.pack(fill="x", padx=26, pady=(8, 0))

        toolbar = tk.Frame(self.root, bg=BG)
        toolbar.pack(fill="x", padx=26, pady=(10, 4))
        self.open_btn = ttk.Button(toolbar, text="打开聊天记录…", command=self.open_file)
        self.open_btn.pack(side="left")
        self.paste_btn = ttk.Button(toolbar, text="粘贴聊天记录…", command=self.open_paste_dialog)
        self.paste_btn.pack(side="left", padx=(8, 0))
        self.clear_btn = ttk.Button(toolbar, text="清空", command=self.clear_history)
        self.clear_btn.pack(side="left", padx=(8, 0))
        self.auto_btn = ttk.Button(toolbar, text="自动模式（读屏）…", style="Accent.TButton",
                                   command=self.open_auto_mode)
        self.auto_btn.pack(side="left", padx=(8, 0))
        self.source_label = tk.Label(toolbar, text="未载入聊天记录", bg=BG, fg=MUTED,
                                     font=(font, 9))
        self.source_label.pack(side="right")

        paned = ttk.Panedwindow(self.root, orient="horizontal")
        paned.pack(fill="both", expand=True, padx=22, pady=(4, 0))

        left = tk.Frame(paned, bg=BG)
        right = tk.Frame(paned, bg=BG)
        paned.add(left, weight=10)
        paned.add(right, weight=10)

        left_head = tk.Frame(left, bg=BG)
        left_head.pack(fill="x", padx=4)
        tk.Label(left_head, text="聊天记录", font=(font, 12, "bold"),
                 bg=BG, fg=INK).pack(side="left")
        self.records_label = tk.Label(left_head, text="0 条", bg=BG, fg=MUTED,
                                      font=(font, 9))
        self.records_label.pack(side="left", padx=(10, 0))
        tk.Label(left_head, text="点选一条消息可改回复目标", bg=BG, fg=MUTED,
                 font=(font, 9)).pack(side="right")

        tree_wrap = tk.Frame(left, bg=WHITE, highlightthickness=1,
                             highlightbackground=BORDER)
        tree_wrap.pack(fill="both", expand=True, padx=4, pady=(7, 7))
        self.tree = ttk.Treeview(tree_wrap, columns=("time", "who", "text"),
                                 show="headings", selectmode="browse")
        self.tree.heading("time", text="时间")
        self.tree.heading("who", text="说话人")
        self.tree.heading("text", text="内容")
        self.tree.column("time", width=145, minwidth=110, stretch=False, anchor="w")
        self.tree.column("who", width=80, minwidth=70, stretch=False, anchor="w")
        self.tree.column("text", width=400, minwidth=220, stretch=True, anchor="w")
        scroll = ttk.Scrollbar(tree_wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)

        me_row = tk.Frame(left, bg=BG)
        me_row.pack(fill="x", padx=4, pady=(0, 2))
        tk.Label(me_row, text="我是：", bg=BG, fg=INK, font=(font, 10)).pack(side="left")
        self.me_var = tk.StringVar(value=UNSELECTED)
        self.me_combo = ttk.Combobox(me_row, textvariable=self.me_var, state="readonly",
                                     values=[UNSELECTED], width=16, font=(font, 10))
        self.me_combo.pack(side="left")
        self.me_combo.bind("<<ComboboxSelected>>", self._on_me_changed)
        self.me_hint = tk.Label(me_row, text="选择聊天记录里你的昵称，用来了解你的说话习惯",
                                bg=BG, fg=MUTED, font=(font, 9))
        self.me_hint.pack(side="left", padx=(10, 0))

        target_row = tk.Frame(left, bg=BG)
        target_row.pack(fill="x", padx=4, pady=(4, 0))
        self.target_label = tk.Label(target_row, text="回复目标：—", bg=BG, fg=MUTED,
                                     font=(font, 9), anchor="w", justify="left")
        self.target_label.pack(side="left", fill="x", expand=True)
        self.last_incoming_btn = ttk.Button(target_row, text="最后一条对方消息",
                                            style="Ghost.TButton",
                                            command=self.select_last_incoming)
        self.last_incoming_btn.pack(side="right")

        self._build_right_panel(right)

        footer = tk.Label(self.root, text="隐私：只读取你导入的文字；生成时会把选中的上下文和提示词发到你设置的模型接口。"
                                          "不会读取微信数据库，不会自动发送消息。",
                          bg=BG, fg=MUTED, font=(font, 9), anchor="w")
        footer.pack(fill="x", padx=26, pady=(5, 10))

    def _build_right_panel(self, parent: tk.Frame) -> None:
        font = self._font
        head = tk.Frame(parent, bg=BG)
        head.pack(fill="x", padx=4)
        tk.Label(head, text="生成建议", font=(font, 12, "bold"),
                 bg=BG, fg=INK).pack(side="left")
        tk.Label(head, text="不会发送", bg=MIST, fg=GREEN,
                 font=(font, 9), padx=7, pady=1).pack(side="left", padx=(8, 0))

        form = tk.Frame(parent, bg=BG)
        form.pack(fill="x", padx=4, pady=(8, 0))
        form.grid_columnconfigure(1, weight=1)

        tk.Label(form, text="对方身份", bg=BG, fg=INK,
                 font=(font, 10)).grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.relationship_var = tk.StringVar()
        rel_values = [r.label for r in RELATIONSHIPS]
        current_rel = get_relationship(str(self.cfg.get("relationship", "unspecified")))
        self.relationship_var.set(current_rel.label)
        self.rel_combo = ttk.Combobox(form, textvariable=self.relationship_var,
                                      values=rel_values, state="readonly",
                                      width=15, font=(font, 10))
        self.rel_combo.grid(row=0, column=1, sticky="w")
        self.rel_combo.bind("<<ComboboxSelected>>", self._on_choice_changed)
        tk.Label(form, text="参考最近", bg=BG, fg=INK,
                 font=(font, 10)).grid(row=0, column=2, sticky="w", padx=(14, 6))
        self.limit_var = tk.StringVar(value=str(self.cfg.get("limit", 30)))
        self.limit_combo = ttk.Combobox(form, textvariable=self.limit_var,
                                        values=["10", "30", "50", "100"],
                                        state="normal", width=5, font=(font, 10))
        self.limit_combo.grid(row=0, column=3, sticky="w")
        self.limit_combo.bind("<FocusOut>", self._on_choice_changed)
        self.limit_combo.bind("<Return>", self._on_choice_changed)
        tk.Label(form, text="条", bg=BG, fg=MUTED,
                 font=(font, 9)).grid(row=0, column=4, sticky="w", padx=(4, 0))

        tk.Label(form, text="自定义身份", bg=BG, fg=MUTED,
                 font=(font, 9)).grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.custom_role_var = tk.StringVar(value="")
        tk.Entry(form, textvariable=self.custom_role_var, font=(font, 10),
                 relief="solid", bd=1, highlightthickness=0,
                 fg=INK, bg=WHITE).grid(row=1, column=1, columnspan=4,
                                        sticky="ew", pady=(6, 0))

        tk.Label(form, text="当前草稿", bg=BG, fg=INK,
                 font=(font, 10)).grid(row=2, column=0, sticky="w", pady=(8, 0))
        self.draft_var = tk.StringVar()
        tk.Entry(form, textvariable=self.draft_var, font=(font, 10),
                 relief="solid", bd=1, highlightthickness=0,
                 bg=WHITE, fg=INK).grid(row=2, column=1, columnspan=4,
                                        sticky="ew", pady=(8, 0))

        tk.Label(form, text="补充要求", bg=BG, fg=INK,
                 font=(font, 10)).grid(row=3, column=0, sticky="nw", pady=(8, 0))
        self.direction_text = tk.Text(form, height=3, width=40, wrap="word",
                                      font=(font, 10), bg=WHITE, fg=INK,
                                      relief="solid", bd=1, highlightthickness=0)
        self.direction_text.grid(row=3, column=1, columnspan=4, sticky="ew", pady=(8, 0))
        tk.Label(form, text="如：想委婉拒绝、别太正式；也可补充双方关系或近况。",
                 bg=BG, fg=MUTED, font=(font, 9)).grid(
            row=4, column=1, columnspan=4, sticky="w", pady=(2, 0))

        actions = tk.Frame(parent, bg=BG)
        actions.pack(fill="x", padx=4, pady=(10, 0))
        self.generate_btn = ttk.Button(actions, text="生成回复", style="Accent.TButton",
                                       command=lambda: self.generate("reply"))
        self.generate_btn.pack(side="left")
        self.topic_btn = ttk.Button(actions, text="找话题", command=lambda: self.generate("topic"))
        self.topic_btn.pack(side="left", padx=(8, 0))
        self.status_var = tk.StringVar(value="")
        self.status_label = tk.Label(parent, textvariable=self.status_var, bg=BG,
                                     fg=MUTED, font=(font, 9), justify="left",
                                     anchor="w", wraplength=500)
        self.status_label.pack(fill="x", padx=4, pady=(6, 2))

        result_head = tk.Frame(parent, bg=BG)
        result_head.pack(fill="x", padx=4, pady=(2, 0))
        tk.Label(result_head, text="候选结果", bg=BG, fg=INK,
                 font=(font, 10, "bold")).pack(side="left")
        tk.Label(result_head, text="复制后请到微信里自行粘贴、编辑、发送",
                 bg=BG, fg=MUTED, font=(font, 9)).pack(side="left", padx=(8, 0))
        self.results = ScrollableFrame(parent, background=BG)
        self.results.pack(fill="both", expand=True, padx=4, pady=(4, 4))

    # ---------- state and helpers ----------

    def _me_name(self) -> str:
        value = self.me_var.get()
        return "" if value == UNSELECTED else value

    def _save_choice(self) -> None:
        self.cfg["my_name"] = self._me_name()
        self.cfg["relationship"] = self._relationship_id()
        try:
            self.cfg["limit"] = int(self.limit_var.get())
        except (TypeError, ValueError):
            pass
        try:
            save_config(self.cfg)
        except OSError:
            pass

    def _relationship_id(self) -> str:
        custom = self.custom_role_var.get().strip()
        if custom:
            return "other"
        label = self.relationship_var.get()
        for relationship in RELATIONSHIPS:
            if relationship.label == label:
                return relationship.id
        return "unspecified"

    def _refresh_model_label(self) -> None:
        model = str(self.cfg.get("model", "")).strip()
        endpoint = str(self.cfg.get("endpoint", "")).strip()
        if model and endpoint and self.api_key:
            self.model_label.configure(text=f"模型：{model}", fg=GREEN)
        elif model:
            self.model_label.configure(text=f"模型：{model}（缺少 Key 或地址）", fg=ERROR)
        else:
            self.model_label.configure(text="模型：未配置", fg=MUTED)

    def _on_choice_changed(self, _event: Any = None) -> None:
        self._save_choice()

    def _update_records_summary(self) -> None:
        total = len(self.messages)
        if total == 0:
            self.records_label.configure(text="0 条")
            return
        me = self._me_name()
        if me:
            mine = sum(1 for message in self.messages if message.sender == me)
            other = total - mine
            self.records_label.configure(text=f"共 {total} 条 · 我 {mine} · 其他 {other}")
        else:
            self.records_label.configure(text=f"共 {total} 条 · 还没指定哪一方是你")

    def _update_target_label(self) -> None:
        if not self.messages:
            self.target_label.configure(text="回复目标：—")
            return
        if self.target_index is None or not (0 <= self.target_index < len(self.messages)):
            self.target_label.configure(text="回复目标：按最新一条")
            return
        message = self.messages[self.target_index]
        me = self._me_name()
        who = "我" if me and message.sender == me else message.sender
        summary = " ".join(message.text.split())
        if len(summary) > 46:
            summary = summary[:45] + "…"
        suffix = "（你自己）" if me and message.sender == me else ""
        self.target_label.configure(text=f"回复目标：第 {self.target_index + 1} 条 · {who}{suffix}：{summary}")

    def _on_me_changed(self, _event: Any = None) -> None:
        self._save_choice()
        self._update_records_summary()
        if not self._target_manual:
            self._select_target(self._default_target_index(), manual=False)
        else:
            self._update_target_label()

    def _default_target_index(self) -> Optional[int]:
        if not self.messages:
            return None
        me = self._me_name()
        if me:
            for index in range(len(self.messages) - 1, -1, -1):
                if self.messages[index].sender != me:
                    return index
        return len(self.messages) - 1

    def select_last_incoming(self) -> None:
        if self._busy or not self.messages:
            return
        index = self._default_target_index()
        if index is not None:
            self._select_target(index, manual=True)

    def _select_target(self, index: Optional[int], *, manual: bool) -> None:
        if index is None or not (0 <= index < len(self.messages)):
            self.target_index = None
            self._update_target_label()
            return
        self.target_index = index
        self._target_manual = manual
        self._expected_select_index = index
        try:
            self.tree.selection_set(str(index))
            self.tree.see(str(index))
        except tk.TclError:
            self._expected_select_index = None
        self._update_target_label()

    def _on_tree_select(self, _event: Any = None) -> None:
        selection = self.tree.selection()
        if not selection:
            return
        try:
            index = int(selection[0])
        except ValueError:
            return
        if self._expected_select_index is not None and index == self._expected_select_index:
            self._expected_select_index = None
            self._update_target_label()
            return
        self._expected_select_index = None
        self.target_index = index
        self._target_manual = True
        self._update_target_label()

    def _set_busy(self, busy: bool, kind: str = "") -> None:
        self._busy = busy
        self._busy_kind = kind if busy else ""
        state = ["disabled"] if busy else ["!disabled"]
        for button in (
            self.generate_btn, self.topic_btn, self.open_btn, self.paste_btn,
            self.clear_btn, self.settings_btn, self.last_incoming_btn, self.auto_btn,
        ):
            button.state(state)
        self.me_combo.configure(state="disabled" if busy else "readonly")
        self.rel_combo.configure(state="disabled" if busy else "readonly")
        self.limit_combo.configure(state="disabled" if busy else "normal")
        self.tree.state(["disabled"] if busy else ["!disabled"])

    def _copy(self, text: str, label: str = "已复制") -> None:
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.root.update_idletasks()
            self.status_label.configure(fg=GREEN)
            self.status_var.set(f"{label}，可以到微信里粘贴了。")
        except tk.TclError as error:
            self.status_label.configure(fg=ERROR)
            self.status_var.set(f"复制失败：{error}")

    # ---------- import / parse ----------

    def _ctrl_v(self, _event: Any) -> str:
        # Ctrl+V on the empty main window opens the paste dialog. Inside Entry/Text
        # widgets normal paste should still happen; Tk fires the widget binding first.
        try:
            focused = self.root.focus_get()
        except KeyError:
            focused = None
        if isinstance(focused, (tk.Entry, tk.Text, ttk.Entry, ttk.Combobox)):
            return ""
        self.open_paste_dialog()
        return "break"

    def open_file(self) -> None:
        if self._busy:
            return
        path = filedialog.askopenfilename(
            title="选择聊天记录",
            filetypes=[
                ("聊天记录", "*.txt *.md *.json *.jsonl *.csv *.tsv *.log"),
                ("文本文件", "*.txt *.md *.log"),
                ("JSON", "*.json *.jsonl"),
                ("CSV", "*.csv *.tsv"),
                ("所有文件", "*.*"),
            ],
        )
        if not path:
            return
        try:
            result = parse_chat_file(path)
        except (ChatParseError, OSError, UnicodeError) as error:
            messagebox.showerror("读取失败", str(error))
            return
        self._apply_parse(result, Path(path).name, Path(path))

    def open_paste_dialog(self) -> None:
        if self._busy:
            return
        dialog = tk.Toplevel(self.root)
        dialog.title("粘贴文字版聊天记录")
        dialog.configure(bg=BG)
        dialog.geometry("800x640")
        dialog.transient(self.root)
        dialog.grab_set()
        font = self._font

        wrap = tk.Frame(dialog, bg=BG, padx=18, pady=14)
        wrap.pack(fill="both", expand=True)
        tk.Label(wrap, text="粘贴文字版聊天记录", font=(font, 15, "bold"),
                 bg=BG, fg=GREEN).pack(anchor="w")
        tk.Label(wrap, text="支持纯文本、JSON、CSV。纯文本可识别“2026-12-23 20:15:03 张三：你好”、"
                            "“[2026-12-23 20:15] 张三：你好”、张三多行消息等常见格式。",
                 bg=BG, fg=MUTED, font=(font, 9), justify="left").pack(anchor="w", pady=(2, 8))
        text = tk.Text(wrap, wrap="word", font=(font, 11), bg=WHITE, fg=INK,
                       relief="solid", bd=1, highlightthickness=0, undo=True)
        text.pack(fill="both", expand=True)
        try:
            clipboard = self.root.clipboard_get()
            if clipboard.strip():
                text.insert("1.0", clipboard)
        except tk.TclError:
            pass
        status = tk.Label(wrap, text="", bg=BG, fg=ERROR, font=(font, 9),
                          justify="left", anchor="w")

        def do_parse() -> None:
            raw = text.get("1.0", "end-1c")
            try:
                result = parse_chat_text(raw)
            except ChatParseError as error:
                status.configure(text=str(error))
                return
            self._apply_parse(result, "粘贴的文本", None)
            dialog.destroy()

        def paste_again() -> None:
            try:
                clipboard = self.root.clipboard_get()
            except tk.TclError:
                status.configure(text="剪贴板里没有文本。")
                return
            text.delete("1.0", "end")
            text.insert("1.0", clipboard)
            status.configure(text="")

        bar = tk.Frame(wrap, bg=BG)
        bar.pack(fill="x", pady=(8, 0))
        ttk.Button(bar, text="解析", style="Accent.TButton", command=do_parse).pack(side="left")
        ttk.Button(bar, text="重新读取剪贴板", command=paste_again).pack(side="left", padx=(8, 0))
        ttk.Button(bar, text="取消", command=dialog.destroy).pack(side="right")
        status.pack(fill="x", pady=(5, 0))
        dialog.bind("<Escape>", lambda _e: dialog.destroy())
        text.focus_set()

    def _apply_parse(self, result: ParseResult, source_name: str, path: Optional[Path]) -> None:
        self._parse_serial += 1
        self.messages = list(result.messages)
        self.senders = result.senders
        self._source_name = source_name
        self.last_reply = None
        self.last_topics = []
        self.last_reply_serial = -1
        self.last_topics_serial = -1
        self.draft_var.set("")
        self.direction_text.delete("1.0", "end")

        self.tree.delete(*self.tree.get_children())
        for index, message in enumerate(self.messages):
            summary = " ".join((message.text or "").split())
            if len(summary) > 500:
                summary = summary[:500] + "…"
            self.tree.insert("", "end", iid=str(index),
                             values=(message.time or "—", message.sender, summary))

        values = [UNSELECTED] + self.senders
        self.me_combo.configure(values=values)
        preferred = result.suggested_me or str(self.cfg.get("my_name", ""))
        if preferred not in self.senders:
            preferred = "我" if "我" in self.senders else ""
        if not preferred and len(self.senders) == 1:
            preferred = self.senders[0]
        self.me_var.set(preferred or UNSELECTED)
        self._update_records_summary()
        self._save_choice()
        self._target_manual = False
        self._select_target(self._default_target_index(), manual=False)

        self.source_label.configure(text=f"{source_name} · {result.fmt}")
        hint = ""
        if self._me_name():
            hint = "已自动识别你；可在“我是”里修改。"
        else:
            hint = "请先在“我是”里选择你自己的昵称。"
        self.status_label.configure(fg=MUTED)
        self.status_var.set(f"已载入 {len(self.messages)} 条消息，{hint}")
        self._show_placeholder()
        if result.warnings:
            unique = list(dict.fromkeys(result.warnings))
            messagebox.showwarning("解析提示", "\n".join(unique[:8]))

    def clear_history(self) -> None:
        if self._busy:
            return
        if self.messages and not messagebox.askyesno("清空", "清空当前聊天记录和生成结果？"):
            return
        self._parse_serial += 1
        self.messages = []
        self.senders = []
        self.target_index = None
        self._target_manual = False
        self.last_reply = None
        self.last_topics = []
        self.last_reply_serial = -1
        self.last_topics_serial = -1
        self.tree.delete(*self.tree.get_children())
        self.me_var.set(UNSELECTED)
        self.me_combo.configure(values=[UNSELECTED])
        self.source_label.configure(text="未载入聊天记录")
        self.status_var.set("")
        self._update_records_summary()
        self._update_target_label()
        self._show_placeholder()

    # ---------- results ----------

    def _show_placeholder(self) -> None:
        self.results.clear()
        box = tk.Frame(self.results.inner, bg=BG)
        box.pack(fill="x", padx=2, pady=14)
        tk.Label(box, text="还没有建议", font=(self._font, 11, "bold"),
                 bg=BG, fg=INK).pack(anchor="w")
        tk.Label(box, text="导入聊天记录并点击“生成回复”。\n只发送所选范围内的文字，结果仅供你参考。",
                 font=(self._font, 9), bg=BG, fg=MUTED, justify="left").pack(anchor="w", pady=(4, 0))

    def _show_error(self, message: str) -> None:
        self.results.clear()
        box = tk.Frame(self.results.inner, bg=BG)
        box.pack(fill="x", padx=2, pady=14)
        tk.Label(box, text="生成失败", font=(self._font, 11, "bold"),
                 bg=BG, fg=ERROR).pack(anchor="w")
        tk.Label(box, text=message, font=(self._font, 9), bg=BG, fg=ERROR,
                 justify="left", wraplength=440).pack(anchor="w", pady=(4, 0))

    def _button(self, parent: tk.Misc, text: str, command, *, primary: bool = False) -> tk.Button:
        if primary:
            return tk.Button(parent, text=text, command=command, bg=GREEN, fg="white",
                             activebackground=GREEN_DARK, activeforeground="white",
                             relief="flat", bd=0, padx=10, pady=4, cursor="hand2",
                             font=(self._font, 9, "bold"))
        return tk.Button(parent, text=text, command=command, bg=MIST, fg=GREEN,
                         activebackground=SELECT, activeforeground=GREEN,
                         relief="flat", bd=0, padx=9, pady=4, cursor="hand2",
                         font=(self._font, 9))

    def _result_card(self) -> tk.Frame:
        card = tk.Frame(self.results.inner, bg=PANEL, highlightthickness=1,
                        highlightbackground=BORDER)
        card.pack(fill="x", padx=2, pady=5)
        return card

    def _bubble_row(self, card: tk.Frame, text: str, color: str = OAT) -> None:
        row = tk.Frame(card, bg=PANEL)
        row.pack(fill="x", padx=10, pady=(0, 5))
        bubble = tk.Label(row, text=text, bg=color, fg=INK, font=(self._font, 10),
                          justify="left", anchor="w", wraplength=390,
                          padx=9, pady=6)
        bubble.pack(side="left", fill="x", expand=True)
        self._button(row, "复制", lambda value=text: self._copy(value, "已复制这条"))
        # Button is packed after the expanding bubble so it stays compact on the right.

    def _show_reply_results(self, result: Dict[str, Any], elapsed: float, usage: Any) -> None:
        self.results.clear()
        reason = str(result.get("reason", "")).strip()
        if reason:
            tk.Label(self.results.inner, text="理由：" + reason, bg=BG, fg=MUTED,
                     font=(self._font, 9), justify="left", wraplength=440,
                     anchor="w").pack(fill="x", padx=2, pady=(0, 4))
        groups = result.get("groups") or []
        for index, group in enumerate(groups, start=1):
            card = self._result_card()
            top = tk.Frame(card, bg=PANEL)
            top.pack(fill="x", padx=10, pady=(8, 5))
            tk.Label(top, text=f"方案 {index}", bg=PANEL, fg=GREEN,
                     font=(self._font, 10, "bold")).pack(side="left")
            tk.Label(top, text=f"{len(group)} 条消息", bg=PANEL, fg=MUTED,
                     font=(self._font, 9)).pack(side="left", padx=(8, 0))
            self._button(top, "复制整组", lambda value=group: self._copy("\n".join(value), "已复制整组"),
                         primary=(index == 1)).pack(side="right")
            for bubble in group:
                self._bubble_row(card, bubble)
            tk.Frame(card, bg=PANEL, height=2).pack()
        tail = f"用时 {elapsed:.1f}s"
        usage_text = estimate_usage_text(usage)
        if usage_text:
            tail += usage_text
        tk.Label(self.results.inner, text=tail + " · 仅供参考，请自己判断",
                 bg=BG, fg=MUTED, font=(self._font, 9)).pack(anchor="w", padx=2, pady=(4, 2))

    def _show_topic_results(self, topics: List[Dict[str, Any]], elapsed: float, usage: Any) -> None:
        self.results.clear()
        for index, topic in enumerate(topics, start=1):
            card = self._result_card()
            top = tk.Frame(card, bg=PANEL)
            top.pack(fill="x", padx=10, pady=(8, 4))
            tk.Label(top, text=f"话题 {index} · {topic.get('title', '')}", bg=PANEL,
                     fg=GREEN, font=(self._font, 10, "bold")).pack(side="left")
            self._button(top, "复制整组",
                         lambda value=list(topic.get("replies", [])): self._copy("\n".join(value), "已复制整组"),
                         primary=(index == 1)).pack(side="right")
            for part in topic.get("replies", []):
                self._bubble_row(card, part, color=MIST)
            reason = str(topic.get("reason", "")).strip()
            if reason:
                tk.Label(card, text="理由：" + reason, bg=PANEL, fg=MUTED,
                         font=(self._font, 9), justify="left", anchor="w",
                         wraplength=420).pack(fill="x", padx=10, pady=(0, 8))
        tail = f"用时 {elapsed:.1f}s"
        usage_text = estimate_usage_text(usage)
        if usage_text:
            tail += usage_text
        tk.Label(self.results.inner, text=tail + " · 再点一次“找话题”会尽量换新方向",
                 bg=BG, fg=MUTED, font=(self._font, 9)).pack(anchor="w", padx=2, pady=(4, 2))

    # ---------- generation ----------

    def open_settings(self) -> None:
        if self._busy:
            return
        dialog = SettingsDialog(self.root, self.cfg, self.api_key)
        self.root.wait_window(dialog)
        if dialog.result:
            self.cfg = dialog.result["config"]
            self.api_key = dialog.result["api_key"]
            self._refresh_model_label()
            persisted = dialog.result.get("persisted", True)
            self.status_label.configure(fg=GREEN if persisted else MUTED)
            self.status_var.set(
                "设置已保存。" if persisted
                else "设置已在本次会话生效，但未能写入配置文件。"
            )

    def _auto_settings_refresh(self) -> None:
        """Called when the floating auto-mode window closes."""
        try:
            self.limit_var.set(str(self.cfg.get("limit", 30)))
            self._refresh_model_label()
        except tk.TclError:
            pass

    def _exit_auto_only(self) -> None:
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    def _on_auto_session_closed(self) -> None:
        """Return to the auto setup wizard (or the manual UI in legacy mode)."""
        if getattr(self, "auto_only", False):
            try:
                from .auto_ui import AutoSetupDialog
                AutoSetupDialog(self, resume=True)
            except Exception as error:
                try:
                    messagebox.showerror("无法返回自动模式", f"{type(error).__name__}: {error}")
                except Exception:
                    pass
                self._exit_auto_only()
            return
        try:
            self.root.deiconify()
            self.root.lift()
        except tk.TclError:
            pass
        self._auto_settings_refresh()

    def open_auto_mode(self) -> bool:
        """Open the dataset -> profile -> dual status -> screen box wizard."""
        if self._busy:
            return False
        try:
            from .autowatch import ocr_available
            ok, message = ocr_available()
        except Exception as error:
            ok, message = False, str(error)
        if not ok:
            messagebox.showinfo(
                "自动模式不可用",
                "自动读屏需要 Windows 10/11 和 Python 3.11+（推荐用 run.bat 启动，"
                "默认是 Python 3.14）。\n\n" + message,
            )
            if getattr(self, "auto_only", False):
                self._exit_auto_only()
            return False
        try:
            from .auto_ui import AutoSetupDialog
            AutoSetupDialog(self)
            return True
        except Exception as error:
            if not getattr(self, "auto_only", False):
                try:
                    self.root.deiconify()
                except tk.TclError:
                    pass
            messagebox.showerror("无法打开自动模式", f"{type(error).__name__}: {error}")
            if getattr(self, "auto_only", False):
                self._exit_auto_only()
            return False

    def _validate_generation(self) -> Optional[tuple[int, str, str]]:
        if not self.messages:
            messagebox.showinfo("还没有聊天记录", "先点击“打开聊天记录…”或“粘贴聊天记录…”。")
            return None
        me = self._me_name()
        if not me:
            messagebox.showinfo("先选择“我是”", "请先在聊天记录左侧的“我是”下拉框里选择你自己的昵称。")
            return None
        if not self.cfg.get("endpoint") or not self.cfg.get("model") or not self.api_key:
            messagebox.showinfo("先配置模型", "点击右上角“设置”，填写回复模型的接口地址、模型名和 API Key。")
            return None
        try:
            limit = int(str(self.limit_var.get()).strip())
        except ValueError:
            messagebox.showerror("参考条数不对", "参考条数需要是 1–100 的整数。")
            return None
        if not (1 <= limit <= 100):
            messagebox.showerror("参考条数不对", "参考条数需要是 1–100 的整数。")
            return None
        relationship_id = self._relationship_id()
        custom = self.custom_role_var.get().strip() if relationship_id == "other" else ""
        if relationship_id == "other" and not custom:
            messagebox.showinfo("缺少自定义身份", "请在“自定义身份”里填写对方是什么身份（最多 40 字）。")
            return None
        if len(custom) > 40:
            messagebox.showinfo("自定义身份太长", "自定义身份请控制在 40 字以内。")
            return None
        if not (0 <= (self.target_index if self.target_index is not None else -1) < len(self.messages)):
            if self.target_index is None:
                self.target_index = self._default_target_index()
            if self.target_index is None:
                messagebox.showinfo("没有回复目标", "请先在聊天记录里点选一条消息作为回复目标。")
                return None
        self._save_choice()
        return limit, relationship_id, custom

    def generate(self, kind: str) -> None:
        if self._busy:
            return
        validated = self._validate_generation()
        if validated is None:
            return
        limit, relationship_id, custom = validated
        me = self._me_name()
        draft = self.draft_var.get().strip()
        direction = self.direction_text.get("1.0", "end-1c").strip()
        personal_style = str(self.cfg.get("personal_style", "") or "")
        previous_suggestion = ""
        previous_topics: List[Dict[str, Any]] = []
        if kind == "reply" and self.last_reply is not None and self.last_reply_serial == self._parse_serial:
            previous_suggestion = reply_groups_as_text(self.last_reply)
        if kind == "topic" and self.last_topics_serial == self._parse_serial:
            previous_topics = list(self.last_topics)

        try:
            evidence = build_evidence(
                self.messages, me,
                limit=limit,
                target_index=self.target_index,
                draft=draft,
                direction=direction,
                relationship_id=relationship_id,
                custom_relationship=custom,
                personal_style=personal_style,
                previous_suggestion=previous_suggestion,
                is_topic=(kind == "topic"),
                previous_topics=previous_topics,
            )
            sample = "\n".join(str(item.get("text", "")) for item in evidence.get("messages", [])[-10:]) \
                + "\n" + draft + "\n" + direction
            evidence["reference_knowledge"] = knowledge.load_for(relationship_id, sample)
            payload = (
                build_topic_payload(evidence, model=str(self.cfg.get("model", "")),
                                    personal_style=personal_style)
                if kind == "topic"
                else build_reply_payload(evidence, model=str(self.cfg.get("model", "")),
                                         personal_style=personal_style)
            )
            client = OpenAICompatibleClient(
                str(self.cfg.get("endpoint", "")), self.api_key,
                str(self.cfg.get("model", "")), timeout=120.0,
            )
        except Exception as error:
            messagebox.showerror("无法开始生成", str(error))
            return

        self._set_busy(True, kind)
        self.status_label.configure(fg=MUTED)
        self.status_var.set("正在生成…" if kind == "reply" else "正在找话题…")
        self._start_worker(client, payload, kind)

    def _start_worker(self, client: OpenAICompatibleClient, payload: Dict[str, Any], kind: str) -> None:
        def worker() -> None:
            try:
                def progress(partial: str) -> None:
                    self._queue.put(("progress", kind, len(partial)))

                result = client.complete(
                    payload["messages"],
                    max_tokens=int(payload.get("max_tokens", 1200)),
                    temperature=float(payload.get("temperature", 0.7)),
                    stream=bool(payload.get("stream", True)),
                    progress=progress,
                )
                parsed = (parse_topic_content(result.content) if kind == "topic"
                          else parse_reply_content(result.content))
                self._queue.put(("ok", kind, parsed, result.elapsed, result.usage))
            except Exception as error:
                self._queue.put(("error", kind, str(error)))

        threading.Thread(target=worker, daemon=True).start()

    def _poll_queue(self) -> None:
        try:
            while True:
                item = self._queue.get_nowait()
                self._handle_queue_item(item)
        except queue.Empty:
            pass
        try:
            self.root.after(80, self._poll_queue)
        except tk.TclError:
            pass

    def _handle_queue_item(self, item: tuple) -> None:
        kind = item[0]
        if kind == "progress":
            if self._busy:
                mode = "回复" if item[1] == "reply" else "话题"
                self.status_var.set(f"正在生成{mode}…已收到 {item[2]} 字")
            return
        if not self._busy:
            return
        if kind == "ok":
            _kind, mode, parsed, elapsed, usage = item
            self._set_busy(False)
            if mode == "topic":
                self.last_topics = parsed
                self.last_topics_serial = self._parse_serial
                self._show_topic_results(parsed, elapsed, usage)
                self.status_var.set("已生成 5 个话题。")
            else:
                self.last_reply = parsed
                self.last_reply_serial = self._parse_serial
                self._show_reply_results(parsed, elapsed, usage)
                self.status_var.set(f"已生成 {len(parsed.get('groups', []))} 组回复候选。")
            self.status_label.configure(fg=GREEN)
        elif kind == "error":
            _kind, _mode, message = item
            self._set_busy(False)
            self.status_label.configure(fg=ERROR)
            self.status_var.set("生成失败：" + message)
            messagebox.showerror("生成失败", message)

    def _on_close(self) -> None:
        if self._busy:
            if not messagebox.askyesno("还在生成", "正在等待模型返回，确定退出吗？"):
                return
        try:
            save_config(self.cfg)
        except OSError:
            pass
        self.root.destroy()


def main(argv: Optional[List[str]] = None) -> int:
    """Start the auto-mode-only desktop application."""
    argv = argv or []
    root = tk.Tk()
    app = WuyanApp(root)
    if "--manual" in argv:
        # Development escape hatch; the normal launcher never shows this UI.
        if "--smoke-test" in argv:
            root.after(400, root.destroy)
        root.mainloop()
        return 0
    app.auto_only = True
    root.withdraw()
    app.open_auto_mode()
    if "--smoke-test" in argv:
        root.after(400, root.destroy)
    root.mainloop()
    return 0
