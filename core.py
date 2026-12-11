# -*- coding: utf-8 -*-
"""跟读视频生成引擎：文本 -> 语音 -> 带字幕的跟读视频（含停顿）。

可以直接当命令行用：
    python core.py 文本.txt 输出.mp4 --mode sentence
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import sys
import time
from fractions import Fraction

import av
import lameenc
import numpy as np
from edge_tts import Communicate

RATE = 24000
FPS = 10
W, H = 1280, 720

if getattr(sys, "frozen", False):
    HERE = os.path.dirname(sys.executable)
else:
    HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_ROOT = os.path.join(HERE, "cache")          # 所有缓存
CACHE_DIR = os.path.join(CACHE_ROOT, "tts")       # 语音缓存
OUT_DIR = os.path.join(HERE, "生成的视频")         # 所有成品

VOICE_POOL = [
    "en-US-AriaNeural",
    "en-US-GuyNeural",
    "en-GB-SoniaNeural",
    "en-US-JennyNeural",
]
VOICE_INFO = {
    "en-US-AriaNeural": "Aria · 美音女声（活泼）",
    "en-US-JennyNeural": "Jenny · 美音女声（温和）",
    "en-US-GuyNeural": "Guy · 美音男声",
    "en-GB-SoniaNeural": "Sonia · 英音女声",
    "en-GB-RyanNeural": "Ryan · 英音男声",
    "en-AU-NatashaNeural": "Natasha · 澳音女声",
}
CN_VOICE = "zh-CN-XiaoxiaoNeural"
CN_NUMS = "一二三四五六七八九十"

ABBREV = re.compile(r"\b(Mr|Mrs|Ms|Dr|Prof|St|Sr|Jr|vs|etc|No|Fig|e\.g|i\.e|a\.m|p\.m|U\.S|U\.K)\.", re.I)


# ------------------------------------------------------------------ 翻译
TRANS_CACHE = os.path.join(CACHE_ROOT, "trans_cache.json")
_trans = None


def _load_trans():
    global _trans
    if _trans is None:
        try:
            with open(TRANS_CACHE, encoding="utf-8") as f:
                _trans = json.load(f)
        except Exception:  # noqa: BLE001
            _trans = {}
    return _trans


def _save_trans():
    try:
        os.makedirs(CACHE_ROOT, exist_ok=True)
        with open(TRANS_CACHE, "w", encoding="utf-8") as f:
            json.dump(_trans, f, ensure_ascii=False)
    except Exception:  # noqa: BLE001
        pass


def translate_one(text: str, timeout=15) -> str:
    """把一句英文翻成中文，失败返回空串。"""
    text = text.strip()
    if not text:
        return ""
    if CJK_RE.search(text):
        return text
    cache = _load_trans()
    key = "%s|zh-CN" % text
    if key in cache:
        return cache[key]
    import urllib.parse
    import urllib.request
    url = ("https://api.mymemory.translated.net/get?q=%s&langpair=en|zh-CN"
           % urllib.parse.quote(text[:480]))
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8", "ignore"))
        out = (data.get("responseData") or {}).get("translatedText") or ""
        out = re.sub(r"<[^>]+>", "", out).strip()
        if out and "MYMEMORY WARNING" not in out.upper():
            cache[key] = out
            return out
    except Exception:  # noqa: BLE001
        pass
    return ""


def translate_many(texts, on_progress=None, cancel=None):
    """并发翻译（3 路），保持顺序；失败的返回空串。"""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    out = [""] * len(texts)
    if not texts:
        return out
    done = 0
    with ThreadPoolExecutor(max_workers=3) as ex:
        futs = {ex.submit(translate_one, t): i for i, t in enumerate(texts)}
        for fut in as_completed(futs):
            i = futs[fut]
            try:
                out[i] = fut.result()
            except Exception:  # noqa: BLE001
                out[i] = ""
            done += 1
            if on_progress:
                on_progress(done, len(texts))
            if cancel is not None and cancel.is_set():
                break
    _save_trans()
    return out


# ------------------------------------------------------------------ 文本切分
def _split_sentences(line: str):
    """按句号/问号/叹号/分号切句，保护常见缩写。"""
    protected = ABBREV.sub(lambda m: m.group(0)[:-1] + "\u0000", line)
    parts = re.split(r"(?<=[.!?;])\s+(?=[\"'(\[]?[A-Za-z0-9])", protected)
    return [p.replace("\u0000", ".").strip() for p in parts if p.strip()]


DIALOGUE_RE = re.compile(r"^\s*([A-Za-z][A-Za-z .'\-]{0,24}?)\s*[:：]\s*(.+)$")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def parse_text(text: str, mode: str = "auto"):
    """返回 [(kind, speaker_or_None, english, chinese)]。

    kind: "line"；speaker: 对话角色（无则 None）；chinese: 译文（无则 ""）
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    rows = [r.strip() for r in text.split("\n")]

    if mode == "word":
        items = []
        for row in rows:
            if not row:
                continue
            for chunk in re.split(r"[,，;；/|]+", row):
                chunk = chunk.strip()
                if not chunk:
                    continue
                word, zh = _split_word(chunk)
                if word:
                    items.append(("line", None, word, zh))
        return items

    items = []
    for row in rows:
        if not row:
            continue
        m = DIALOGUE_RE.match(row)
        if m and len(m.group(2).split()) >= 1:
            speaker, body = m.group(1).strip(), m.group(2).strip()
        else:
            speaker, body = None, row
        zh_parts = []
        if CJK_RE.search(body):
            body, zh_parts = _peel_chinese(body)
        for sent in _split_sentences(body):
            items.append(("line", speaker, sent, " ".join(zh_parts)))
    if mode == "auto" and not items:
        return parse_text(text, "word")
    return items


