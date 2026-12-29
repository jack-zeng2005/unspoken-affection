"""Wizard and floating result window for the screen-reading auto mode."""

from __future__ import annotations

import queue
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any, Dict, List, Optional

from .autowatch import (
    RegionSelector,
    ScreenMonitor,
    ScreenSnapshot,
    ScreenOcr,
    lines_to_messages,
    ocr_available,
    parse_screen,
)
from .chat_parser import ChatMessage
from .config import SAVE_WARNING_TITLE, describe_save_failure, save_config
from .dataset import DatasetConversation, load_dataset_files
from .knowledge import load_for as load_knowledge
from .learning import (
    RELATION_POSITION_OPTIONS,
    get_profile,
    learn_profile,
    load_profile_store,
    profile_evidence,
    save_profile,
    voice_profile_evidence,
)
from .llm import OpenAICompatibleClient, estimate_usage_text
from .protocols import (
    build_evidence,
    build_reply_payload,
    get_relationship,
    parse_reply_content,
    reply_groups_as_text,
)


def _import_ui_theme():
    # Imported lazily: ui.py imports this module only from inside a callback.
    from . import ui as ui_module
    return ui_module


def _readable_text(parent: tk.Misc, *, height: int = 10, width: int = 70) -> tuple:
    frame = tk.Frame(parent, bg="#FFFFFF", highlightthickness=1, highlightbackground="#D8DFD9")
    text = tk.Text(frame, height=height, width=width, wrap="word", bg="#FFFFFF",
                   fg="#202C28", relief="flat", bd=0, highlightthickness=0,
                   font=("Microsoft YaHei UI", 10))
    scroll = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
    text.configure(yscrollcommand=scroll.set, state="disabled")
    scroll.pack(side="right", fill="y")
    text.pack(side="left", fill="both", expand=True, padx=4, pady=4)
    return frame, text


def _set_text(widget: tk.Text, value: str) -> None:
    widget.configure(state="normal")
    widget.delete("1.0", "end")
    widget.insert("1.0", value)
    widget.configure(state="disabled")


def _show_save_warning(parent: tk.Misc, error: OSError) -> None:
    """Warn once per window when the settings directory is read-only."""
    if getattr(parent, "_save_warning_shown", False):
        return
    parent._save_warning_shown = True
    messagebox.showwarning(
        SAVE_WARNING_TITLE, describe_save_failure(error), parent=parent
    )


