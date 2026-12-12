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

        root.title("英语跟读视频生成器")
        root.geometry("940x780")
        root.minsize(880, 700)
        root.configure(bg="#f7f7f4")

        style = ttk.Style()
        try:
            style.theme_use("vista")
        except tk.TclError:
            pass
        style.configure("TLabel", background="#f7f7f4", font=("Microsoft YaHei UI", 10))
        style.configure("TFrame", background="#f7f7f4")
        style.configure("Title.TLabel", font=("Microsoft YaHei UI", 16, "bold"), foreground="#1f6b4f")
        style.configure("Hint.TLabel", foreground="#6e6e6e", font=("Microsoft YaHei UI", 9))
        style.configure("TButton", font=("Microsoft YaHei UI", 10))
        style.configure("Go.TButton", font=("Microsoft YaHei UI", 11, "bold"))

        head = ttk.Frame(root, padding=(18, 14, 18, 4))
        head.pack(fill="x")
        ttk.Label(head, text="英语跟读视频生成器", style="Title.TLabel").pack(side="left")
        ttk.Label(head, text="粘贴英文 → 自动配音 + 停顿 + 字幕", style="Hint.TLabel").pack(side="left", padx=14)

        body = ttk.Frame(root, padding=(18, 6, 18, 6))
        body.pack(fill="both", expand=True)

        self.text = tk.Text(body, height=11, wrap="word", font=("Consolas", 11), undo=True,
                            relief="solid", bd=1, bg="white")
        self.text.pack(fill="both", expand=True)
        self.text.insert("1.0", PLACEHOLDER)
        self.text.tag_configure("ph", foreground="#9a9a9a")
        self.text.tag_add("ph", "1.0", "end")
        self.text.bind("<FocusIn>", self._clear_placeholder)

        bar = ttk.Frame(body)
        bar.pack(fill="x", pady=(6, 0))
        ttk.Button(bar, text="打开 txt 文件", command=self.load_file).pack(side="left")
        ttk.Button(bar, text="导入音频/视频", command=self.import_audio).pack(side="left", padx=6)
        ttk.Button(bar, text="清空", command=self.clear_text).pack(side="left")
        ttk.Label(bar, text="标题", style="TLabel").pack(side="left", padx=(16, 4))
        self.title_var = tk.StringVar(value="跟读练习")
        ttk.Entry(bar, textvariable=self.title_var, width=22).pack(side="left")

        bar2 = ttk.Frame(body)
        bar2.pack(fill="x", pady=(4, 0))
        self.audio_label = ttk.Label(bar2, text="没有导入音频", style="Hint.TLabel")
        self.audio_label.pack(side="left")
        self.use_orig = tk.BooleanVar(value=False)
        self.orig_chk = ttk.Checkbutton(bar2, text="用原声（保留真人发音，切句加停顿）",
                                        variable=self.use_orig, state="disabled")
        self.orig_chk.pack(side="left", padx=12)

        opts = ttk.LabelFrame(root, text=" 参数 ", padding=(14, 8, 14, 10))
        opts.pack(fill="x", padx=18, pady=(8, 4))

        self.mode_var = tk.StringVar(value="自动识别")
        self.voice_var = tk.StringVar(value=VOICES[0][1])
        self.rate_var = tk.StringVar(value="正常语速")
        self.gap_var = tk.StringVar(value="1.4 倍（推荐）")
        self.repeat_var = tk.StringVar(value="1 次")
        self.cue_var = tk.BooleanVar(value=True)
        self.audio_var = tk.BooleanVar(value=False)

        row1 = ttk.Frame(opts)
        row1.pack(fill="x", pady=2)
        ttk.Label(row1, text="内容").pack(side="left")
        ttk.Combobox(row1, textvariable=self.mode_var, values=list(MODE_LABEL),
                     state="readonly", width=12).pack(side="left", padx=(4, 16))
        ttk.Label(row1, text="音色").pack(side="left")
        ttk.Combobox(row1, textvariable=self.voice_var, values=[v for _, v in VOICES],
                     state="readonly", width=26).pack(side="left", padx=(4, 16))
        ttk.Label(row1, text="语速").pack(side="left")
        ttk.Combobox(row1, textvariable=self.rate_var, values=list(RATE_LABEL),
                     state="readonly", width=10).pack(side="left", padx=4)

        row2 = ttk.Frame(opts)
        row2.pack(fill="x", pady=(8, 2))
        ttk.Label(row2, text="跟读停顿").pack(side="left")
        ttk.Combobox(row2, textvariable=self.gap_var, values=list(GAP_LABEL),
                     state="readonly", width=14).pack(side="left", padx=(4, 12))
        ttk.Label(row2, text="每句").pack(side="left")
        ttk.Combobox(row2, textvariable=self.repeat_var, values=["1 次", "2 次"],
                     state="readonly", width=5).pack(side="left", padx=(4, 12))
        ttk.Checkbutton(row2, text="报序号", variable=self.cue_var).pack(side="left", padx=(0, 10))
        self.translate_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(row2, text="自动翻中文", variable=self.translate_var).pack(side="left", padx=(0, 10))

        row3 = ttk.Frame(opts)
        row3.pack(fill="x", pady=(8, 2))
        self.offline_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(row3, text="离线模式（不联网）", variable=self.offline_var,
                        command=self._on_offline).pack(side="left")
        ttk.Label(row3, text="离线音色").pack(side="left", padx=(12, 4))
        self._piper_paths = core.list_piper_voices()
        self.offline_voice_var = tk.StringVar(
            value=(core.piper_label(self._piper_paths[0]) if self._piper_paths else "未安装"))
        self.voice_combo2 = ttk.Combobox(
            row3, textvariable=self.offline_voice_var,
            values=[core.piper_label(p) for p in self._piper_paths],
            state="disabled", width=26)
        self.voice_combo2.pack(side="left", padx=(0, 12))
        ttk.Checkbutton(row3, text="只出音频", variable=self.audio_var).pack(side="left")

        foot = ttk.Frame(root, padding=(18, 4, 18, 10))
        foot.pack(fill="x")
        self.go_btn = ttk.Button(foot, text="开始生成", style="Go.TButton", command=self.start)
        self.go_btn.pack(side="left", ipadx=18, ipady=6)
        self.stop_btn = ttk.Button(foot, text="停止", command=self.stop, state="disabled")
        self.stop_btn.pack(side="left", padx=8)
        self.open_btn = ttk.Button(foot, text="打开输出文件夹", command=self.open_output)
        self.open_btn.pack(side="left", padx=8)
        self.cache_btn = ttk.Button(foot, text="清理缓存", command=self.clear_cache)
        self.cache_btn.pack(side="left", padx=8)
        ttk.Button(foot, text="退出", command=root.destroy).pack(side="right")

        self.pb = ttk.Progressbar(root, mode="determinate", maximum=100)
        self.pb.pack(fill="x", padx=18, pady=(0, 4))
        self.status = ttk.Label(root, text="就绪。把课文或单词表粘到上面，点“开始生成”。（语音合成需要联网）",
                                style="Hint.TLabel")
        self.status.pack(fill="x", padx=18, pady=(0, 10))

        # 启动时探测一次网络：连不上就自动进离线模式
        try:
            if not core.net_ok(timeout=1.5):
                self.offline_var.set(True)
                self._on_offline()
        except Exception:
            pass

        root.after(200, self._poll)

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