def _split_word(chunk: str):
    m = re.match(r"^([A-Za-z][A-Za-z'’\-. ]*?)\s*(?:[-–—=:：]\s*)?([\u4e00-\u9fff].*)$", chunk)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    if CJK_RE.search(chunk):
        zh = chunk[CJK_RE.search(chunk).start():].strip()
        en = chunk[:CJK_RE.search(chunk).start()].strip(" -–—=:：")
        return en, zh
    return chunk, ""


def _peel_chinese(body: str):
    idx = CJK_RE.search(body)
    if not idx:
        return body, []
    en = body[:idx.start()].strip(" -–—:：,，")
    zh = body[idx.start():].strip()
    return en, [zh]


def cn_num(n: int) -> str:
    if n <= 10:
        return CN_NUMS[n - 1]
    if n < 20:
        return "十" + CN_NUMS[n - 11]
    return str(n)


# ------------------------------------------------------------------ 语音
_cache: dict = {}


def decode_mp3(path):
    chunks = []
    with av.open(path) as container:
        stream = container.streams.audio[0]
        rs = av.AudioResampler(format="flt", layout="mono", rate=RATE)
        for frame in container.decode(stream):
            for out in rs.resample(frame):
                chunks.append(out.to_ndarray())
        for out in rs.resample(None):
            chunks.append(out.to_ndarray())
    return np.concatenate([c.reshape(-1) for c in chunks]).astype(np.float32)


async def synth(text: str, voice: str, rate: str = "+0%", cancel=None):
    key = (text, voice, rate)
    if key in _cache:
        return _cache[key]
    os.makedirs(CACHE_DIR, exist_ok=True)
    tag = hashlib.sha1(("%s|%s|%s" % key).encode("utf-8")).hexdigest()[:16]
    cf = os.path.join(CACHE_DIR, tag + ".npy")
    if os.path.exists(cf):
        try:
            audio = np.load(cf)
            _cache[key] = audio
            return audio
        except Exception:  # noqa: BLE001
            pass
    tmp = os.path.join(CACHE_DIR, tag + ".mp3")
    last = None
    for attempt in range(4):
        if cancel is not None and cancel.is_set():
            raise RuntimeError("已取消")
        try:
            await Communicate(text, voice, rate=rate).save(tmp)
            audio = decode_mp3(tmp)
            try:
                os.remove(tmp)
            except OSError:
                pass
            np.save(cf, audio)
            _cache[key] = audio
            return audio
        except Exception as e:  # noqa: BLE001
            last = e
            await asyncio.sleep(1.5 + 2 * attempt)
    raise RuntimeError("语音合成失败：%s（%r）" % (last, text[:40]))


