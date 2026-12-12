# -*- coding: utf-8 -*-
"""英语跟读视频生成器 —— 图形界面。

把课文/单词表粘进来，点一下，生成带停顿的跟读视频（mp4）或音频（mp3）。
"""
import os
import queue
import re
import sys
import threading
import time
import traceback

if getattr(sys, "frozen", False):          # 打包成 exe 后，根目录是 exe 所在目录
    HERE = os.path.dirname(sys.executable)
else:
    HERE = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, os.path.join(HERE, "libs"))
    sys.path.insert(0, HERE)

_TMP = os.path.join(HERE, "cache", "tmp")
try:
    os.makedirs(_TMP, exist_ok=True)
except OSError:
    _TMP = os.environ.get("TEMP") or os.getcwd()
os.environ.setdefault("TMP", _TMP)
os.environ.setdefault("TEMP", _TMP)

import tkinter as tk  # noqa: E402
from tkinter import filedialog, messagebox, ttk  # noqa: E402

import core  # noqa: E402

MODE_LABEL = {"自动识别": "auto", "句子 / 课文": "sentence", "单词表": "word"}
RATE_LABEL = {"正常语速": "+0%", "稍慢一点": "-15%", "明显放慢": "-25%"}
GAP_LABEL = {"1.2 倍（紧凑）": 1.2, "1.4 倍（推荐）": 1.4, "1.6 倍（宽松）": 1.6, "2.0 倍（很慢）": 2.0}
VOICES = list(core.VOICE_INFO.items())