class AutoSetupDialog(tk.Toplevel):
    """Four-step flow: dataset -> learned profile -> dual statuses -> box/start."""

    def __init__(self, app, *, resume: bool = False) -> None:
        super().__init__(app.root)
        self.app = app
        self.font = app._font
        self.title("无言")
        self.configure(bg="#FAFAF6")
        self.geometry("940x800")
        self.minsize(860, 660)
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self.bind("<Escape>", lambda _e: self.cancel())
        self._closed = False
        self._started = False
        self._save_warning_shown = False
        self._learning = False
        self._learning_queue: "queue.Queue[tuple]" = queue.Queue()
        self._ocr_testing = False
        self._ocr_queue: "queue.Queue[tuple]" = queue.Queue()
        self._ocr_callback = None
        self._ocr_restore_visible = False
        self._pending_start: Optional[Dict[str, Any]] = None
        self._preview_text_cache = ""
        self.step = 0
        self.conversations: List[DatasetConversation] = []
        self.selected_index = 0
        self.profile: Optional[Dict[str, Any]] = None
        self.rect: Optional[tuple] = None
        self._last_test: Optional[ScreenSnapshot] = None
        self.my_view_var = tk.StringVar()
        self.their_view_var = tk.StringVar()
        self.goal_var = tk.StringVar()
        self.limit_var = tk.StringVar(value=str(self.app.cfg.get("limit", 30)))
        self.skip_title_var = tk.BooleanVar(value=bool(self.app.cfg.get("auto_skip_title", False)))
        self._saved_rect: Optional[tuple] = None
        raw_rect = self.app.cfg.get("auto_rect")
        if isinstance(raw_rect, (list, tuple)) and len(raw_rect) == 4:
            try:
                self._saved_rect = tuple(int(v) for v in raw_rect)
            except (TypeError, ValueError):
                self._saved_rect = None
        self._dataset_note = ""
        self._build_shell()
        self._load_default_dataset()
        self._show_step(0)
        if resume:
            self._resume_last_session()
        self.app.root.withdraw()
        self.update_idletasks()
        try:
            sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
            w = min(940, max(860, sw - 60))
            h = min(800, max(660, sh - 90))
            x = max(0, (sw - w) // 2)
            y = max(0, (sh - h) // 2)
            self.geometry(f"{w}x{h}+{x}+{y}")
            self.lift()
            self.focus_force()
        except tk.TclError:
            pass
        self.after(100, self._poll_learning)

    # ---------- shell ----------

    def _build_shell(self) -> None:
        # Warm off-white page with pastel accent chips, like the Android UI.
        header = tk.Frame(self, bg="#FAFAF6")
        header.pack(fill="x", padx=28, pady=(18, 2))
        brand = tk.Frame(header, bg="#FAFAF6")
        brand.pack(side="left")
        title_row = tk.Frame(brand, bg="#FAFAF6")
        title_row.pack(anchor="w")
        tk.Label(title_row, text="无言", font=(self.font, 22, "bold"),
                 bg="#FAFAF6", fg="#2F6B55").pack(side="left")
        tk.Label(title_row, text="保留习惯 · 情商更高", bg="#DEECE5", fg="#2F6B55",
                 font=(self.font, 8), padx=10, pady=3).pack(side="left", padx=(10, 0))
        tk.Label(brand, text="你的说话习惯，配上更成熟的表达", bg="#FAFAF6", fg="#68736E",
                 font=(self.font, 9)).pack(anchor="w", pady=(2, 0))
        right = tk.Frame(header, bg="#FAFAF6")
        right.pack(side="right")
        self.model_label_auto = tk.Label(right, text="", bg="#FAFAF6", fg="#68736E",
                                         font=(self.font, 9))
        self.model_label_auto.pack(side="left", padx=(0, 10))
        ttk.Button(right, text="模型设置", style="Soft.TButton",
                   command=self._open_model_settings).pack(side="left")
        self._step_palette = ["#DEECE5", "#F0E6CC", "#E4EEF1", "#F6E3DB"]
        self._step_titles = ["1  聊天样本", "2  我的画像", "3  双向定位", "4  框选开始"]
        self._step_chips: List[tk.Label] = []
        step_bar = tk.Frame(self, bg="#FAFAF6")
        step_bar.pack(fill="x", padx=28, pady=(10, 2))
        for index, title in enumerate(self._step_titles):
            chip = tk.Label(step_bar, text=title, bg=self._step_palette[index], fg="#68736E",
                            font=(self.font, 9), padx=14, pady=6)
            chip.pack(side="left", padx=(0, 6))
            self._step_chips.append(chip)
        self.page_holder = tk.Frame(self, bg="#FAFAF6")
        self.page_holder.pack(fill="both", expand=True, padx=28, pady=(8, 18))
        self._refresh_model_label()

    def _refresh_model_label(self) -> None:
        model = str(self.app.cfg.get("model", "")).strip()
        configured = bool(self.app.cfg.get("endpoint") and model and self.app.api_key)
        self.model_label_auto.configure(
            text=("当前模型：" + model) if configured else "尚未配置回复模型",
            fg="#2F6B55" if configured else "#A25232",
        )

    def _resume_last_session(self) -> None:
        """After stopping a monitor, jump straight back to the capture step."""
        if not self.conversations or not self.rect:
            return
        if not self.profile or not self.profile.get("my_style"):
            return
        self._show_step(3)

    def _show_step(self, step: int) -> None:
        if self._closed:
            return
        self.step = step
        for child in self.page_holder.winfo_children():
            child.destroy()
        for index, chip in enumerate(self._step_chips):
            if index == step:
                chip.configure(bg="#2F6B55", fg="#FFFFFF", font=(self.font, 9, "bold"))
            elif index < step:
                chip.configure(bg=self._step_palette[index], fg="#2F6B55", font=(self.font, 9))
            else:
                chip.configure(bg=self._step_palette[index], fg="#68736E", font=(self.font, 9))
        builders = [self._page_dataset, self._page_profile, self._page_relationship, self._page_capture]
        builders[step]()

    def _title(self, text: str) -> None:
        tk.Label(self.page_holder, text=text, font=(self.font, 16, "bold"),
                 bg="#FAFAF6", fg="#202C28").pack(anchor="w", pady=(4, 4))

    def _desc(self, text: str, *, color: str = "#68736E") -> None:
        tk.Label(self.page_holder, text=text, font=(self.font, 10), bg="#FAFAF6",
                 fg=color, justify="left", wraplength=840).pack(anchor="w", pady=(0, 8))

    # ---------- dataset loading ----------

    def _load_default_dataset(self) -> None:
        path = Path(__file__).resolve().parent.parent / "dataset.txt"
        if not path.is_file():
            return
        try:
            convs = load_dataset_files([path])
        except Exception as error:
            self._dataset_note = f"默认 dataset.txt 读取失败：{error}"
            return
        if convs:
            self._set_conversations(convs, "dataset.txt")

    def _set_conversations(self, conversations: List[DatasetConversation], source: str) -> None:
        self.conversations = conversations
        self.selected_index = 0
        wanted = str(self.app.cfg.get("auto_contact", "") or "")
        for index, conv in enumerate(conversations):
            if conv.contact_name == wanted:
                self.selected_index = index
                break
        self._dataset_note = f"已载入 {source} · {len(conversations)} 个联系人"
        self.profile = get_profile(self._contact_name()) if self.conversations else None
        self.rect = self._saved_rect
        self._last_test = None
        self._preview_text_cache = ""
        self.my_view_var.set("")
        self.their_view_var.set("")
        self.goal_var.set("")
        self._pull_relationship_vars()

    def _contact_name(self) -> str:
        if not self.conversations:
            return ""
        if not (0 <= self.selected_index < len(self.conversations)):
            self.selected_index = 0
        return self.conversations[self.selected_index].contact_name

    def _current_conversation(self) -> Optional[DatasetConversation]:
        if not self.conversations:
            return None
        if not (0 <= self.selected_index < len(self.conversations)):
            self.selected_index = 0
        return self.conversations[self.selected_index]

    def _pull_relationship_vars(self) -> None:
        # The current positioning is stored flat in auto_*; per-contact copies
        # live in auto_contexts.  We no longer bind it to a typed target name.
        self.my_view_var.set(str(self.app.cfg.get("auto_my_view", "") or ""))
        self.their_view_var.set(str(self.app.cfg.get("auto_their_view", "") or ""))
        self.goal_var.set(str(self.app.cfg.get("auto_goal", "") or ""))

    def _choose_dataset_files(self) -> None:
        if self._learning:
            return
        paths = filedialog.askopenfilenames(
            parent=self,
            title="选择聊天记录数据集（可多选）",
            filetypes=[("文字聊天记录", "*.txt *.md *.log"), ("JSON / CSV", "*.json *.jsonl *.csv *.tsv"),
                       ("所有文件", "*.*")],
        )
        if not paths:
            return
        try:
            convs = load_dataset_files(list(paths))
        except Exception as error:
            messagebox.showerror("数据集读取失败", str(error), parent=self)
            return
        if not convs:
            messagebox.showinfo("没有识别到聊天", "没有从所选文件里识别出聊天消息。", parent=self)
            return
        self._set_conversations(convs, f"{len(paths)} 个文件")
        self._show_step(0)

    # ---------- step 1: dataset ----------

    def _page_dataset(self) -> None:
        self._title("先选一份聊天样本")
        self._desc("它只用来了解你的说话习惯与提升方向。生成时会保留你的习惯，再用更高情商把话说好；"
                   "样本里的人不一定是你要聊的人。支持项目里的 dataset.txt、时间戳文本 / JSON / CSV，可多选文件。")
        top = tk.Frame(self.page_holder, bg="#FAFAF6")
        top.pack(fill="x", pady=(0, 10))
        ttk.Button(top, text="选择数据集文件…", style="Soft.TButton",
                   command=self._choose_dataset_files).pack(side="left")
        if self._dataset_note:
            tk.Label(top, text=self._dataset_note, bg="#FAFAF6", fg="#68736E",
                     font=(self.font, 9)).pack(side="left", padx=(12, 0))
        if not self.conversations:
            empty = tk.Frame(self.page_holder, bg="#FFFFFF", highlightthickness=1,
                             highlightbackground="#D8DFD9")
            empty.pack(fill="x", pady=(8, 0))
            tk.Label(empty, text="还没有载入数据集", bg="#FFFFFF", fg="#202C28",
                     font=(self.font, 13, "bold")).pack(anchor="w", padx=16, pady=(18, 4))
            tk.Label(empty, text="选择一份导出的文字聊天记录（txt / json / csv）开始。",
                     bg="#FFFFFF", fg="#68736E", font=(self.font, 10)).pack(anchor="w", padx=16, pady=(0, 18))
            return
        if len(self.conversations) > 1:
            row = tk.Frame(self.page_holder, bg="#FAFAF6")
            row.pack(fill="x", pady=(0, 8))
            tk.Label(row, text="样本来源", bg="#FAFAF6", fg="#68736E",
                     font=(self.font, 9)).pack(side="left")
            self.contact_combo = ttk.Combobox(row, state="readonly", width=38,
                                               values=[f"{c.contact_name}（{len(c.messages)} 条）"
                                                       for c in self.conversations],
                                               font=(self.font, 10))
            self.contact_combo.current(self.selected_index)
            self.contact_combo.pack(side="left", padx=(8, 0))
            self.contact_combo.bind("<<ComboboxSelected>>", self._dataset_contact_changed)
        conv = self._current_conversation()
        if conv is not None:
            st = conv.stats()
            card = tk.Frame(self.page_holder, bg="#FFFFFF", highlightthickness=1,
                            highlightbackground="#D8DFD9")
            card.pack(fill="x", pady=(0, 12))
            head = tk.Frame(card, bg="#FFFFFF")
            head.pack(fill="x", padx=16, pady=(12, 0))
            tk.Label(head, text="学习样本", bg="#FFFFFF", fg="#68736E",
                     font=(self.font, 9)).pack(side="left")
            if self.profile and self.profile.get("my_style"):
                tk.Label(head, text="已有画像 · 可重新学习", bg="#DFEDE5", fg="#235A49",
                         font=(self.font, 8), padx=8, pady=2).pack(side="right")
            tk.Label(card, text=conv.contact_name, bg="#FFFFFF", fg="#202C28",
                     font=(self.font, 18, "bold")).pack(anchor="w", padx=16, pady=(2, 4))
            stats_row = tk.Frame(card, bg="#FFFFFF")
            stats_row.pack(fill="x", padx=16)
            for index, text in enumerate((f"{st['messages']} 条消息",
                                          f"我 {st['mine']} · 对方 {st['others']}",
                                          f"我的文字消息 {st['avg_my_length']} 字/条")):
                tk.Label(stats_row, text=text,
                         bg=("#DEECE5", "#E4EEF1", "#F0E6CC")[index], fg="#2F6B55",
                         font=(self.font, 9), padx=9, pady=3).pack(side="left", padx=(0, 6))
            tk.Label(card,
                     text=f"{st['first_time'] or '?'} → {st['last_time'] or '?'}　表情包 / 图片不计入说话习惯统计",
                     bg="#FFFFFF", fg="#68736E", font=(self.font, 8),
                     justify="left").pack(anchor="w", padx=16, pady=(8, 12))
        tk.Label(self.page_holder,
                 text="“开始了解我”会把这份记录发给当前模型总结一次（结果只保存在本机）。",
                 bg="#FAFAF6", fg="#68736E", font=(self.font, 9), justify="left",
                 wraplength=820).pack(anchor="w", pady=(2, 6))
        action = tk.Frame(self.page_holder, bg="#FAFAF6")
        action.pack(fill="x", pady=(4, 0))
        self.learn_btn = ttk.Button(action, text="开始了解我 →", style="Accent.TButton",
                                    command=self._start_learning)
        self.learn_btn.pack(side="left")
        if self.profile and self.profile.get("my_style"):
            ttk.Button(action, text="使用已有画像 →", style="Soft.TButton",
                       command=self._use_saved_profile).pack(side="left", padx=(8, 0))
        self.learn_status_label = tk.Label(self.page_holder, text="", bg="#FAFAF6",
                                           fg="#68736E", font=(self.font, 9), justify="left")
        self.learn_status_label.pack(anchor="w", pady=(10, 0))
        if self._learning:
            self.learn_btn.state(["disabled"])
            self.learn_status_label.configure(text="正在阅读聊天记录，总结说话习惯和情商提升方向，请稍候…")

    def _dataset_contact_changed(self, _event=None) -> None:
        if self._learning:
            return
        if hasattr(self, "contact_combo"):
            self.selected_index = self.contact_combo.current()
        self.profile = get_profile(self._contact_name()) if self.conversations else None
        self.my_view_var.set("")
        self.their_view_var.set("")
        self.goal_var.set("")
        self._pull_relationship_vars()
        self._show_step(0)

    # ---------- step 2: learning ----------

    def _start_learning(self) -> None:
        if self._learning:
            return
        conv = self._current_conversation()
        if conv is None:
            messagebox.showinfo("还没有数据集", "请先选择聊天记录数据集。", parent=self)
            return
        endpoint = str(self.app.cfg.get("endpoint", "")).strip()
        model = str(self.app.cfg.get("model", "")).strip()
        if not endpoint or not model or not self.app.api_key:
            if messagebox.askyesno("还没有配置回复模型",
                                   "“了解我”需要调用回复模型总结聊天内容。\n是否现在打开模型设置？",
                                   parent=self):
                self._open_model_settings()
            return
        if self.profile and self.profile.get("my_style"):
            if not messagebox.askyesno("重新学习",
                                       "这个联系人已有一份画像，重新学习会覆盖它。继续吗？",
                                       parent=self):
                return
        self._learning = True
        self.learn_btn.state(["disabled"])
        self.learn_status_label.configure(text="正在阅读聊天记录并总结画像，请稍候…")
        endpoint_snapshot = endpoint
        model_snapshot = model
        api_key_snapshot = self.app.api_key

        def worker() -> None:
            try:
                profile = learn_profile(conv, endpoint=endpoint_snapshot,
                                        api_key=api_key_snapshot, model=model_snapshot)
                self._learning_queue.put(("ok", profile))
            except Exception as error:
                self._learning_queue.put(("error", str(error)))

        threading.Thread(target=worker, daemon=True).start()

    def _use_saved_profile(self) -> None:
        if self.profile and self.profile.get("my_style"):
            self._pull_relationship_vars()
            self._show_step(1)
        else:
            messagebox.showinfo("还没有画像", "这个联系人还没有学习过的画像。", parent=self)

    def _poll_learning(self) -> None:
        if self._closed:
            return
        try:
            while True:
                item = self._learning_queue.get_nowait()
                kind = item[0]
                if kind == "ok":
                    profile = item[1]
                    self._learning = False
                    try:
                        save_profile(profile)
                    except OSError as error:
                        messagebox.showerror("保存画像失败", str(error), parent=self)
                    self.profile = get_profile(profile.get("contact_name", "")) or profile
                    self._pull_relationship_vars()
                    self._show_step(1)
                else:
                    self._learning = False
                    if hasattr(self, "learn_btn"):
                        try:
                            self.learn_btn.state(["!disabled"])
                            self.learn_status_label.configure(text="学习失败：" + item[1])
                        except tk.TclError:
                            pass
                    messagebox.showerror("学习失败", item[1], parent=self)
        except queue.Empty:
            pass
        try:
            if not self._closed:
                self.after(100, self._poll_learning)
        except tk.TclError:
            pass

    def _profile_summary(self) -> str:
        p = self.profile or {}
        stats = (self._current_conversation().stats()
                 if self._current_conversation() is not None else {})
        lines = [
            f"样本来源：{p.get('contact_name', self._contact_name())}",
            f"数据：{stats.get('messages', '?')} 条（我 {stats.get('mine', '?')} / 对方 {stats.get('others', '?')}）"
            f"，我的平均文字消息长度 {stats.get('avg_my_length', '?')} 字",
            "",
            "【我的说话习惯】", p.get("my_style") or "（模型没有给出）",
        ]
        phrases = p.get("my_phrases") or []
        if phrases:
            lines.append("常用说法：" + "、".join(phrases))
        lines += ["", "【我在样本里的样子】", p.get("my_personality") or ""]
        strengths = p.get("my_strengths") or []
        growth = p.get("my_growth_areas") or []
        if strengths:
            lines += ["", "【我已经做得好的地方】"] + ["· " + str(item) for item in strengths]
        if growth:
            lines += ["", "【可以提升的地方（生成时会主动改进）】"] + ["· " + str(item) for item in growth]
        if not strengths and not growth:
            lines += ["", "（这是旧版画像，没有“沟通优势 / 可提升点”的分析。建议回到第 1 步点“开始了解我”重新学习一次，效果更好；不重学也会按新版情商要求生成。）"]
        lines += ["", "【样本来源对象的信息（聊的不是这个人时不会套用）】", p.get("contact_summary") or ""]
        facts = p.get("contact_facts") or []
        if facts:
            lines += ["", "【样本来源的要点】（仅作历史参考，可能过时）"]
            for fact in facts:
                topic = fact.get("topic", "")
                text = fact.get("text", "")
                evidence = fact.get("evidence", "")
                conf = fact.get("confidence", "")
                suffix = f"（依据：{evidence}；{conf}）" if evidence else f"（{conf}）"
                lines.append(f"· [{topic}] {text}{suffix}")
        if p.get("relationship_summary"):
            lines += ["", "【样本中的关系线索】", p["relationship_summary"]]
        tips = p.get("interaction_tips") or []
        if tips:
            lines += ["", "【样本中的相处提醒】"] + ["· " + tip for tip in tips]
        return "\n".join(lines).strip()

    def _page_profile(self) -> None:
        if not self.profile:
            self._show_step(0)
            return
        self._title("这是我从样本里了解到的你")
        self._desc("记住的是你的说话习惯、沟通优势和可提升的地方——以后按你的习惯说，但情商更高，不是逐字模仿。"
                   "样本中关于 TA 的画像只描述样本来源，聊的不是这个人时不会套用；画像可能有误，不会修改你的聊天记录。")
        frame, text = _readable_text(self.page_holder, height=20, width=90)
        frame.pack(fill="both", expand=True, pady=(4, 12))
        text.configure(state="normal")
        text.tag_configure("meta", foreground="#68736E", font=(self.font, 9))
        text.tag_configure("heading", foreground="#235A49", font=(self.font, 11, "bold"),
                           spacing1=12, spacing3=2)
        text.tag_configure("bullet", lmargin1=12, lmargin2=26, spacing1=2)
        text.tag_configure("body", lmargin1=12, lmargin2=12)
        for line in self._profile_summary().splitlines():
            if line.startswith("【") and line.endswith("】"):
                text.insert("end", line + "\n", ("heading",))
            elif line.startswith("· "):
                text.insert("end", line + "\n", ("bullet",))
            elif line.startswith("样本来源：") or line.startswith("数据："):
                text.insert("end", line + "\n", ("meta",))
            else:
                text.insert("end", line + "\n", ("body",))
        text.configure(state="disabled")
        actions = tk.Frame(self.page_holder, bg="#FAFAF6")
        actions.pack(fill="x")
        ttk.Button(actions, text="← 重选样本", style="Soft.TButton",
                   command=lambda: self._show_step(0)).pack(side="left")
        ttk.Button(actions, text="下一步：双向定位 →", style="Accent.TButton",
                   command=lambda: self._show_step(2)).pack(side="right")

    # ---------- step 3: relationship ----------

    def _page_relationship(self) -> None:
        self._title("设定这次聊天的双向定位")
        self._desc("可选。它是当前这段聊天的初始设定：开始监听后程序会自动读取微信顶部的聊天对象，"
                   "切到别人时会换成那个人的定位（没有就留空，绝不会把 A 的定位套到 B）。开始后在候选小窗里也能随时改。")
        if self._contact_name():
            tk.Label(self.page_holder,
                     text=f"学习样本来源：{self._contact_name()}　只用来了解你的说话习惯，不限制你和谁聊天",
                     bg="#FAFAF6", fg="#68736E", font=(self.font, 9)).pack(anchor="w", pady=(0, 8))
        card = tk.Frame(self.page_holder, bg="#FFFFFF", highlightthickness=1,
                        highlightbackground="#D8DFD9")
        card.pack(fill="x", pady=(2, 8))
        form = tk.Frame(card, bg="#FFFFFF")
        form.pack(fill="x", padx=18, pady=16)
        form.grid_columnconfigure(0, weight=1)
        form.grid_columnconfigure(1, weight=1)
        left = tk.Frame(form, bg="#FFFFFF")
        left.grid(row=0, column=0, sticky="ew", padx=(0, 18))
        tk.Label(left, text="我对 TA 的定位", bg="#FFFFFF", fg="#202C28",
                 font=(self.font, 10, "bold")).pack(anchor="w")
        tk.Label(left, text="TA 在我心里是什么", bg="#FFFFFF", fg="#68736E",
                 font=(self.font, 8)).pack(anchor="w", pady=(2, 5))
        my_combo = ttk.Combobox(left, textvariable=self.my_view_var,
                                values=RELATION_POSITION_OPTIONS, width=26, font=(self.font, 10))
        my_combo.pack(fill="x")
        right = tk.Frame(form, bg="#FFFFFF")
        right.grid(row=0, column=1, sticky="ew")
        tk.Label(right, text="TA 对我的定位（我的判断）", bg="#FFFFFF", fg="#202C28",
                 font=(self.font, 10, "bold")).pack(anchor="w")
        tk.Label(right, text="只是我的猜测，不是事实", bg="#FFFFFF", fg="#68736E",
                 font=(self.font, 8)).pack(anchor="w", pady=(2, 5))
        their_combo = ttk.Combobox(right, textvariable=self.their_view_var,
                                   values=RELATION_POSITION_OPTIONS, width=26, font=(self.font, 10))
        their_combo.pack(fill="x")
        tk.Label(form, text="当前目标（可选）", bg="#FFFFFF", fg="#202C28",
                 font=(self.font, 10, "bold")).grid(row=1, column=0, columnspan=2,
                                                    sticky="w", pady=(16, 4))
        tk.Entry(form, textvariable=self.goal_var, font=(self.font, 10),
                 bg="#FFFFFF", fg="#202C28", relief="solid", bd=1,
                 highlightthickness=0).grid(row=2, column=0, columnspan=2, sticky="ew")
        tk.Label(self.page_holder,
                 text="例如：想拉近关系 / 正常聊 / 委婉拒绝 / 保持朋友距离。两个定位可以直接输入自定义内容。",
                 bg="#FAFAF6", fg="#68736E", font=(self.font, 9)).pack(anchor="w", pady=(0, 8))
        actions = tk.Frame(self.page_holder, bg="#FAFAF6")
        actions.pack(fill="x", pady=(18, 0))
        ttk.Button(actions, text="← 上一步", style="Soft.TButton",
                   command=lambda: self._show_step(1)).pack(side="left")
        ttk.Button(actions, text="下一步：框选聊天区域 →", style="Accent.TButton",
                   command=self._relationship_next).pack(side="right")

    def _relationship_next(self) -> None:
        my_view = self.my_view_var.get().strip()
        their_view = self.their_view_var.get().strip()
        goal = self.goal_var.get().strip()
        if len(my_view) > 30 or len(their_view) > 30 or len(goal) > 300:
            messagebox.showinfo("内容太长", "定位请控制在 30 字内，目标请控制在 300 字内。", parent=self)
            return
        self.app.cfg.update({
            "auto_my_view": my_view,
            "auto_their_view": their_view,
            "auto_goal": goal,
            "auto_contact": self._contact_name(),
        })
        try:
            save_config(self.app.cfg)
        except OSError as error:
            # A read-only settings directory (for example when launched from
            # a restricted terminal or sandbox) must not block the capture step.
            _show_save_warning(self, error)
        self._show_step(3)

    # ---------- step 4: capture ----------

    def _page_capture(self) -> None:
        self._title("框选微信聊天窗口，开始监听")
        info = tk.Frame(self.page_holder, bg="#FFFFFF", highlightthickness=1,
                        highlightbackground="#D8DFD9")
        info.pack(fill="x", pady=(0, 8))
        tk.Label(info, text="把聊天窗口放在这个框里", bg="#FFFFFF", fg="#235A49",
                 font=(self.font, 12, "bold")).pack(anchor="w", padx=16, pady=(12, 2))
        tk.Label(info,
                 text="不要最小化，也不要让其他窗口遮挡。点“框选聊天区域…”后屏幕会变暗：拖动框住微信聊天窗口，"
                      "包含顶部聊天标题和消息区；松开后可拖动移动、拖右下角调整，按 Enter 确认、Esc 取消。"
                      "请留出约 470 像素宽的空位给候选小窗；如果框进了输入框，程序会自动忽略底部按钮区域。",
                 bg="#FFFFFF", fg="#68736E", font=(self.font, 9), justify="left",
                 wraplength=800).pack(anchor="w", padx=16, pady=(0, 12))
        source = self._contact_name()
        if source:
            tk.Label(self.page_holder,
                     text=f"学习样本来自“{source}”：只借鉴你的说话习惯和提升方向。当前和谁聊都会自动跟随微信顶部标题。",
                     bg="#FAFAF6", fg="#68736E", font=(self.font, 9),
                     justify="left", wraplength=840).pack(anchor="w", pady=(0, 6))
        action = tk.Frame(self.page_holder, bg="#FAFAF6")
        action.pack(fill="x", pady=(0, 6))
        ttk.Button(action, text="框选聊天区域…", style="Accent.TButton",
                   command=self._choose_region).pack(side="left")
        if self.rect:
            x1, y1, x2, y2 = self.rect
            region = f"已框选：左 {x1} · 上 {y1} · 右 {x2} · 下 {y2}　（{x2 - x1} × {y2 - y1}）"
            rect_fg = "#235A49"
        else:
            region = "还没有框选聊天区域"
            rect_fg = "#9B2C2C"
        self.rect_label = tk.Label(action, text=region, bg="#FAFAF6", fg=rect_fg,
                                   font=(self.font, 9))
        self.rect_label.pack(side="left", padx=(12, 0))
        settings = tk.Frame(self.page_holder, bg="#FAFAF6")
        settings.pack(fill="x", pady=(2, 6))
        tk.Label(settings, text="生成时参考最近", bg="#FAFAF6", fg="#202C28",
                 font=(self.font, 10)).pack(side="left")
        ttk.Combobox(settings, textvariable=self.limit_var, values=["10", "30", "50", "100"],
                     state="normal", width=5, font=(self.font, 10)).pack(side="left", padx=(6, 6))
        tk.Label(settings, text="条（1–100，默认 30）", bg="#FAFAF6", fg="#68736E",
                 font=(self.font, 9)).pack(side="left")
        tools = tk.Frame(self.page_holder, bg="#FAFAF6")
        tools.pack(fill="x", pady=(2, 4))
        ttk.Button(tools, text="测试识别", style="Soft.TButton",
                   command=self._test_ocr_action).pack(side="left")
        tk.Checkbutton(tools, text="忽略标题校验（标题识别失败也启动）", variable=self.skip_title_var,
                       bg="#FAFAF6", activebackground="#FAFAF6", selectcolor="#FAFAF6",
                       font=(self.font, 9)).pack(side="left", padx=(12, 0))
        tk.Label(tools, text="先测试，确认识别到的是当前聊天", bg="#FAFAF6", fg="#68736E",
                 font=(self.font, 9)).pack(side="left", padx=(8, 0))
        preview_head = tk.Frame(self.page_holder, bg="#FAFAF6")
        preview_head.pack(fill="x", pady=(6, 2))
        tk.Label(preview_head, text="识别预览", bg="#FAFAF6", fg="#235A49",
                 font=(self.font, 10, "bold")).pack(side="left")
        tk.Label(preview_head, text="只是预览，还没有开始监听", bg="#FAFAF6", fg="#68736E",
                 font=(self.font, 8)).pack(side="left", padx=(8, 0))
        frame, self.preview_text = _readable_text(self.page_holder, height=10, width=90)
        frame.pack(fill="both", expand=True, pady=(0, 8))
        _set_text(self.preview_text, self._preview_text_cache or "还没有测试识别结果。")
        bottom = tk.Frame(self.page_holder, bg="#FAFAF6")
        bottom.pack(fill="x")
        ttk.Button(bottom, text="← 上一步", style="Soft.TButton",
                   command=lambda: self._show_step(2)).pack(side="left")
        ttk.Button(bottom, text="开始监听 →", style="Accent.TButton",
                   command=self._start_monitor).pack(side="right")

    def _choose_region(self) -> None:
        if self._learning:
            return
        self.withdraw()
        try:
            selector = RegionSelector(self.app.root, self.rect)
            self.app.root.wait_window(selector.top)
            result = selector.result
        finally:
            self.deiconify()
            self.lift()
            try:
                self.focus_force()
            except tk.TclError:
                pass
        if result:
            self.rect = tuple(result)
            self._last_test = None
            self._preview_text_cache = ""
            self._show_step(3)

    def _set_preview(self, text: str) -> None:
        self._preview_text_cache = text
        if hasattr(self, "preview_text"):
            try:
                _set_text(self.preview_text, text)
            except tk.TclError:
                pass

    def _begin_ocr_test(self, callback=None) -> bool:
        """Hide the wizard, capture+OCR in a worker thread, then restore."""
        if self._ocr_testing or self._learning:
            messagebox.showinfo("请稍候", "上一次识别还没完成。", parent=self)
            return False
        if not self.rect:
            messagebox.showinfo("还没有框选", "请先点“框选聊天区域…”。", parent=self)
            return False
        ok, message = ocr_available()
        if not ok:
            messagebox.showerror("自动识别不可用", message, parent=self)
            return False
        self._ocr_testing = True
        self._ocr_callback = callback
        self._ocr_restore_visible = bool(self.winfo_viewable())
        self._set_preview("正在识别框选区域，请稍候…")
        try:
            self.grab_release()
        except tk.TclError:
            pass
        # Hide the wizard so the captured rectangle contains the chat window,
        # not the wizard.  Windows OCR must run off the Tk main thread.
        self.withdraw()
        self.update_idletasks()
        time.sleep(0.18)
        try:
            self.app.root.configure(cursor="watch")
        except tk.TclError:
            pass
        rect = tuple(self.rect)
        expected = ""
        target_queue = self._ocr_queue

        def worker() -> None:
            try:
                image, raw_lines = ScreenOcr().capture_and_recognize(rect)
                snapshot = parse_screen(raw_lines, image.width, image.height, expected, image=image)
                target_queue.put(("ok", snapshot))
            except Exception as error:
                target_queue.put(("error", str(error)))

        threading.Thread(target=worker, daemon=True).start()
        self.after(100, self._poll_ocr_test)
        return True

    def _restore_after_ocr(self) -> None:
        try:
            self.app.root.configure(cursor="")
        except tk.TclError:
            pass
        if self._ocr_restore_visible and not self._closed:
            try:
                self.deiconify()
                self.lift()
                self.focus_force()
            except tk.TclError:
                pass

    def _poll_ocr_test(self) -> None:
        if self._closed:
            return
        try:
            kind, value = self._ocr_queue.get_nowait()
        except queue.Empty:
            self.after(100, self._poll_ocr_test)
            return
        self._ocr_testing = False
        self._restore_after_ocr()
        callback = self._ocr_callback
        self._ocr_callback = None
        if kind == "error":
            self._set_preview("识别失败：" + value)
            messagebox.showerror("识别失败", value, parent=self)
            if callback is not None:
                callback(None)
            return
        snapshot: ScreenSnapshot = value
        self._last_test = snapshot
        self._preview_for(snapshot)
        if callback is not None:
            callback(snapshot)

    def _preview_for(self, snapshot: ScreenSnapshot) -> None:
        detected = snapshot.title_text.strip()
        contact = detected or "对方"
        lines = []
        if detected:
            lines.append(f"✓ 识别到聊天对象：“{detected}”（开始后会自动跟随聊天标题切换）")
        elif self.skip_title_var.get():
            lines.append("已勾选“忽略标题校验”；没有识别到聊天标题，对方名字会显示为“对方”。")
        else:
            lines.append("✗ 顶部没有识别到聊天标题。请确认框里包含了微信顶部聊天标题，或调整位置后重试。")
        messages = lines_to_messages(snapshot.lines, snapshot.width, contact)
        lines.append(f"识别到 {len(snapshot.lines)} 行消息文字，"
                     f"其中按左右位置分为：我 {sum(1 for m in messages if m.sender == '我')} 行 / "
                     f"对方 {sum(1 for m in messages if m.sender != '我')} 行。")
        lines.append("")
        for line in snapshot.lines[:18]:
            from .autowatch import line_is_me
            me = line_is_me(line, snapshot.width)
            who = "我" if me is True else ("对方" if me is False else "居中")
            lines.append(f"[{who}] {line.text}")
        if len(snapshot.lines) > 18:
            lines.append(f"…后面还有 {len(snapshot.lines) - 18} 行")
        if not snapshot.lines:
            lines.append("（框内没有识别到消息文字。请确认框选的是聊天消息区，且文字清晰可见。）")
        lines.append("")
        lines.append("这只是识别预览，还没有开始监听。确认上面的文字和说话人正确后，再点“开始监听”。")
        self._set_preview("\n".join(lines))

    def _test_ocr_action(self) -> None:
        if not self.rect:
            messagebox.showinfo("还没有框选", "请先点“框选聊天区域…”。", parent=self)
            return
        self._begin_ocr_test(None)

    def _start_monitor(self) -> None:
        conv = self._current_conversation()
        if conv is None:
            self._show_step(0)
            return
        if not self.rect:
            messagebox.showinfo("还没有框选", "请先点“框选聊天区域…”把聊天窗口框起来。", parent=self)
            return
        ok, message = ocr_available()
        if not ok:
            messagebox.showerror("自动识别不可用", message, parent=self)
            return
        profile = get_profile(conv.contact_name) or self.profile or {}
        context = {
            "my_view_of_them": self.my_view_var.get().strip(),
            "their_view_of_me": self.their_view_var.get().strip(),
            "goal": self.goal_var.get().strip(),
        }
        try:
            limit = int(str(self.limit_var.get()).strip())
        except (TypeError, ValueError, tk.TclError):
            limit = 30
        limit = max(1, min(100, limit))
        if self._ocr_testing or self._learning:
            messagebox.showinfo("请稍候", "上一次识别还没完成。", parent=self)
            return
        self._pending_start = {
            "conv": conv, "profile": profile, "context": context,
            "limit": limit, "rect": tuple(self.rect),
        }
        if self.skip_title_var.get():
            self._finish_start()
        else:
            if not self._begin_ocr_test(self._after_start_ocr_test):
                self._pending_start = None

    def _after_start_ocr_test(self, snapshot: Optional[ScreenSnapshot]) -> None:
        pending = self._pending_start
        if snapshot is None or pending is None:
            self._pending_start = None
            return
        if not snapshot.title_text.strip():
            self._pending_start = None
            messagebox.showinfo(
                "还没确认标题",
                "框内顶部没有识别到聊天标题。\n"
                "请把顶部聊天标题也框进去，点“测试识别”确认。\n"
                "如果标题清楚但 OCR 认错，可以勾选“忽略标题校验”再开始。",
                parent=self,
            )
            return
        self._finish_start()

    def _finish_start(self) -> None:
        pending = self._pending_start
        if pending is None:
            return
        conv = pending["conv"]
        profile = pending["profile"]
        context = pending["context"]
        limit = pending["limit"]
        skip_title = bool(self.skip_title_var.get())
        self._pending_start = None
        # Persist the choices so reopening the wizard remembers them.
        try:
            self.app.cfg.update({
                "auto_contact": conv.contact_name,
                "auto_rect": list(pending["rect"]),
                "auto_my_view": context.get("my_view_of_them", ""),
                "auto_their_view": context.get("their_view_of_me", ""),
                "auto_goal": context.get("goal", ""),
                "auto_skip_title": skip_title,
                "limit": limit,
            })
            save_config(self.app.cfg)
        except OSError as error:
            _show_save_warning(self, error)
        self._started = True
        self._closed = True
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()
        AutoSessionWindow(
            self.app,
            contact="",
            profile=profile,
            relationship_context=context,
            rect=tuple(pending["rect"]),
            limit=limit,
            skip_title=skip_title,
        )

    # ---------- common ----------

    def _open_model_settings(self) -> None:
        try:
            self.grab_release()
        except tk.TclError:
            pass
        result = None
        try:
            from .ui import SettingsDialog
            dialog = SettingsDialog(self, self.app.cfg, self.app.api_key)
            self.wait_window(dialog)
            result = dialog.result
        except Exception as error:
            messagebox.showerror("模型设置失败", str(error), parent=self)
        if result:
            self.app.cfg = result["config"]
            self.app.api_key = result["api_key"]
        self._refresh_model_label()
        if not self._closed:
            try:
                self.lift()
                self.focus_force()
            except tk.TclError:
                pass
            self._show_step(self.step)

    def cancel(self) -> None:
        if self._learning and not messagebox.askyesno(
                "还在学习", "正在等模型总结画像，确定关闭自动模式设置吗？", parent=self):
            return
        self._closed = True
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()
        if not self._started:
            if getattr(self.app, "auto_only", False):
                self.app._exit_auto_only()
            else:
                try:
                    self.app.root.deiconify()
                    self.app.root.lift()
                except tk.TclError:
                    pass


class AutoSessionWindow(tk.Toplevel):
    """Always-on-top floating window that monitors the screen and shows replies."""

    def __init__(self, app, *, contact: str, profile: Dict[str, Any],
                 relationship_context: Optional[Dict[str, str]] = None,
                 rect: tuple, limit: int = 30, skip_title: bool = False) -> None:
        super().__init__(app.root)
        self.app = app
        self.font = app._font
        self.contact = contact.strip()
        self.profile = profile
        source = str(profile.get("contact_name", "") or "").strip()
        self.profile_source = source
        self._voice_only = bool(source and source != self.contact)
        self.relationship_context = dict(relationship_context or {})
        self.my_view_var = tk.StringVar(value=str(self.relationship_context.get("my_view_of_them", "") or ""))
        self.their_view_var = tk.StringVar(value=str(self.relationship_context.get("their_view_of_me", "") or ""))
        self.goal_var = tk.StringVar(value=str(self.relationship_context.get("goal", "") or ""))
        self._switched_snapshot = None
        self.rect = tuple(rect)
        self.limit = limit
        self.skip_title = skip_title
        self._closed = False
        self._monitor_stopped = False
        self._queue: "queue.Queue[tuple]" = queue.Queue()
        self.live_messages: List[ChatMessage] = []
        self._context_version = 0
        self._last_generated_version = -1
        self._debounce_id: Optional[str] = None
        self._generating = False
        self._generation_inflight_version = -1
        self._needs_generation = False
        self.auto_generate = True
        self.last_result: Optional[Dict[str, Any]] = None
        self._last_result_version = -1
        self._monitor: Optional[ScreenMonitor] = None
        self._poll_id: Optional[str] = None
        try:
            self.attributes("-topmost", True)
        except tk.TclError:
            pass
        self._build()
        self._place_away_from_rect()
        self._status("正在启动自动读屏…")
        self._start_monitor_thread()
        self.protocol("WM_DELETE_WINDOW", self.stop)
        self.bind("<Escape>", lambda _e: self.stop())
        self.bind("<Control-r>", lambda _e: self.regenerate())
        self.bind("<Control-p>", lambda _e: self.toggle_generation())

    # ---------- window construction ----------

    def _build(self) -> None:
        ui = _import_ui_theme()
        self.configure(bg=ui.BG)
        self.title(f"无言 · 自动监听 · {self.contact}" if self.contact else "无言 · 自动监听")
        self.minsize(450, 640)
        header = tk.Frame(self, bg="#FAFAF6")
        header.pack(fill="x", padx=16, pady=(10, 0))
        tk.Label(header, text="● 正在监听", bg="#DEECE5", fg="#2F6B55",
                 font=(self.font, 10, "bold"), padx=10, pady=4).pack(side="left")
        self.contact_label = tk.Label(header, text=self.contact or "等待识别聊天对象…",
                                      bg="#FAFAF6", fg="#202C28", font=(self.font, 14, "bold"))
        self.contact_label.pack(side="left", padx=(10, 0))
        tk.Label(header, text="切换聊天会自动跟随", bg="#FAFAF6", fg="#68736E",
                 font=(self.font, 8)).pack(side="right")
        self.voice_note = tk.Label(self, text="", bg=ui.BG, fg=ui.MUTED,
                                   font=(self.font, 8), justify="left",
                                   anchor="w", wraplength=440)
        self.voice_note.pack(fill="x", padx=16, pady=(6, 0))
        self._update_voice_note()

        # Positioning is part of the live session: switch chats or edit any
        # time without restarting.  Per-contact contexts are stored by chat
        # title, so switching never carries A's positioning over to B.
        ctx_box = tk.Frame(self, bg=ui.WHITE, highlightthickness=1,
                           highlightbackground=ui.BORDER)
        ctx_box.pack(fill="x", padx=16, pady=(6, 2))
        ctx_head = tk.Frame(ctx_box, bg=ui.WHITE)
        ctx_head.pack(fill="x", padx=10, pady=(6, 0))
        tk.Label(ctx_head, text="双向定位", bg=ui.WHITE, fg=ui.GREEN,
                 font=(self.font, 9, "bold")).pack(side="left")
        tk.Label(ctx_head, text="随时可改 · 按联系人保存/恢复", bg=ui.WHITE, fg=ui.MUTED,
                 font=(self.font, 8)).pack(side="right")
        ctx_row1 = tk.Frame(ctx_box, bg=ui.WHITE)
        ctx_row1.pack(fill="x")
        ctx_row1.pack_configure(padx=10, pady=(2, 0))
        tk.Label(ctx_row1, text="我对 TA", bg=ui.WHITE, fg=ui.INK,
                 font=(self.font, 9)).pack(side="left")
        ttk.Combobox(ctx_row1, textvariable=self.my_view_var,
                     values=RELATION_POSITION_OPTIONS, width=11,
                     font=(self.font, 9)).pack(side="left", padx=(4, 8))
        tk.Label(ctx_row1, text="TA 对我", bg=ui.WHITE, fg=ui.INK,
                 font=(self.font, 9)).pack(side="left")
        ttk.Combobox(ctx_row1, textvariable=self.their_view_var,
                     values=RELATION_POSITION_OPTIONS, width=11,
                     font=(self.font, 9)).pack(side="left", padx=(4, 0))
        ctx_row2 = tk.Frame(ctx_box, bg=ui.WHITE)
        ctx_row2.pack(fill="x", padx=10, pady=(3, 6))
        tk.Label(ctx_row2, text="目标", bg=ui.WHITE, fg=ui.INK,
                 font=(self.font, 9)).pack(side="left")
        tk.Entry(ctx_row2, textvariable=self.goal_var, width=22,
                 font=(self.font, 9), bg="#FFFFFF", fg="#1F2A26",
                 relief="solid", bd=1, highlightthickness=0).pack(side="left", padx=(4, 6))
        ttk.Button(ctx_row2, text="保存定位", command=self._save_positioning).pack(side="left")
        ttk.Button(ctx_row2, text="重置", command=self._reset_positioning).pack(side="left", padx=(4, 0))

        toolbar = tk.Frame(self, bg=ui.BG)
        toolbar.pack(fill="x", padx=16, pady=(4, 4))
        self.generate_btn = ttk.Button(toolbar, text="暂停生成", style="Soft.TButton",
                                       command=self.toggle_generation)
        self.generate_btn.pack(side="left")
        self.retry_btn = ttk.Button(toolbar, text="重新生成", style="Soft.TButton",
                                    command=self.regenerate)
        self.retry_btn.pack(side="left", padx=(6, 0))
        self.stop_btn = ttk.Button(toolbar, text="停止监听", style="Danger.TButton",
                                   command=self.stop)
        self.stop_btn.pack(side="right")

        self.status_var = tk.StringVar(value="正在启动…")
        self.status_label = tk.Label(self, textvariable=self.status_var, bg=ui.BG,
                                     fg=ui.MUTED, font=(self.font, 9), justify="left",
                                     anchor="w", wraplength=434)
        self.status_label.pack(fill="x", padx=16)
        self.latest_var = tk.StringVar(value="已读上下文：0 条")
        tk.Label(self, textvariable=self.latest_var, bg=ui.BG, fg=ui.MUTED,
                 font=(self.font, 9), justify="left", anchor="w",
                 wraplength=434).pack(fill="x", padx=16)
        tk.Frame(self, bg=ui.BORDER, height=1).pack(fill="x", padx=16, pady=(6, 4))
        self.results = ui.ScrollableFrame(self, background=ui.BG)
        self.results.pack(fill="both", expand=True, padx=10, pady=(0, 8))
        tk.Label(self, text="自动生成的候选，点复制后自己去微信里发送；程序不会自动发消息。",
                 bg=ui.BG, fg=ui.MUTED, font=(self.font, 8),
                 justify="left", wraplength=434).pack(pady=(0, 8))
        self._show_waiting()

    def _update_voice_note(self) -> None:
        source = self.profile_source
        self._voice_only = bool(source and source != self.contact)
        if not hasattr(self, "voice_note"):
            return
        if self._voice_only:
            text = f"保留你的说话习惯、表达更有情商（学习样本：{source}）；不套用样本中对方的信息。"
        elif source:
            text = f"当前聊天对象就是学习样本“{source}”，可使用完整画像与情商提升建议。"
        else:
            text = ""
        try:
            self.voice_note.configure(text=text)
        except tk.TclError:
            pass

    _CONTEXT_KEYS = ("my_view_of_them", "their_view_of_me", "goal")

    def _set_context(self, ctx: Optional[Dict[str, Any]]) -> None:
        ctx = ctx or {}
        clean = {key: str(ctx.get(key, "") or "").strip() for key in self._CONTEXT_KEYS}
        if not any(clean.values()):
            clean = {}
        self.relationship_context = clean
        self.my_view_var.set(clean.get("my_view_of_them", ""))
        self.their_view_var.set(clean.get("their_view_of_me", ""))
        self.goal_var.set(clean.get("goal", ""))

    def _persist_context(self, contact: str, ctx: Dict[str, str]) -> Optional[OSError]:
        contact = (contact or "").strip()
        if not contact:
            return
        contexts = self.app.cfg.get("auto_contexts")
        if not isinstance(contexts, dict):
            contexts = {}
        contexts = {str(k): dict(v) for k, v in contexts.items() if isinstance(v, dict)}
        if ctx:
            contexts[contact] = dict(ctx)
        else:
            contexts.pop(contact, None)
        self.app.cfg["auto_contexts"] = contexts
        self.app.cfg["auto_target"] = contact
        self.app.cfg["auto_my_view"] = ctx.get("my_view_of_them", "")
        self.app.cfg["auto_their_view"] = ctx.get("their_view_of_me", "")
        self.app.cfg["auto_goal"] = ctx.get("goal", "")
        try:
            save_config(self.app.cfg)
        except OSError as error:
            return error
        return None

    def _save_positioning(self) -> None:
        ctx = {key: str(getattr(self, {
            "my_view_of_them": "my_view_var",
            "their_view_of_me": "their_view_var",
            "goal": "goal_var",
        }[key]).get() or "").strip() for key in self._CONTEXT_KEYS}
        if len(ctx["my_view_of_them"]) > 30 or len(ctx["their_view_of_me"]) > 30 or len(ctx["goal"]) > 300:
            messagebox.showinfo("内容太长", "定位请控制在 30 字内，目标请控制在 300 字内。", parent=self)
            return
        if not self.contact:
            self._status("还没识别到聊天对象，等聊天标题识别出来后再保存定位。")
            return
        if not any(ctx.values()):
            ctx = {}
        changed = ctx != self.relationship_context
        self.relationship_context = ctx
        save_error = self._persist_context(self.contact, ctx)
        if save_error is not None:
            messagebox.showwarning(
                SAVE_WARNING_TITLE, describe_save_failure(save_error), parent=self
            )
        if changed:
            self._context_version += 1
            self._last_generated_version = -1
            if self.auto_generate and self._target_index() is not None:
                self._request_generation(regenerate=False)
                return
        if save_error is not None:
            self._status("本次定位已在当前窗口生效，但未能写入配置文件；关闭窗口后不会保留。")
        else:
            self._status("已保存双向定位，之后的回复会按这个定位生成。")

    def _reset_positioning(self) -> None:
        self._set_context({})
        save_error = None
        if self.contact:
            save_error = self._persist_context(self.contact, {})
        if save_error is not None:
            messagebox.showwarning(
                SAVE_WARNING_TITLE, describe_save_failure(save_error), parent=self
            )
        self._context_version += 1
        # Do not auto-reply right after resetting: the user is probably about
        # to type a new positioning.  The next real new message will generate
        # with the (now empty) context.
        self._last_generated_version = self._context_version
        if save_error is not None:
            self._status("已重置当前窗口的定位，但未能写入配置文件；关闭窗口后不会保留。")
        else:
            self._status("已重置当前聊天的双向定位。可以填入新的定位再点“保存定位”；其他联系人不受影响。")

    def _switch_contact(self, title: str, snapshot: ScreenSnapshot) -> bool:
        """Adopt the chat title read from the screen (new person / first title)."""
        title = (title or "").strip()
        if not title:
            return False
        old = self.contact
        if old == title:
            return False
        first = not old
        if old:
            self._persist_context(old, self.relationship_context)
        self.contact = title
        try:
            self.contact_label.configure(text=title)
            self.title(f"无言 · 自动监听 · {title}")
        except tk.TclError:
            pass
        self._update_voice_note()
        if self._debounce_id is not None:
            try:
                self.after_cancel(self._debounce_id)
            except tk.TclError:
                pass
            self._debounce_id = None
        self.live_messages = snapshot.to_messages(title)
        self._context_version += 1
        self.last_result = None
        self._last_result_version = -1
        self._show_waiting()
        if first:
            ctx = {key: str(self.relationship_context.get(key, "") or "").strip()
                   for key in self._CONTEXT_KEYS}
            self._set_context(ctx)
            self._persist_context(title, self.relationship_context)
            self._last_generated_version = -1
            self.latest_var.set(f"已读上下文：{len(self.live_messages)} 条（等待新消息）")
            self._status(f"已识别聊天对象：“{title}”，已读取 {len(self.live_messages)} 条聊天内容，等待 TA 发来新消息…")
        else:
            contexts = self.app.cfg.get("auto_contexts") or {}
            saved = contexts.get(title) if isinstance(contexts, dict) else None
            ctx = dict(saved) if isinstance(saved, dict) else {}
            self._set_context(ctx)
            self._persist_context(title, self.relationship_context)
            # Do not auto-reply to old messages of the newly selected chat.
            self._last_generated_version = self._context_version
            self._needs_generation = False
            self.latest_var.set(f"已切换到“{title}” · 已读上下文：{len(self.live_messages)} 条（等待新消息）")
            if ctx.get("my_view_of_them") or ctx.get("their_view_of_me"):
                self._status(f"已切换到“{title}”，已恢复之前为 TA 保存的双向定位。")
            else:
                self._status(f"已切换到“{title}”，旧定位已重置。可在这里重新设置后点“保存定位”。")
        self._switched_snapshot = snapshot
        return True

    def _place_away_from_rect(self) -> None:
        self.update_idletasks()
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        w, h = 470, min(780, max(560, sh - 120))
        self.geometry(f"{w}x{h}")
        x1, y1, x2, y2 = self.rect
        candidates = [
            (x2 + 18, max(0, y1)),
            (x1 - w - 18, max(0, y1)),
            (max(0, x1), y2 + 18),
            (max(0, x1), y1 - h - 18),
            (sw - w - 12, 12),
            (12, 12),
        ]
        chosen = None
        for x, y in candidates:
            if x < 0 or y < 0 or x + w > sw or y + h > sh:
                continue
            if x + w > x1 and x < x2 and y + h > y1 and y < y2:
                continue
            chosen = (x, y)
            break
        if chosen is None:
            chosen = (max(0, sw - w - 12), 12)
        self.geometry(f"{w}x{h}+{chosen[0]}+{chosen[1]}")

    # ---------- monitor thread ----------

    def _start_monitor_thread(self) -> None:
        # Empty expected_contact = auto-detect the title on every frame and
        # follow whichever chat the user switches to.
        self._monitor = ScreenMonitor(self.rect, "", self._queue)
        self._monitor.start()
        self.after(80, self._poll_queue)

    def _poll_queue(self) -> None:
        if self._closed:
            return
        try:
            while True:
                item = self._queue.get_nowait()
                if item[0] in {"baseline", "snapshot", "title_mismatch", "new"}:
                    self._handle_monitor_item(item)
                elif item[0] in {"error", "warn", "stopped"}:
                    self._handle_monitor_misc(item)
                else:
                    self._handle_generation_item(item)
        except queue.Empty:
            pass
        try:
            self._poll_id = self.after(80, self._poll_queue)
        except tk.TclError:
            pass

    def _handle_monitor_misc(self, item: tuple) -> None:
        kind = item[0]
        if kind == "error":
            self._status("读屏出错：" + str(item[1]), error=True)
        elif kind == "warn":
            # Avoid modal dialogs from a background problem; show the last one inline.
            self._status("读屏提示：" + str(item[1])[:180])
        elif kind == "stopped":
            self._monitor_stopped = True

    def _handle_monitor_item(self, item: tuple) -> None:
        kind = item[0]
        if kind == "title_mismatch":
            snapshot = item[1]
            self._status(
                f"当前窗口不像“{self.contact}”（识别到的标题：{snapshot.title_text or '无'}）。"
                "请把聊天窗口切回来并保持在框内。", error=True,
            )
            return
        if kind in {"baseline", "snapshot", "new"}:
            snapshot = item[1] if kind != "new" else item[2]
            title = (snapshot.title_text or "").strip()
            if title and title != self.contact:
                self._switch_contact(title, snapshot)
                return
            if kind == "snapshot":
                return
            if kind == "new":
                switched = getattr(self, "_switched_snapshot", None)
                if switched is not None:
                    self._switched_snapshot = None
                    if snapshot is switched:
                        # The paired "new" event from the same frame that
                        # caused the switch: already handled as a fresh baseline.
                        return
        name = self.contact or "对方"
        if kind == "baseline":
            snapshot: ScreenSnapshot = item[1]
            previous_messages = self.live_messages
            new_messages = snapshot.to_messages(name)
            changed = ([(m.sender, m.text) for m in new_messages]
                       != [(m.sender, m.text) for m in previous_messages])
            self.live_messages = new_messages
            self._context_version += 1
            self._last_generated_version = -1
            self.latest_var.set(f"已读上下文：{len(self.live_messages)} 条（等待新消息）")
            if (previous_messages and changed
                    and any(m.sender != "我" for m in self.live_messages)):
                # The title was temporarily unreadable (for example while
                # WeChat showed a typing indicator), then became readable
                # again.  A new message may have arrived during that pause;
                # baseline must not swallow it without generating.
                self._status("聊天标题已恢复，重新读取了聊天内容…")
                self._schedule_generation(300)
            else:
                self._status("已读取当前屏幕的聊天内容，等待 TA 发来新消息…")
            return
        if kind == "new":
            added: List[Any] = item[1]
            snapshot = item[2]
            messages = lines_to_messages(added, snapshot.width, name)
            if not messages:
                return
            self.live_messages.extend(messages)
            self._context_version += 1
            self.latest_var.set(
                f"已读上下文：{len(self.live_messages)} 条 · 最后："
                + " / ".join(m.text for m in messages[-2:])[:80]
            )
            incoming = [m for m in messages if m.sender != "我"]
            if incoming:
                self._status("收到新消息：" + " ".join(m.text for m in incoming)[:120])
                self._schedule_generation()
            else:
                self._status("检测到你刚发出去的消息，已加入上下文。")

    # ---------- generation ----------

    def _status(self, text: str, *, error: bool = False) -> None:
        ui = _import_ui_theme()
        self.status_var.set(text)
        try:
            self.status_label.configure(fg=ui.ERROR if error else ui.MUTED)
        except tk.TclError:
            pass

    def _schedule_generation(self, delay_ms: int = 1200) -> None:
        if not self.auto_generate or self._closed:
            return
        if self._debounce_id is not None:
            try:
                self.after_cancel(self._debounce_id)
            except tk.TclError:
                pass
        self._debounce_id = self.after(delay_ms, self._debounced_generate)
        self._status("正在等 TA 把话说完…")

    def _debounced_generate(self) -> None:
        self._debounce_id = None
        self._request_generation(regenerate=False)

    def _target_index(self) -> Optional[int]:
        for index in range(len(self.live_messages) - 1, -1, -1):
            if self.live_messages[index].sender != "我":
                return index
        return None

    def _request_generation(self, regenerate: bool) -> None:
        if self._closed:
            return
        if not self.auto_generate and not regenerate:
            return
        if self._generating:
            self._needs_generation = True
            return
        target = self._target_index()
        if target is None or not self.live_messages:
            self._status("还没有收到对方的新消息，继续监听中…")
            return
        version = self._context_version
        if not regenerate and version == self._last_generated_version:
            return
        previous = ""
        if regenerate and self.last_result is not None and self._last_result_version == version:
            previous = reply_groups_as_text(self.last_result)
        # Never fall back to profile["relationship_context"]: that belongs to
        # the learning-sample contact and would leak into unrelated chats.
        context = dict(self.relationship_context)
        my_view = str(context.get("my_view_of_them", "") or "")
        their_view = str(context.get("their_view_of_me", "") or "")
        goal = str(context.get("goal", "") or "")
        rel = self._relationship_id_for({
            "恋人": "partner", "暗恋对象": "crush", "暧昧对象": "flirt", "好朋友": "friend",
            "普通朋友": "friend", "朋友": "friend", "同事": "colleague", "长辈": "elder",
            "弟弟妹妹": "younger_sibling", "家人": "family", "其他家人": "family",
        }.get(my_view, "unspecified"))
        if rel.id == "other":
            rel_id = "unspecified"
            custom = my_view
        else:
            rel_id = rel.id
            custom = my_view if my_view and my_view != rel.label and rel.id == "friend" and my_view not in {"朋友"} else ""
        # Build a compact knowledge query from the latest messages.
        sample = "\n".join(m.text for m in self.live_messages[-10:]) + "\n" + goal
        reference = ""
        try:
            reference = load_knowledge(rel_id, sample)
        except Exception:
            pass
        try:
            evidence = build_evidence(
                self.live_messages, "我",
                limit=self.limit,
                target_index=target,
                draft="",
                direction="",
                relationship_id=rel_id,
                custom_relationship=custom,
                personal_style=self.profile.get("my_style", ""),
                reference_knowledge=reference,
                previous_suggestion=previous,
                relationship_context=(context or None),
                learned_profile=(voice_profile_evidence(self.profile)
                                 if self._voice_only else profile_evidence(self.profile)),
            )
            evidence["context_source"] = "screen_ocr"
            evidence["context_note"] = (
                "messages 是屏幕 OCR 从聊天窗口识别出的文字，个别字可能有同音/形近/漏字错误；"
                "请结合上下文理解 TA 的意思，不要机械复述可能识别错的字。"
                "关键信息不确定时，用自然模糊的短回应或轻轻确认，不要编造事实。"
                "speaker 为“我”或 authored_writing=true 的是我自己发出的消息，只供参考，"
                "不是 TA 说的话；其他 speaker / authored_writing=false 的才是对方发来的。"
                "只回应对方最新消息，绝对不要把我的发言当成 TA 的发言来回答。"
            )
            payload = build_reply_payload(evidence, model=str(self.app.cfg.get("model", "")),
                                          personal_style=self.profile.get("my_style", ""))
            client = OpenAICompatibleClient(
                str(self.app.cfg.get("endpoint", "")), self.app.api_key,
                str(self.app.cfg.get("model", "")), timeout=120.0,
            )
        except Exception as error:
            self._status("无法生成：" + str(error), error=True)
            return
        self._generating = True
        self._generation_inflight_version = version
        self._needs_generation = False
        self._status("正在生成回复…" if not regenerate else "正在重新生成…")
        try:
            self.retry_btn.state(["disabled"])
        except tk.TclError:
            pass

        def worker() -> None:
            try:
                def progress(partial: str) -> None:
                    self._queue.put(("gen_progress", version, len(partial)))

                result = client.complete(
                    payload["messages"], max_tokens=payload.get("max_tokens", 1200),
                    temperature=payload.get("temperature", 0.7),
                    stream=payload.get("stream", True), progress=progress,
                )
                parsed = parse_reply_content(result.content)
                self._queue.put(("gen_ok", version, parsed, result.elapsed, result.usage))
            except Exception as error:
                self._queue.put(("gen_error", version, str(error)))

        threading.Thread(target=worker, daemon=True).start()

    @staticmethod
    def _relationship_id_for(rel_id: str):
        return get_relationship(rel_id)

    def _handle_generation_item(self, item: tuple) -> None:
        kind = item[0]
        if kind == "gen_progress":
            if self._generating:
                self._status(f"正在生成回复…已收到 {item[2]} 字")
            return
        if kind == "gen_ok":
            _kind, version, parsed, elapsed, usage = item
            self._generating = False
            try:
                self.retry_btn.state(["!disabled"])
            except tk.TclError:
                pass
            if self._context_version != version:
                # New messages arrived while waiting. Discard the stale answer
                # and generate again once.
                if self._last_generated_version == self._context_version:
                    # The context was deliberately reset/switched; wait for a
                    # real new message instead of auto-replying to history.
                    self._status("聊天对象或定位已更新，等待 TA 的新消息…")
                    return
                self._status("聊天有新消息，刚才的候选已过时，正在重新生成…")
                self._schedule_generation(100)
                return
            self.last_result = parsed
            self._last_result_version = version
            self._last_generated_version = version
            self._show_reply_results(parsed, elapsed, usage)
            self._status(f"已生成 {len(parsed.get('groups', []))} 组候选，点复制后自己去发送。")
            self._needs_generation = False
            return
        if kind == "gen_error":
            _kind, version, message = item
            self._generating = False
            try:
                self.retry_btn.state(["!disabled"])
            except tk.TclError:
                pass
            self._status("生成失败：" + message, error=True)
            if self._context_version != version:
                if self._last_generated_version == self._context_version:
                    return
                self._schedule_generation(500)

    # ---------- candidate rendering ----------

    def _last_incoming_text(self) -> str:
        """Text of the latest incoming message (continuation lines joined)."""
        index = self._target_index()
        if index is None:
            return ""
        start = index
        while start > 0 and self.live_messages[start - 1].sender != "我":
            start -= 1
        parts = [self.live_messages[i].text.strip() for i in range(start, index + 1)]
        return " ".join(part for part in parts if part)

    def _show_waiting(self) -> None:
        self.results.clear()
        ui = _import_ui_theme()
        soft = "#E7F1EB"
        box = tk.Frame(self.results.inner, bg=soft, highlightthickness=1,
                       highlightbackground=soft)
        box.pack(fill="x", padx=4, pady=12)
        tk.Label(box, text="等待 TA 的新消息", bg=soft, fg=ui.INK,
                 font=(self.font, 11, "bold")).pack(anchor="w", padx=14, pady=(14, 2))
        tk.Label(box, text="把微信聊天放在选定框里。TA 发来新消息后，我会按你的说话习惯、用更高的情商给出回复候选。",
                 bg=soft, fg=ui.MUTED, font=(self.font, 9), justify="left",
                 wraplength=380).pack(anchor="w", padx=14, pady=(0, 14))

    def _copy_text(self, text: str) -> None:
        try:
            self.clipboard_clear()
            self.clipboard_append(text)
            self.update_idletasks()
            self._status("已复制，去微信里粘贴/修改/发送吧。")
        except tk.TclError as error:
            self._status("复制失败：" + str(error), error=True)

    def _show_reply_results(self, result: Dict[str, Any], elapsed: float, usage: Any) -> None:
        ui = _import_ui_theme()
        self.results.clear()
        quote = self._last_incoming_text().replace("\n", " ")
        if quote:
            if len(quote) > 84:
                quote = quote[:82] + "…"
            tk.Label(self.results.inner, text="回应 TA：" + quote, bg=ui.BG, fg=ui.GREEN,
                     font=(self.font, 9, "bold"), justify="left", anchor="w",
                     wraplength=420).pack(fill="x", padx=2, pady=(2, 4))
        reason = str(result.get("reason", "")).strip()
        if reason:
            tk.Label(self.results.inner, text="理由：" + reason, bg=ui.BG, fg=ui.MUTED,
                     font=(self.font, 9), justify="left", anchor="w", wraplength=420
                     ).pack(fill="x", padx=2, pady=(0, 4))
        groups = result.get("groups") or []
        for index, group in enumerate(groups, start=1):
            card = tk.Frame(self.results.inner, bg=ui.WHITE, highlightthickness=1,
                            highlightbackground=ui.BORDER)
            card.pack(fill="x", padx=2, pady=5)
            top = tk.Frame(card, bg=ui.WHITE)
            top.pack(fill="x", padx=10, pady=(8, 5))
            tk.Label(top, text=f"方案 {index}", bg=ui.WHITE, fg=ui.GREEN,
                     font=(self.font, 10, "bold")).pack(side="left")
            tk.Label(top, text=f"{len(group)} 条消息", bg=ui.WHITE, fg=ui.MUTED,
                     font=(self.font, 9)).pack(side="left", padx=(8, 0))
            tk.Button(top, text="复制整组", command=lambda value=group: self._copy_text("\n".join(value)),
                      bg=ui.MIST, fg=ui.GREEN, activebackground=ui.SELECT,
                      activeforeground=ui.GREEN, relief="flat", bd=0, padx=9, pady=4,
                      cursor="hand2", font=(self.font, 9)).pack(side="right")
            for bubble in group:
                row = tk.Frame(card, bg=ui.WHITE)
                row.pack(fill="x", padx=10, pady=(0, 5))
                tk.Label(row, text=bubble, bg=ui.OAT, fg=ui.INK, font=(self.font, 10),
                         justify="left", anchor="w", wraplength=320,
                         padx=9, pady=6).pack(side="left", fill="x", expand=True)
                tk.Button(row, text="复制", command=lambda value=bubble: self._copy_text(value),
                          bg=ui.MIST, fg=ui.GREEN, activebackground=ui.SELECT,
                          activeforeground=ui.GREEN, relief="flat", bd=0, padx=9, pady=4,
                          cursor="hand2", font=(self.font, 9)).pack(side="left", padx=(5, 0))
        tail = f"用时 {elapsed:.1f}s"
        ut = estimate_usage_text(usage)
        if ut:
            tail += ut
        tk.Label(self.results.inner, text=tail + " · 仅供参考，请自己判断",
                 bg=ui.BG, fg=ui.MUTED, font=(self.font, 8)).pack(anchor="w", padx=2, pady=(3, 4))

    # ---------- controls ----------

    def toggle_generation(self) -> None:
        self.auto_generate = not self.auto_generate
        self.generate_btn.configure(text="继续生成" if not self.auto_generate else "暂停生成")
        self._status("已暂停自动生成；消息仍会记录。" if not self.auto_generate else "已恢复自动生成。")
        if (self.auto_generate and not self._generating and self.live_messages
                and self._target_index() is not None):
            # Messages that arrived while paused must not wait for another new
            # message just because the user explicitly pressed "继续生成".
            self._request_generation(regenerate=False)

    def regenerate(self) -> None:
        if self._closed:
            return
        if self._generating:
            self._needs_generation = True
            return
        if not self.live_messages or self._target_index() is None:
            self._status("还没有收到对方的消息，无法重新生成。")
            return
        self._request_generation(regenerate=True)

    def stop(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._monitor is not None:
            self._monitor.stop()
        if self._debounce_id is not None:
            try:
                self.after_cancel(self._debounce_id)
            except tk.TclError:
                pass
        try:
            self.destroy()
        except tk.TclError:
            pass
        try:
            self.app._on_auto_session_closed()
        except Exception:
            pass


def delete_saved_profile(contact: str) -> None:
    """Optional helper for future UI (kept near the profile functions)."""
    store = load_profile_store()
    if contact in store:
        del store[contact]