def sil(sec: float):
    return np.zeros(max(0, int(RATE * sec)), dtype=np.float32)


async def _prefetch(coros, limit=6):
    """并发执行语音合成，最多 limit 路同时进行。"""
    sem = asyncio.Semaphore(limit)

    async def run(c):
        async with sem:
            return await c

    return await asyncio.gather(*[run(c) for c in coros])


INTRO_TEXT = "现在开始跟读。每一句读完后，请你大声跟读一遍。"
OUTRO_TEXT = "跟读结束。可以再听一遍，试着不看字幕。"


# ------------------------------------------------------------------ 时间轴
async def build_timeline(items, *, title="跟读练习", rate="+0%", voices=None,
                         gap_factor=1.4, min_gap=2.6, repeats=1, cue=True,
                         cancel=None, on_progress=None):
    voices = voices or VOICE_POOL
    voice_map = {}
    for _kind, speaker, _en, _zh in items:
        if speaker and speaker not in voice_map:
            voice_map[speaker] = voices[len(voice_map) % len(voices)]
    single_voice = voices[0]

    def voice_of(speaker):
        return voice_map.get(speaker, single_voice) if speaker else single_voice

    # 先把所有语音合成并发跑起来，再按顺序拼时间轴
    jobs = [synth(INTRO_TEXT, CN_VOICE, "+0%", cancel)]
    for i, (_kind, speaker, en, _zh) in enumerate(items, 1):
        if cue:
            jobs.append(synth("%s句。" % cn_num(i), CN_VOICE, "+0%", cancel))
        jobs.append(synth(en, voice_of(speaker), rate, cancel))
    jobs.append(synth(OUTRO_TEXT, CN_VOICE, "+0%", cancel))
    got = await _prefetch(jobs, 12)

    timeline, chunks = [], []
    cursor = 0.0

    def add(audio, **meta):
        nonlocal cursor
        timeline.append(dict(meta, start=cursor, dur=len(audio) / RATE))
        chunks.append(audio)
        cursor += len(audio) / RATE

    add(sil(0.5), kind="card", card="intro")
    add(got[0], kind="card", card="intro")
    add(sil(0.8), kind="card", card="intro")

    total = len(items)
    ptr = 1
    for i, (_kind, speaker, en, zh) in enumerate(items, 1):
        if cancel is not None and cancel.is_set():
            raise RuntimeError("已取消")
        meta = dict(idx=i, spk=speaker or "", en=en, zh=zh, title=title)
        if cue:
            add(got[ptr], kind="cue", **meta)
            ptr += 1
            add(sil(0.25), kind="gap", **meta)
        line = got[ptr]
        ptr += 1
        for _r in range(max(1, repeats)):
            add(line, kind="line", **meta)
            if _r < repeats - 1:
                add(sil(0.45 + 0.15 * min(len(en) / 40, 1)), kind="gap", **meta)
        d = len(line) / RATE
        add(sil(max(min_gap, d * gap_factor)), kind="repeat", **meta)
        if on_progress:
            on_progress(i, total)

    add(sil(0.6), kind="card", card="outro")
    add(got[-1], kind="card", card="outro")
    add(sil(1.0), kind="card", card="outro")
    return timeline, np.concatenate(chunks)


# ------------------------------------------------------------------ 画面
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

FONT_DIR = r"C:\Windows\Fonts"
F_EN = ImageFont.truetype(os.path.join(FONT_DIR, "arialbd.ttf"), 46)
F_BIG = ImageFont.truetype(os.path.join(FONT_DIR, "arialbd.ttf"), 68)
F_ZH_MAIN = ImageFont.truetype(os.path.join(FONT_DIR, "msyhbd.ttc"), 42)
F_ZH = ImageFont.truetype(os.path.join(FONT_DIR, "msyh.ttc"), 30)
F_CHIP = ImageFont.truetype(os.path.join(FONT_DIR, "msyhbd.ttc"), 30)
F_TAG = ImageFont.truetype(os.path.join(FONT_DIR, "msyh.ttc"), 22)
F_NUM = ImageFont.truetype(os.path.join(FONT_DIR, "arialbd.ttf"), 24)
F_TITLE = ImageFont.truetype(os.path.join(FONT_DIR, "arialbd.ttf"), 54)
F_ZH_TITLE = ImageFont.truetype(os.path.join(FONT_DIR, "msyhbd.ttc"), 48)
F_TITLE_ZH = ImageFont.truetype(os.path.join(FONT_DIR, "msyhbd.ttc"), 32)