PLACEHOLDER = """把英语课文、对话或单词表粘贴到这里，例如：

Ms. Green: Good morning, class. Today we talk about recycling.
Tom: What is recycling?
Ms. Green: It means using old things again.

单词表每行一个，英文后面可以直接写中文：
recycle 回收利用
rubbish 垃圾
volunteer 志愿者
"""


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.q = queue.Queue()
        self.cancel = threading.Event()
        self.worker = None
        self.last_out = None
        self.audio_path = None
        self.sentences = None
        self._dark = False

        root.title("英语跟读视频生成器")
        root.geometry("1060x830")
        root.minsize(980, 740)

        # Windows 11 风格主题（装了 sv-ttk 就用，没有也不影响）
        try:
            import sv_ttk
            sv_ttk.set_theme("light")
            self._sv = sv_ttk
        except Exception:  # noqa: BLE001
            self._sv = None

        style = ttk.Style()
        style.configure("Title.TLabel", font=("Microsoft YaHei UI", 17, "bold"))
        style.configure("Sub.TLabel", font=("Microsoft YaHei UI", 9))
        style.configure("Hint.TLabel", font=("Microsoft YaHei UI", 9))
        style.configure("Section.TLabel", font=("Microsoft YaHei UI", 10, "bold"))
        style.configure("Card.TLabelframe", padding=10)
        try:
            style.configure("Card.TLabelframe.Label", font=("Microsoft YaHei UI", 10, "bold"))
        except Exception:  # noqa: BLE001
            pass

        root.columnconfigure(0, weight=1)
        root.rowconfigure(1, weight=1)

        # ---------------- 顶部标题 ----------------
        head = ttk.Frame(root, padding=(22, 16, 22, 6))
        head.grid(row=0, column=0, sticky="ew")
        ttk.Label(head, text="英语跟读视频生成器", style="Title.TLabel").pack(side="left")
        ttk.Label(head, text="   课文 → 一句一停的跟读视频", style="Sub.TLabel").pack(side="left")
        self.theme_btn = ttk.Button(head, text="🌙 深色", width=8, command=self.toggle_theme)
        self.theme_btn.pack(side="right")

        # ---------------- 主体：左输入 / 右设置 ----------------
        body = ttk.Frame(root, padding=(22, 2, 22, 0))
        body.grid(row=1, column=0, sticky="nsew")
        body.columnconfigure(0, weight=1)
        body.columnconfigure(1, weight=0, minsize=340)
        body.rowconfigure(0, weight=1)

        left = ttk.LabelFrame(body, text=" ① 输入内容 ", padding=(12, 8, 12, 10), style="Card.TLabelframe")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        left.columnconfigure(0, weight=1)
        left.rowconfigure(1, weight=1)

        bar = ttk.Frame(left)
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Button(bar, text="打开 txt", command=self.load_file).pack(side="left")
        ttk.Button(bar, text="导入音频 / 视频", command=self.import_audio).pack(side="left", padx=6)
        ttk.Button(bar, text="清空", command=self.clear_text).pack(side="left")
        ttk.Label(bar, text="标题").pack(side="left", padx=(18, 6))
        self.title_var = tk.StringVar(value="跟读练习")
        ttk.Entry(bar, textvariable=self.title_var, width=18).pack(side="left")

        self.text = tk.Text(left, height=15, wrap="word", font=("Microsoft YaHei UI", 11),
                            undo=True, relief="flat", bd=0, highlightthickness=1)
        self.text.grid(row=1, column=0, sticky="nsew")
        self.text.insert("1.0", PLACEHOLDER)
        self.text.tag_configure("ph", foreground="#9a9a9a")
        self.text.tag_add("ph", "1.0", "end")
        self.text.bind("<FocusIn>", self._clear_placeholder)

        self.audio_label = ttk.Label(left, text="没有导入音频", style="Hint.TLabel")
        self.audio_label.grid(row=2, column=0, sticky="w", pady=(8, 0))

        # 右侧设置
        right = ttk.Frame(body)
        right.grid(row=0, column=1, sticky="nsew")

        sec1 = ttk.LabelFrame(right, text=" ② 语音与节奏 ", padding=(14, 8, 14, 12), style="Card.TLabelframe")
        sec1.pack(fill="x")
        sec1.columnconfigure(1, weight=1)

        self.mode_var = tk.StringVar(value="自动识别")
        self.voice_var = tk.StringVar(value=VOICES[0][1])
        self.rate_var = tk.StringVar(value="正常语速")
        self.gap_var = tk.StringVar(value="1.4 倍（推荐）")
        self.repeat_var = tk.StringVar(value="1 次")
        self.cue_var = tk.BooleanVar(value=True)
        self.audio_var = tk.BooleanVar(value=False)

        rows = [
            ("内容", ttk.Combobox(sec1, textvariable=self.mode_var, values=list(MODE_LABEL),
                                  state="readonly", width=16)),
            ("音色", ttk.Combobox(sec1, textvariable=self.voice_var, values=[v for _, v in VOICES],
                                  state="readonly", width=24)),
            ("语速", ttk.Combobox(sec1, textvariable=self.rate_var, values=list(RATE_LABEL),
                                  state="readonly", width=16)),
            ("跟读停顿", ttk.Combobox(sec1, textvariable=self.gap_var, values=list(GAP_LABEL),
                                       state="readonly", width=16)),
            ("每句播放", ttk.Combobox(sec1, textvariable=self.repeat_var, values=["1 次", "2 次"],
                                       state="readonly", width=16)),
        ]
        for i, (label, widget) in enumerate(rows):
            ttk.Label(sec1, text=label).grid(row=i, column=0, sticky="w", pady=4)
            widget.grid(row=i, column=1, sticky="ew", padx=(10, 0), pady=4)

        ttk.Checkbutton(sec1, text="先报序号（第 1 句）", variable=self.cue_var).grid(
            row=len(rows), column=0, columnspan=2, sticky="w", pady=(8, 0))

        sec2 = ttk.LabelFrame(right, text=" ③ 输出 ", padding=(14, 8, 14, 12), style="Card.TLabelframe")
        sec2.pack(fill="x", pady=(12, 0))
        sec2.columnconfigure(1, weight=1)

        self.translate_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(sec2, text="自动翻译成中文", variable=self.translate_var).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))

        self.offline_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(sec2, text="离线模式（不联网）", variable=self.offline_var,
                        command=self._on_offline).grid(row=1, column=0, columnspan=2, sticky="w")

        ttk.Label(sec2, text="离线音色").grid(row=2, column=0, sticky="w", pady=(8, 2))
        self._piper_paths = core.list_piper_voices()
        self.offline_voice_var = tk.StringVar(
            value=(core.piper_label(self._piper_paths[0]) if self._piper_paths else "未安装"))
        self.voice_combo2 = ttk.Combobox(
            sec2, textvariable=self.offline_voice_var,
            values=[core.piper_label(p) for p in self._piper_paths],
            state="disabled", width=22)
        self.voice_combo2.grid(row=2, column=1, sticky="ew", padx=(10, 0), pady=(8, 2))

        ttk.Checkbutton(sec2, text="只生成音频（mp3）", variable=self.audio_var).grid(
            row=3, column=0, columnspan=2, sticky="w", pady=(10, 0))

        sec3 = ttk.LabelFrame(right, text=" 小提示 ", padding=(14, 8, 14, 10), style="Card.TLabelframe")
        sec3.pack(fill="x", pady=(12, 0))
        ttk.Label(sec3, text="· 对话写成「Amy: ...」，会自动分角色换音色\n"
                             "· 单词表一行一个，英文后面可写中文\n"
                             "· 导入录音后可用原声切句，真人发音",
                  style="Hint.TLabel", justify="left").pack(anchor="w")

        # ---------------- 底部操作 ----------------
        foot = ttk.Frame(root, padding=(22, 10, 22, 12))
        foot.grid(row=2, column=0, sticky="ew")
        self.pb = ttk.Progressbar(foot, mode="determinate", maximum=100)
        self.pb.pack(fill="x", pady=(0, 10))

        row = ttk.Frame(foot)
        row.pack(fill="x")
        self.go_btn = ttk.Button(row, text="开始生成", style="Accent.TButton", command=self.start)
        self.go_btn.pack(side="left", ipadx=26, ipady=6)
        self.stop_btn = ttk.Button(row, text="停止", command=self.stop, state="disabled")
        self.stop_btn.pack(side="left", padx=(10, 0), ipady=4)
        self.open_btn = ttk.Button(row, text="打开输出文件夹", command=self.open_output)
        self.open_btn.pack(side="left", padx=(10, 0))
        self.cache_btn = ttk.Button(row, text="清理缓存", command=self.clear_cache)
        self.cache_btn.pack(side="left", padx=(10, 0))
        ttk.Button(row, text="退出", command=root.destroy).pack(side="right")

        self.status = ttk.Label(foot, text="就绪。把课文或单词表粘到左边，点「开始生成」。（语音合成需要联网）",
                                style="Hint.TLabel")
        self.status.pack(fill="x", pady=(10, 0))

        self._apply_text_colors()

        # 启动时探测一次网络：连不上就自动进离线模式
        try:
            if not core.net_ok(timeout=1.5):
                self.offline_var.set(True)
                self._on_offline()
        except Exception:  # noqa: BLE001
            pass

        root.after(200, self._poll)

    # ---------------------------------------------------------------- 主题
    def toggle_theme(self):
        self._dark = not self._dark
        if self._sv is not None:
            try:
                self._sv.set_theme("dark" if self._dark else "light")
            except Exception:  # noqa: BLE001
                pass
        self.theme_btn.configure(text="☀ 浅色" if self._dark else "🌙 深色")
        self._apply_text_colors()

    def _apply_text_colors(self):
        if self._dark:
            self.text.configure(bg="#1e1e1e", fg="#e8e8e8", insertbackground="#e8e8e8",
                                highlightbackground="#3a3a3a", highlightcolor="#4f9d7a")
        else:
            self.text.configure(bg="#ffffff", fg="#1a1a1a", insertbackground="#1a1a1a",
                                highlightbackground="#dcdfe3", highlightcolor="#1f6b4f")

    def _on_offline(self):
        off = bool(self.offline_var.get())
        try:
            self.voice_combo2.configure(state=("readonly" if off else "disabled"))
        except Exception:  # noqa: BLE001
            pass
        try:
            self.translate_var.set(not off)
            self.status.configure(text=("离线模式：用内置 Piper 语音，没有中文翻译。" if off
                                        else "联网模式：微软自然音色 + 中文翻译。"))
        except Exception:
            pass

    # ---------------------------------------------------------------- 交互
    def _clear_placeholder(self, _evt=None):
        if self.text.tag_ranges("ph"):
            self.text.delete("1.0", "end")

    def clear_text(self):
        self.text.delete("1.0", "end")

    def load_file(self):
        path = filedialog.askopenfilename(title="选择文本文件",
                                          filetypes=[("文本文件", "*.txt *.md"), ("所有文件", "*.*")])
        if not path:
            return
        for enc in ("utf-8", "utf-8-sig", "gbk"):
            try:
                with open(path, encoding=enc) as f:
                    content = f.read()
                break
            except UnicodeDecodeError:
                continue
        else:
            messagebox.showerror("读取失败", "这个文件不是纯文本，或编码无法识别。")
            return
        self.text.delete("1.0", "end")
        self.text.insert("1.0", content)
        self.title_var.set(os.path.splitext(os.path.basename(path))[0][:30])

    def import_audio(self):
        path = filedialog.askopenfilename(
            title="选择录音或视频",
            filetypes=[("音频 / 视频", "*.mp3 *.wav *.m4a *.aac *.flac *.ogg *.mp4 *.mov *.mkv *.webm"),
                       ("所有文件", "*.*")])
        if not path:
            return
        self.audio_path = path
        self.sentences = None
        self.audio_label.configure(text="已选：%s（正在识别…）" % os.path.basename(path))
        self.status.configure(text="正在识别语音，第一次会慢一点…")
        self.pb.configure(mode="indeterminate")
        self.pb.start(12)
        self.go_btn.configure(state="disabled")

        def run():
            try:
                sentences, lang = core.transcribe_audio(path)
                if self.translate_var.get():
                    self.q.put(("stage", "正在翻译成中文…"))
                    tr = core.translate_many([s["text"] for s in sentences])
                    for s, z in zip(sentences, tr):
                        s["zh"] = z or ""
                self.q.put(("asr_done", (sentences, lang, path)))
            except Exception as e:  # noqa: BLE001
                self.q.put(("asr_fail", "%s" % e))

        threading.Thread(target=run, daemon=True).start()

    def clear_cache(self):
        size = 0
        for root in (core.CACHE_DIR, core.CACHE_ROOT):
            if os.path.isdir(root):
                for dirpath, _dirs, files in os.walk(root):
                    for fn in files:
                        try:
                            size += os.path.getsize(os.path.join(dirpath, fn))
                        except OSError:
                            pass
        if not messagebox.askyesno("清理缓存", "缓存文件约 %.1f MB。\n\n删掉后不影响已生成的视频，只是下次生成同样的内容要重新配音/翻译。\n要清理吗？" % (size / 1024 / 1024)):
            return
        n = 0
        if os.path.isdir(core.CACHE_DIR):
            for fn in os.listdir(core.CACHE_DIR):
                try:
                    os.remove(os.path.join(core.CACHE_DIR, fn))
                    n += 1
                except OSError:
                    pass
        for p in (core.TRANS_CACHE,):
            try:
                os.remove(p)
                n += 1
            except OSError:
                pass
        self.status.configure(text="已清理 %d 个缓存文件。" % n)

    def open_output(self):
        path = self.last_out or core.OUT_DIR
        os.makedirs(core.OUT_DIR, exist_ok=True)
        try:
            os.startfile(os.path.dirname(path) if os.path.isfile(path) else path)
        except Exception:  # noqa: BLE001
            messagebox.showinfo("输出位置", path)

    def start(self):
        text = self.text.get("1.0", "end").strip()
        use_orig = bool(self.use_orig.get() and self.audio_path and self.sentences)
        if not use_orig and (not text or self.text.tag_ranges("ph")):
            messagebox.showwarning("还没有内容", "请先粘贴英文课文、单词表，或导入一段音频。")
            return
        if self.worker and self.worker.is_alive():
            return
        title = (self.title_var.get() or "跟读练习").strip()
        safe = re.sub(r'[\\/:*?"<>|]+', "_", title)[:30]
        ext = "mp3" if self.audio_var.get() else "mp4"
        out = os.path.join(core.OUT_DIR, "%s_%s.%s" % (safe, time.strftime("%m%d_%H%M%S"), ext))

        self.cancel.clear()
        self.go_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self.pb.configure(mode="determinate")
        self.pb["value"] = 0
        self.status.configure(text="准备中…")

        common = dict(
            gap_factor=GAP_LABEL[self.gap_var.get()],
            repeats=2 if self.repeat_var.get().startswith("2") else 1,
            cue=self.cue_var.get(),
            audio_only=self.audio_var.get(),
            title=title,
            offline=self.offline_var.get(),
            piper_model=self._selected_piper(),
        )

        sentences = None
        if use_orig:
            lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
            sentences = [dict(s) for s in self.sentences]
            if len(lines) == len(sentences):
                for s, ln in zip(sentences, lines):
                    en, zhs = core._peel_chinese(ln)
                    if en:
                        s["text"] = en
                    s["zh"] = " ".join(zhs) if zhs else s.get("zh", "")
            else:
                messagebox.showinfo(
                    "字幕说明",
                    "识别结果共 %d 句，你现在文本框里有 %d 行，行数不一致。\n"
                    "这次会用识别出的原文做字幕（时间才和录音对得上）。\n"
                    "想按修改后的文本配音，请取消勾选“用原声”。"
                    % (len(sentences), len(lines)))
        else:
            common.update(
                mode=MODE_LABEL[self.mode_var.get()],
                voice=VOICES[[v for _, v in VOICES].index(self.voice_var.get())][0],
                rate=RATE_LABEL[self.rate_var.get()],)
        common["translate"] = bool(self.translate_var.get())

        def run():
            import asyncio

            async def job():
                if use_orig:
                    return await core.generate_from_audio(
                        self.audio_path, out, cancel=self.cancel, sentences=sentences,
                        on_stage=lambda s: self.q.put(("stage", s)),
                        on_progress=self._progress, **common)
                return await core.generate(
                    text, out, cancel=self.cancel,
                    on_stage=lambda s: self.q.put(("stage", s)),
                    on_progress=self._progress, **common)

            try:
                info = asyncio.run(job())
                self.q.put(("done", info))
            except Exception as e:  # noqa: BLE001
                self.q.put(("error", "%s" % e))
                self.q.put(("trace", traceback.format_exc()))

        self.worker = threading.Thread(target=run, daemon=True)
        self.worker.start()

    def _selected_piper(self):
        paths = getattr(self, "_piper_paths", None) or []
        if not paths:
            return None
        want = self.offline_voice_var.get()
        for p in paths:
            if core.piper_label(p) == want:
                return p
        return paths[0]

    def _progress(self, done, total):
        self.q.put(("progress", (done, total)))

    def stop(self):
        self.cancel.set()
        self.status.configure(text="正在停止…")

    def _poll(self):
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "stage":
                    self.status.configure(text=payload)
                elif kind == "progress":
                    done, total = payload
                    self.pb["value"] = min(99, done * 100.0 / max(1, total))
                    self.status.configure(text="已合成 %d / %d 句…" % (done, total))
                elif kind == "asr_done":
                    sentences, lang, path = payload
                    self.pb.stop()
                    self.pb.configure(mode="determinate", value=100)
                    self.sentences = sentences
                    self.text.delete("1.0", "end")
                    self.text.insert("1.0", "\n".join(
                        s["text"] + ("  " + s["zh"] if s.get("zh") else "") for s in sentences))
                    self.title_var.set(os.path.splitext(os.path.basename(path))[0][:30])
                    self.audio_label.configure(text="已导入：%s（%d 句，%s）"
                                               % (os.path.basename(path), len(sentences),
                                                  "英语" if lang.startswith("en") else lang))
                    self.orig_chk.configure(state="normal")
                    self.use_orig.set(True)
                    self.go_btn.configure(state="normal")
                    self.status.configure(text="识别完成，共 %d 句。文本可以改错别字，然后点“开始生成”。"
                                          % len(sentences))
                elif kind == "asr_fail":
                    self.pb.stop()
                    self.pb.configure(mode="determinate", value=0)
                    self.go_btn.configure(state="normal")
                    self.audio_label.configure(text="导入失败")
                    self.status.configure(text="识别失败：" + payload[:100])
                    messagebox.showerror("语音识别失败", payload)
                elif kind == "done":
                    self.last_out = payload["path"]
                    self.go_btn.configure(state="normal")
                    self.stop_btn.configure(state="disabled")
                    self.pb["value"] = 100
                    mins = payload["seconds"] / 60.0
                    self.status.configure(
                        text="完成：%d 句，时长 %.1f 分钟 → %s" % (payload["items"], mins, os.path.basename(payload["path"])))
                    if messagebox.askyesno("生成完成", "文件已生成：\n%s\n\n现在打开输出文件夹吗？" % payload["path"]):
                        self.open_output()
                elif kind == "error":
                    self.go_btn.configure(state="normal")
                    self.stop_btn.configure(state="disabled")
                    self.status.configure(text="出错：" + payload[:120])
                    messagebox.showerror("生成失败", payload + "\n\n如果提示网络错误，请检查网络后重试。")
                elif kind == "trace":
                    print(payload)
        except queue.Empty:
            pass
        self.root.after(200, self._poll)