BG = (250, 250, 247)
INK = (26, 26, 26)
GRAY = (110, 110, 110)
LIGHT = (225, 226, 220)
GREEN = (31, 107, 79)
PALETTE = [(31, 107, 79), (46, 92, 138), (165, 75, 30), (94, 60, 130)]
ORANGE = (198, 122, 26)

# 倒计时条 / 秒数的绘制位置（render_line 与快速合成共用）
BAR_X, BAR_Y, BAR_W, BAR_H = 320, 517, 500, 12
SEC_X, SEC_Y, SEC_W, SEC_H = 828, 503, 64, 32


def wrap(draw, text, font, max_w):
    words, lines, cur = text.split(), [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if draw.textlength(trial, font=font) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines or [""]


def wrap_cjk(draw, text, font, max_w):
    lines, cur = [], ""
    for ch in text:
        trial = cur + ch
        if draw.textlength(trial, font=font) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = ch
    if cur:
        lines.append(cur)
    return lines or [""]


def _base():
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 8], fill=GREEN)
    return img, d


def render_card(title, sub="", foot=""):
    img, d = _base()
    font = F_ZH_TITLE if CJK_RE.search(title) else F_TITLE
    d.text((80, 246), title[:30], font=font, fill=GREEN)
    if sub:
        d.text((80, 328), sub[:40], font=F_TITLE_ZH, fill=INK)
    if foot:
        d.text((80, 404), foot, font=F_ZH, fill=GRAY)
    return img


def render_line(item, state, frac=0.0, color=GREEN):
    img, d = _base()
    spk, en, zh, title = item["spk"], item["en"], item["zh"], item.get("title", "")
    if spk:
        label = spk
        tw = d.textlength(label, font=F_CHIP)
        d.rounded_rectangle([80, 62, 80 + max(tw + 48, 150), 122], radius=14, fill=color)
        d.text((104, 74), label, font=F_CHIP, fill=(255, 255, 255))
        d.text((80, 150), title[:46], font=F_TAG, fill=GRAY)
    else:
        d.text((80, 62), title[:46], font=F_TAG, fill=GRAY)

    num = "%02d / %02d" % (item["idx"], item.get("total", item["idx"]))
    d.text((W - 80 - d.textlength(num, font=F_NUM), 66 if not spk else 152), num, font=F_NUM, fill=GRAY)

    if CJK_RE.search(en):
        font_main = F_ZH_MAIN
        lines = wrap_cjk(d, en, font_main, 1120)
        step = 62
    else:
        font_main = F_BIG if d.textlength(en, font=F_BIG) <= 1120 else F_EN
        lines = wrap(d, en, font_main, 1120)
        step = 62 if font_main is F_EN else 84
    y = {1: 302, 2: 262}.get(len(lines), 228)
    for ln in lines:
        d.text((80, y), ln, font=font_main, fill=INK if state != "cue" else (150, 150, 150))
        y += step
    if zh:
        d.text((82, y + 22), zh[:60], font=F_ZH, fill=GRAY)

    if state == "cue":
        text, pill = "请准备", (120, 120, 120)
    elif state == "line":
        text, pill = "正在朗读", color
    else:
        text, pill = "轮到你读", ORANGE
    pw = d.textlength(text, font=F_CHIP)
    d.rounded_rectangle([80, 498, 80 + pw + 44, 550], radius=12, fill=pill)
    d.text((102, 506), text, font=F_CHIP, fill=(255, 255, 255))

    if state == "repeat":
        bx, by, bw, bh = BAR_X, BAR_Y, BAR_W, BAR_H
        remain = max(0.0, item["dur"] * (1 - frac))
        d.rounded_rectangle([bx, by, bx + bw, by + bh], radius=6, fill=LIGHT)
        d.rounded_rectangle([bx, by, bx + bw * max(0.0, 1 - frac), by + bh], radius=6, fill=ORANGE)
        d.text((SEC_X, SEC_Y), "%d s" % int(remain + 0.99), font=F_TAG, fill=ORANGE)

    done = (item["idx"] - 1) / max(1, item.get("total", 1) * 1.0)
    d.rectangle([0, H - 6, int(W * done), H], fill=(214, 226, 219))
    return img


# ------------------------------------------------------------------ 渲染
def encode_video(timeline, audio, out_path, *, title="跟读练习", cancel=None,
                 on_progress=None):
    total = timeline[-1]["start"] + timeline[-1]["dur"]
    n_frames = int(total * FPS)
    colors = {}
    speakers = [t["spk"] for t in timeline if t.get("spk")]
    for s in speakers:
        if s not in colors:
            colors[s] = PALETTE[len(colors) % len(PALETTE)]

    card_in = render_card(title[:30], "跟读视频", "先听一句，再跟着读一遍。每句读完后会停顿。")
    card_out = render_card("Well done!", "跟读结束，再见！", "试着不看字幕再读一遍。")

    container = av.open(out_path, mode="w")
    vs = container.add_stream("libx264", rate=FPS)
    vs.width, vs.height = W, H
    vs.pix_fmt = "yuv420p"
    vs.time_base = Fraction(1, FPS)
    vs.options = {"crf": "26", "preset": "ultrafast", "tune": "stillimage", "threads": "0"}
    aus = container.add_stream("aac", rate=RATE)
    aus.layout = "mono"
    aus.bit_rate = 96000
    aus.time_base = Fraction(1, RATE)

    pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int16)
    step = 1024
    for i in range(0, len(pcm), step):
        chunk = pcm[i:i + step]
        if len(chunk) < step:
            chunk = np.pad(chunk, (0, step - len(chunk)))
        af = av.AudioFrame.from_ndarray(chunk.reshape(1, -1), format="s16", layout="mono")
        af.sample_rate = RATE
        af.pts = i
        for pkt in aus.encode(af):
            container.mux(pkt)

    static = {}
    static_arr = {}
    repeat_base = {}
    sec_cache = {}

    def sec_patch(n):
        if n not in sec_cache:
            im = Image.new("RGB", (SEC_W, SEC_H), BG)
            ImageDraw.Draw(im).text((0, 0), "%d s" % n, font=F_TAG, fill=ORANGE)
            sec_cache[n] = np.asarray(im).copy()
        return sec_cache[n]

    def repeat_array(it2, frac, color):
        key = (it2["idx"], it2["spk"])
        if key not in repeat_base:
            repeat_base[key] = np.asarray(render_line(it2, "repeat", 1.0, color)).copy()
        arr = repeat_base[key].copy()
        w = int(BAR_W * max(0.0, 1 - frac))
        arr[BAR_Y:BAR_Y + BAR_H, BAR_X:BAR_X + BAR_W, :] = ORANGE
        if w < BAR_W:
            arr[BAR_Y:BAR_Y + BAR_H, BAR_X + w:BAR_X + BAR_W, :] = LIGHT
        remain = int(it2["dur"] * (1 - frac) + 0.99)
        arr[SEC_Y:SEC_Y + SEC_H, SEC_X:SEC_X + SEC_W, :] = sec_patch(min(99, max(0, remain)))
        return arr

    idx = 0
    total_items = max([t["idx"] for t in timeline if t.get("idx")] or [1])
    for it in timeline:
        f0 = int(round(it["start"] * FPS))
        f1 = int(round((it["start"] + it["dur"]) * FPS))
        for f in range(f0, f1):
            if idx >= n_frames:
                break
            t = f / FPS
            kind = it["kind"]
            if kind == "card":
                img = card_in if it.get("card") == "intro" else card_out
                arr = np.asarray(img)
            else:
                state = {"cue": "cue", "gap": "cue", "line": "line", "repeat": "repeat"}[kind]
                it2 = dict(it, total=total_items)
                color = colors.get(it.get("spk"), GREEN)
                if state == "repeat":
                    arr = repeat_array(it2, (t - it["start"]) / max(it["dur"], 0.001), color)
                else:
                    key = (it["idx"], state)
                    if key not in static_arr:
                        static[key] = render_line(it2, state, 0.0, color)
                        static_arr[key] = np.asarray(static[key])
                    arr = static_arr[key]
            frame = av.VideoFrame.from_ndarray(arr, format="rgb24")
            frame.pts = idx
            for pkt in vs.encode(frame):
                container.mux(pkt)
            idx += 1
        if cancel is not None and cancel.is_set():
            container.close()
            raise RuntimeError("已取消")
        if on_progress:
            on_progress(it["start"], total)

    for pkt in vs.encode():
        container.mux(pkt)
    for pkt in aus.encode():
        container.mux(pkt)
    container.close()
    return total