def main():
    root = tk.Tk()
    try:
        from ctypes import windll
        windll.shcore.SetProcessDpiAwareness(1)
    except Exception:  # noqa: BLE001
        pass
    App(root)
    root.mainloop()


def _selftest():
    """打包后自检：生成一小段视频，再把它识别一遍，结果写进 selftest.log。"""
    import asyncio
    log = []
    out = os.path.join(core.OUT_DIR, "_selftest.mp4")
    try:
        info = asyncio.run(core.generate("Good morning, class.", out, mode="sentence",
                                         title="selftest", cue=False, translate=False))
        log.append("video ok  %s  %.1fs" % (os.path.basename(info["path"]), info["seconds"]))
    except Exception as e:  # noqa: BLE001
        log.append("video FAIL  %r" % (e,))
    try:
        core.get_model()
        sentences, lang = core.transcribe_audio(out)
        log.append("asr ok  %d sentences  lang=%s  device=%s" % (len(sentences), lang, core.MODEL_INFO))
    except Exception as e:  # noqa: BLE001
        log.append("asr FAIL  %r" % (e,))
    try:
        info2 = asyncio.run(core.generate("Good morning.", os.path.join(core.OUT_DIR, "_selftest_offline.mp4"),
                                          mode="sentence", title="offline", cue=False,
                                          translate=False, offline=True))
        log.append("offline ok  %.1fs" % info2["seconds"])
    except Exception as e:  # noqa: BLE001
        log.append("offline FAIL  %r" % (e,))
    finally:
        core.set_offline(False)
    with open(os.path.join(HERE, "selftest.log"), "w", encoding="utf-8") as f:
        f.write("\n".join(log) + "\n")
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(_selftest())
    try:
        main()
    except Exception:  # noqa: BLE001
        err = traceback.format_exc()
        with open(os.path.join(HERE, "error.log"), "w", encoding="utf-8") as f:
            f.write(err)
        try:
            import tkinter.messagebox as mb
            mb.showerror("启动失败", err[-800:] + "\n\n详细信息见：" + os.path.join(HERE, "error.log"))
        except Exception:  # noqa: BLE001
            pass
        raise