def write_mp3(audio, path):
    enc = lameenc.Encoder()
    enc.set_bit_rate(64)
    enc.set_in_sample_rate(RATE)
    enc.set_channels(1)
    enc.set_quality(2)
    data = enc.encode((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())
    data += enc.flush()
    with open(path, "wb") as f:
        f.write(bytes(data))


# ------------------------------------------------------------------ 对外接口
async def generate(text, out_path, *, mode="auto", voice=None, voices=None,
                   rate="+0%", gap_factor=1.4, min_gap=2.6, repeats=1, cue=True,
                   audio_only=False, title=None, cancel=None,
                   on_stage=None, on_progress=None, translate=False):
    items = parse_text(text, mode)
    if not items:
        raise ValueError("没有识别到可朗读的英文内容，请检查输入。")
    parent = os.path.dirname(os.path.abspath(out_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    title = title or "跟读练习"
    # 翻译和配音互不依赖：翻译放到后台线程，和语音合成同时跑
    tr_task = None
    need = [i for i, it in enumerate(items) if not it[3] and it[2]] if translate else []
    if need:
        tr_task = asyncio.create_task(
            asyncio.to_thread(translate_many, [items[i][2] for i in need], None, cancel))
    if on_stage:
        on_stage("正在合成语音…")
    timeline, audio = await build_timeline(
        items, title=title, rate=rate,
        voices=voices or ([voice] if voice else VOICE_POOL),
        gap_factor=gap_factor, min_gap=min_gap, repeats=repeats, cue=cue,
        cancel=cancel, on_progress=on_progress)
    if tr_task is not None:
        try:
            zh_list = await tr_task
            mapping = {items[i][2]: z for i, z in zip(need, zh_list) if z}
            for t in timeline:
                if t.get("idx") and not t.get("zh"):
                    t["zh"] = mapping.get(t.get("en", ""), "")
        except Exception:  # noqa: BLE001
            pass
    if audio_only:
        write_mp3(audio, out_path)
        return {"items": len(items), "seconds": len(audio) / RATE, "path": out_path}
    if on_stage:
        on_stage("正在渲染视频…")
    seconds = encode_video(timeline, audio, out_path, title=title, cancel=cancel)
    return {"items": len(items), "seconds": seconds, "path": out_path}


# ------------------------------------------------------------------ 导入音频
_model = None
_asr_cache: dict = {}


def model_dir():
    """models 下找到任意一个可用的模型目录（base / small / small.en …）。"""
    root = os.path.join(HERE, "models")
    for name in ("base", "small", "medium"):
        p = os.path.join(root, name)
        if os.path.exists(os.path.join(p, "model.bin")):
            return p
    if os.path.isdir(root):
        for name in sorted(os.listdir(root)):
            p = os.path.join(root, name)
            if os.path.exists(os.path.join(p, "model.bin")):
                return p
    return os.path.join(root, "base")


def get_model():
    global _model
    if _model is None:
        from faster_whisper import WhisperModel
        threads = max(4, min(8, os.cpu_count() or 4))
        _model = WhisperModel(model_dir(), device="cpu", compute_type="int8", cpu_threads=threads)
    return _model


def decode_any(path, rate):
    chunks = []
    with av.open(path) as container:
        stream = container.streams.audio[0]
        rs = av.AudioResampler(format="flt", layout="mono", rate=rate)
        for frame in container.decode(stream):
            for out in rs.resample(frame):
                chunks.append(out.to_ndarray())
        for out in rs.resample(None):
            chunks.append(out.to_ndarray())
    if not chunks:
        raise ValueError("这个文件里没有找到声音。")
    return np.concatenate([c.reshape(-1) for c in chunks]).astype(np.float32)


SENT_END = re.compile(r"[.!?;。！？；]$")


def _group_sentences(words, max_words=24):
    groups, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        txt = w["t"].strip()
        nxt = words[i + 1]["t"].strip() if i + 1 < len(words) else ""
        nxt_cap = bool(nxt) and (nxt[0].isupper() or nxt[0] in "\"'“《（(")
        soft_break = txt.endswith((",", ";", "，", "；")) and len(cur) >= 10
        if SENT_END.search(txt) and (nxt_cap or i + 1 == len(words) or len(cur) >= 6):
            groups.append(cur)
            cur = []
        elif (len(cur) >= max_words and soft_break) or len(cur) >= max_words + 10:
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    out = []
    for g in groups:
        text = "".join(w["t"] for w in g).strip()
        text = re.sub(r"\s+", " ", text)
        if not text:
            continue
        out.append({"text": text, "start": max(0.0, g[0]["a"] - 0.15), "end": g[-1]["b"] + 0.3})
    for i in range(1, len(out)):
        prev_end = out[i - 1]["end"]
        if out[i]["start"] < prev_end + 0.05:
            out[i]["start"] = prev_end + 0.05
        if out[i]["end"] < out[i]["start"] + 0.3:
            out[i]["end"] = out[i]["start"] + 0.3
    return out


def transcribe_audio(path, on_progress=None, cancel=None):
    key = (os.path.abspath(path), os.path.getmtime(path), os.path.getsize(path))
    if key in _asr_cache:
        return _asr_cache[key]
    model = get_model()
    audio = decode_any(path, 16000)
    segs, info = model.transcribe(
        audio, beam_size=5, vad_filter=True, word_timestamps=True,
        condition_on_previous_text=False, temperature=[0.0, 0.2, 0.4])
    words = []
    total = max(1.0, info.duration or len(audio) / 16000.0)
    for s in segs:
        if cancel is not None and cancel.is_set():
            raise RuntimeError("已取消")
        for w in (s.words or []):
            words.append({"t": w.word, "a": w.start, "b": w.end})
        if on_progress:
            on_progress(min(0.99, (s.end or 0) / total))
    sentences = _group_sentences(words)
    _asr_cache[key] = (sentences, info.language)
    return sentences, info.language


async def build_timeline_original(items, full_audio, *, title="跟读练习",
                                  gap_factor=1.4, min_gap=2.6, repeats=1, cue=True,
                                  cancel=None, on_progress=None):
    timeline, chunks = [], []
    cursor = 0.0

    def add(audio, **meta):
        nonlocal cursor
        timeline.append(dict(meta, start=cursor, dur=len(audio) / RATE))
        chunks.append(audio)
        cursor += len(audio) / RATE

    add(sil(0.5), kind="card", card="intro")
    add(await synth(INTRO_TEXT, CN_VOICE, "+0%", cancel), kind="card", card="intro")
    add(sil(0.8), kind="card", card="intro")

    total = len(items)
    cues = await _prefetch([synth("%s句。" % cn_num(i), CN_VOICE, "+0%", cancel)
                            for i in range(1, total + 1)], 12) if cue else []
    for i, (text, a, b, zh) in enumerate(items, 1):
        seg = full_audio[max(0, int(a * RATE)):max(0, int(b * RATE))]
        if len(seg) < RATE * 0.3:
            continue
        meta = dict(idx=i, spk="", en=text, zh=zh or "", title=title)
        if cue:
            add(cues[i - 1], kind="cue", **meta)
            add(sil(0.25), kind="gap", **meta)
        for _ in range(max(1, repeats)):
            add(seg, kind="line", **meta)
        add(sil(max(min_gap, len(seg) / RATE * gap_factor)), kind="repeat", **meta)
        if on_progress:
            on_progress(i, total)

    add(sil(0.6), kind="card", card="outro")
    add(await synth(OUTRO_TEXT, CN_VOICE, "+0%", cancel), kind="card", card="outro")
    add(sil(1.0), kind="card", card="outro")
    return timeline, np.concatenate(chunks)


async def generate_from_audio(audio_path, out_path, *, title=None, gap_factor=1.4,
                              min_gap=2.6, repeats=1, cue=True, audio_only=False,
                              cancel=None, on_stage=None, on_progress=None,
                              sentences=None, translate=False):
    parent = os.path.dirname(os.path.abspath(out_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    if sentences is None:
        if on_stage:
            on_stage("正在识别语音（第一次会慢一点）…")
        sentences, _lang = transcribe_audio(audio_path, cancel=cancel)
    if not sentences:
        raise ValueError("没有识别到语音内容。")
    sentences = [dict(s) for s in sentences]
    full = decode_any(audio_path, RATE)
    title = title or os.path.splitext(os.path.basename(audio_path))[0]

    # 翻译与音轨构建并行：字幕晚一点补上不影响声音
    tr_task = None
    need = [s for s in sentences if not s.get("zh")] if translate else []
    if need:
        tr_task = asyncio.create_task(
            asyncio.to_thread(translate_many, [s["text"] for s in need], None, cancel))

    if on_stage:
        on_stage("已切分 %d 句，正在准备音轨…" % len(sentences))
    items = [(s["text"], s["start"], s["end"], s.get("zh", "")) for s in sentences]
    timeline, audio = await build_timeline_original(
        items, full, title=title, gap_factor=gap_factor, min_gap=min_gap,
        repeats=repeats, cue=cue, cancel=cancel, on_progress=on_progress)
    if tr_task is not None:
        try:
            zh_list = await tr_task
            mapping = {s["text"]: z for s, z in zip(need, zh_list) if z}
            for t in timeline:
                if t.get("idx") and not t.get("zh"):
                    t["zh"] = mapping.get(t.get("en", ""), "")
        except Exception:  # noqa: BLE001
            pass
    if audio_only:
        write_mp3(audio, out_path)
        return {"items": len(items), "seconds": len(audio) / RATE, "path": out_path}
    if on_stage:
        on_stage("正在渲染视频…")
    seconds = encode_video(timeline, audio, out_path, title=title, cancel=cancel)
    return {"items": len(items), "seconds": seconds, "path": out_path}


def main(argv=None):
    ap = argparse.ArgumentParser(description="英语跟读视频生成器")
    ap.add_argument("input", help="txt 文件、音频文件，或直接给一段文本")
    ap.add_argument("output", nargs="?", default=None, help="输出 mp4/mp3 路径")
    ap.add_argument("--mode", default="auto", choices=["auto", "sentence", "word"])
    ap.add_argument("--voice", default=None)
    ap.add_argument("--rate", default="+0%")
    ap.add_argument("--gap", type=float, default=1.4, help="停顿倍数")
    ap.add_argument("--min-gap", type=float, default=2.6)
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--no-cue", action="store_true")
    ap.add_argument("--translate", action="store_true", help="自动翻译成中文")
    ap.add_argument("--audio", action="store_true", help="只出 mp3")
    a = ap.parse_args(argv)

    if os.path.exists(a.input):
        AUDIO_EXT = (".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus",
                     ".mp4", ".mov", ".mkv", ".avi", ".webm")
        if a.input.lower().endswith(AUDIO_EXT):
            source_audio = a.input
            title = os.path.splitext(os.path.basename(a.input))[0]
            text = None
        else:
            source_audio = None
            text = open(a.input, encoding="utf-8", errors="ignore").read()
            title = os.path.splitext(os.path.basename(a.input))[0]
    else:
        source_audio = None
        text = a.input
        title = "跟读练习"
    os.makedirs(OUT_DIR, exist_ok=True)
    out = a.output or os.path.join(OUT_DIR, "跟读_%s.%s" % (title, "mp3" if a.audio else "mp4"))

    async def run():
        common = dict(gap_factor=a.gap, min_gap=a.min_gap, repeats=a.repeats,
                      cue=not a.no_cue, audio_only=a.audio, title=title,
                      translate=a.translate,
                      on_stage=lambda s: print(s, flush=True),
                      on_progress=lambda i, n: print("  %d/%d" % (i, n), flush=True) if i % 5 == 0 else None)
        if source_audio:
            return await generate_from_audio(source_audio, out, **common)
        return await generate(text, out, mode=a.mode, voice=a.voice, rate=a.rate, **common)

    info = asyncio.run(run())
    print("完成：%s（%d 句，%.0f 秒）" % (info["path"], info["items"], info["seconds"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
