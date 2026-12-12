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
import queue
import threading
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
AOUT = 44100
FPS = 25
W, H = 1920, 1080

if getattr(sys, "frozen", False):
    HERE = os.path.dirname(sys.executable)
    LIB_DIR = os.path.join(HERE, "libs")
else:
    HERE = os.path.dirname(os.path.abspath(__file__))
    LIB_DIR = os.path.join(HERE, "libs")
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
    if OFFLINE_MODE:                       # 离线不做翻译，只出英文字幕
        return [""] * len(texts)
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
    if OFFLINE_MODE:                      # 离线：Piper / 系统语音
        try:
            got = await asyncio.to_thread(_offline_batch, [text], [rate], cancel)
            return got[0]
        except Exception as e:            # noqa: BLE001
            if not net_ok():              # 真离线且系统语音不可用：只能报错
                raise RuntimeError("离线语音不可用：%s（可以试试联网，或重装系统语音）" % e)
            print("离线语音不可用，改用在线语音：%s" % e)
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


# ------------------------------------------------------------------ 离线模式
OFFLINE_MODE = False
_SAPI_CACHE_SUFFIX = ".sapi.npy"


def set_offline(flag):
    global OFFLINE_MODE
    OFFLINE_MODE = bool(flag)
    return OFFLINE_MODE


def net_ok(host="speech.platform.bing.com", port=443, timeout=2.0):
    import socket
    try:
        socket.create_connection((host, port), timeout=timeout).close()
        return True
    except OSError:
        return False


_PS_SCRIPT = r"""
param([string]$Json)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$items = Get-Content -LiteralPath $Json -Raw -Encoding UTF8 | ConvertFrom-Json
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$all = @($synth.GetInstalledVoices() | Where-Object { $_.Enabled } | ForEach-Object { $_.VoiceInfo })
$en = @($all | Where-Object { $_.Culture.Name -like 'en*' } | ForEach-Object { $_.Name })
$zh = @($all | Where-Object { $_.Culture.Name -like 'zh*' } | ForEach-Object { $_.Name })
if ($en.Count -eq 0 -and $all.Count -gt 0) { $en = @($all[0].Name) }
$n = 0
foreach ($it in $items) {
    $isCJK = $it.text -match '[\u4e00-\u9fff]'
    if ($isCJK -and $zh.Count -gt 0) { $name = $zh[0] } else { $name = $en[$n % [Math]::Max(1, $en.Count)] }
    $n++
    try { $synth.SelectVoice($name) } catch { }
    $synth.Rate = [int]$it.rate
    $synth.SetOutputToWaveFile($it.out)
    $synth.Speak($it.text)
    $synth.SetOutputToNull()
}
$synth.Dispose()
"""


def _rate_to_sapi(rate):
    try:
        pct = int(str(rate).replace("%", "").replace("+", ""))
    except Exception:  # noqa: BLE001
        pct = 0
    return max(-10, min(10, int(round(pct / 5.0))))


def _sapi_batch(texts, rates, cancel=None):
    """用 Windows 自带语音（SAPI）离线合成，返回 float32@24k 列表。"""
    import json as _json
    import shutil as _shutil
    import subprocess as _subprocess

    out_dir = os.path.join(CACHE_ROOT, "sapi")
    os.makedirs(out_dir, exist_ok=True)
    results = [None] * len(texts)
    todo, tags = [], []
    for i, (t, r) in enumerate(zip(texts, rates)):
        tag = hashlib.sha1(("sapi|%s|%s" % (t, r)).encode("utf-8")).hexdigest()[:16]
        cf = os.path.join(CACHE_DIR, tag + _SAPI_CACHE_SUFFIX)
        try:
            if os.path.exists(cf):
                results[i] = np.load(cf)
                continue
        except Exception:  # noqa: BLE001
            pass
        todo.append({"text": t, "rate": _rate_to_sapi(r),
                     "out": os.path.join(out_dir, tag + ".wav")})
        tags.append((i, tag))

    if todo:
        exe = _shutil.which("powershell") or "powershell"
        ps_path = os.path.join(out_dir, "_sapi.ps1")
        json_path = os.path.join(out_dir, "_sapi.json")
        with open(ps_path, "w", encoding="utf-8-sig") as f:
            f.write(_PS_SCRIPT)
        with open(json_path, "w", encoding="utf-8") as f:
            _json.dump(todo, f, ensure_ascii=False)
        flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
        try:
            proc = _subprocess.run(
                [exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps_path,
                 "-Json", json_path],
                capture_output=True, timeout=600, creationflags=flags)
        except Exception as e:  # noqa: BLE001
            raise RuntimeError("离线语音失败：%s" % e)
        if proc.returncode != 0:
            raw = proc.stderr or b""
            msg = ""
            for enc in ("gbk", "utf-8"):
                try:
                    msg = raw.decode(enc)
                    break
                except Exception:  # noqa: BLE001
                    continue
            raise RuntimeError("离线语音失败：%s" % (msg or raw)[:300])

        for i, tag in tags:
            wav = os.path.join(out_dir, tag + ".wav")
            if not os.path.exists(wav) or os.path.getsize(wav) < 100:
                raise RuntimeError("离线语音没有生成音频（%s）" % os.path.basename(wav))
            audio = decode_audio_file(wav)
            try:
                np.save(os.path.join(CACHE_DIR, tag + _SAPI_CACHE_SUFFIX), audio)
            except Exception:  # noqa: BLE001
                pass
            results[i] = audio
            try:
                os.remove(wav)
            except OSError:
                pass

    return results


# ------------------------------------------------------------------ Piper 离线语音
PIPER_DIR = os.path.join(HERE, "models", "piper")
PIPER_MODEL = os.path.join(PIPER_DIR, "en_US-amy-medium.onnx")
_piper_voice = None


def _espeak_root():
    """espeak 的 C 库读不了中文路径，数据要放一份到纯英文目录。"""
    root = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "ShadowingVideo")
    dst = os.path.join(root, "espeak-ng-data")
    if os.path.isdir(dst) and len(os.listdir(dst)) > 10:
        return root
    src = os.path.join(LIB_DIR, "piper_tts", "espeak-ng-data")
    if not os.path.isdir(src):                 # 打包后：从包目录里找
        try:
            import piper_tts as _pt
            src = os.path.join(os.path.dirname(_pt.__file__), "espeak-ng-data")
        except Exception:  # noqa: BLE001
            pass
    if not os.path.isdir(src):
        return root
    import shutil as _shutil
    os.makedirs(root, exist_ok=True)
    if os.path.isdir(dst):
        _shutil.rmtree(dst, ignore_errors=True)
    _shutil.copytree(src, dst)
    return root


_piper_cache = {}
_piper_selected = None


def list_piper_voices():
    """models/piper 下所有可用的 .onnx（即所有离线音色）。"""
    if not os.path.isdir(PIPER_DIR):
        return []
    return [os.path.join(PIPER_DIR, f) for f in sorted(os.listdir(PIPER_DIR))
            if f.lower().endswith(".onnx")]


def piper_label(path):
    """en_US-amy-medium.onnx -> en_US-amy-medium"""
    return os.path.splitext(os.path.basename(path))[0]


def set_piper_model(path):
    """选一个离线音色（传 None 用默认）。"""
    global _piper_selected
    _piper_selected = path or None
    return _piper_selected


def _get_piper():
    path = _piper_selected or PIPER_MODEL
    if not os.path.exists(path):
        voices = list_piper_voices()
        if not voices:
            raise RuntimeError("没有找到离线语音模型：%s" % path)
        path = voices[0]
    if path not in _piper_cache:
        os.environ["ESPEAK_DATA_PATH"] = _espeak_root()
        from piper_tts import PiperVoice
        _piper_cache[path] = PiperVoice.load(path)
    return _piper_cache[path]


def _resample_i16(samples, src_rate, dst_rate=RATE):
    if src_rate == dst_rate:
        return samples.astype(np.float32) / 32768.0
    frame = av.AudioFrame.from_ndarray(samples.reshape(1, -1), format="s16", layout="mono")
    frame.sample_rate = src_rate
    rs = av.AudioResampler(format="flt", layout="mono", rate=dst_rate)
    outs = list(rs.resample(frame)) + list(rs.resample(None))
    return np.concatenate([o.to_ndarray().reshape(-1) for o in outs]).astype(np.float32)


def _piper_batch(texts, rates, cancel=None):
    """Piper 神经语音合成，返回 float32@24k 列表。"""
    voice = _get_piper()
    results = [None] * len(texts)
    for i, (text, rate) in enumerate(zip(texts, rates)):
        voice_name = piper_label(_piper_selected or PIPER_MODEL)
        tag = hashlib.sha1(("piper|%s|%s|%s" % (voice_name, text, rate)).encode("utf-8")).hexdigest()[:16]
        cf = os.path.join(CACHE_DIR, tag + ".piper.npy")
        if os.path.exists(cf):
            try:
                results[i] = np.load(cf)
                continue
            except Exception:  # noqa: BLE001
                pass
        try:
            pct = int(str(rate).replace("%", "").replace("+", "")) / 100.0
        except Exception:  # noqa: BLE001
            pct = 0.0
        length_scale = 1.0 - pct          # 语速 -15% -> 1.15（更慢）
        from piper_tts import SynthesisConfig
        chunks = list(voice.synthesize(text, syn_config=SynthesisConfig(length_scale=length_scale)))
        raw = b"".join(getattr(c, "audio_int16_bytes", b"") for c in chunks)
        if len(raw) < 200:
            raise RuntimeError("Piper 没有合成出音频：%r" % text[:30])
        src_rate = getattr(chunks[0], "sample_rate", 22050)
        audio = _resample_i16(np.frombuffer(raw, dtype=np.int16), src_rate)
        try:
            np.save(cf, audio)
        except Exception:  # noqa: BLE001
            pass
        results[i] = audio
    return results


def _offline_batch(texts, rates, cancel=None):
    """离线合成：优先 Piper，失败退回系统语音。"""
    try:
        return _piper_batch(texts, rates, cancel)
    except Exception as e:  # noqa: BLE001
        print("Piper 不可用，改用系统语音：%s" % e)
        return _sapi_batch(texts, rates, cancel)


def decode_audio_file(path):
    """任意音频文件（mp3/wav）→ float32 单声道 24k。"""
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
OFFLINE_INTRO = "Let's begin. Listen to each sentence, then read it aloud."
OFFLINE_OUTRO = "That's all for today. Try again without the subtitles."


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
    if OFFLINE_MODE:
        cue = False                      # 离线语音是英文，念不了“第 N 句”
    specs = [(OFFLINE_INTRO if OFFLINE_MODE else INTRO_TEXT, CN_VOICE, "+0%")]
    for i, (_kind, speaker, en, _zh) in enumerate(items, 1):
        if cue:
            specs.append(("%s句。" % cn_num(i), CN_VOICE, "+0%"))
        specs.append((en, voice_of(speaker), rate))
    specs.append((OFFLINE_OUTRO if OFFLINE_MODE else OUTRO_TEXT, CN_VOICE, "+0%"))
    if OFFLINE_MODE:
        try:
            got = await asyncio.to_thread(_offline_batch, [s[0] for s in specs],
                                          [s[2] for s in specs], cancel)
        except Exception as e:            # noqa: BLE001
            if not net_ok():
                raise
            print("系统语音不可用，改用在线语音：%s" % e)
            got = await _prefetch([synth(*s, cancel) for s in specs], 12)
    else:
        got = await _prefetch([synth(*s, cancel) for s in specs], 12)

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


# ------------------------------------------------------------------ 编码器选择
_ENCODER_FILE = os.path.join(CACHE_ROOT, "encoder.json")
_encoder_choice = None

ENCODER_OPTS = {
    "libx264": {"crf": "20", "preset": "veryfast", "tune": "stillimage",
                "profile": "high", "level": "4.0", "threads": "0"},
    "h264_nvenc": {"preset": "p5", "tune": "hq", "rc": "vbr", "cq": "21",
                   "b:v": "0", "profile": "high"},
}


def _bench_encoder(codec, n=24):
    """拿真实尺寸的纯色帧试编码，返回每帧毫秒。"""
    import tempfile
    img = np.full((H, W, 3), 240, dtype=np.uint8)
    path = os.path.join(CACHE_ROOT, "_enc_probe.mp4")
    os.makedirs(CACHE_ROOT, exist_ok=True)
    t = time.time()
    try:
        c = av.open(path, mode="w")
        s = c.add_stream(codec, rate=FPS)
        s.width, s.height = W, H
        s.pix_fmt = "yuv420p"
        s.time_base = Fraction(1, FPS)
        s.options = dict(ENCODER_OPTS[codec])
        for i in range(n):
            f = av.VideoFrame.from_ndarray(img, format="rgb24")
            f.pts = i
            for pkt in s.encode(f):
                c.mux(pkt)
        for pkt in s.encode():
            c.mux(pkt)
        c.close()
        return (time.time() - t) / n * 1000
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def pick_encoder():
    """返回 (编码器名, 每帧毫秒)。结果缓存，之后不再测。"""
    global _encoder_choice
    if _encoder_choice:
        return _encoder_choice
    try:
        with open(_ENCODER_FILE, encoding="utf-8") as f:
            data = json.load(f)
        if data.get("codec") in ENCODER_OPTS:
            _encoder_choice = (data["codec"], data.get("ms", 0))
            return _encoder_choice
    except Exception:  # noqa: BLE001
        pass

    best, best_ms = "libx264", None
    results = {}
    for codec in ("libx264", "h264_nvenc"):
        try:
            ms = _bench_encoder(codec)
            results[codec] = round(ms, 2)
            if best_ms is None or ms < best_ms:
                best, best_ms = codec, ms
        except Exception as e:  # noqa: BLE001
            print("编码器 %s 不可用：%s" % (codec, e))
    if best_ms is None:                     # 两个都失败，只能交给默认
        best, best_ms = "libx264", 0.0
    print("编码器选择：%s（%.1f ms/帧，对比：%s）" % (best, best_ms, results))
    _encoder_choice = (best, best_ms)
    try:
        with open(_ENCODER_FILE, "w", encoding="utf-8") as f:
            json.dump({"codec": best, "ms": round(best_ms, 2), "all": results}, f)
    except Exception:  # noqa: BLE001
        pass
    return _encoder_choice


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


# ---- 设计稿 1280x720 → 实际输出分辨率的缩放 ----
S = W / 1280.0
_DFONT = {}


def _sf(font):
    """把设计字号的字体换成实际字号。"""
    if S == 1.0 or font is None:
        return font
    key = id(font)
    f = _DFONT.get(key)
    if f is None:
        f = ImageFont.truetype(font.path, max(8, int(round(font.size * S))))
        _DFONT[key] = f
    return f


class ScaledDraw:
    """用 1280x720 的坐标调用，内部换算成实际像素。"""

    def __init__(self, draw):
        self.d = draw

    def _pts(self, xy):
        if xy and isinstance(xy[0], (int, float)):      # [x0, y0, x1, y1]
            return [v * S for v in xy]
        return [(x * S, y * S) for x, y in xy]           # [(x0, y0), (x1, y1)]

    def text(self, xy, text, font=None, fill=None, **kw):
        return self.d.text((xy[0] * S, xy[1] * S), text, font=_sf(font), fill=fill, **kw)

    def textlength(self, text, font=None, **kw):
        return self.d.textlength(text, font=_sf(font), **kw) / S

    def rectangle(self, xy, **kw):
        return self.d.rectangle(self._pts(xy), **kw)

    def rounded_rectangle(self, xy, radius=0, **kw):
        return self.d.rounded_rectangle(self._pts(xy), radius=radius * S, **kw)

    def line(self, xy, **kw):
        return self.d.line(self._pts(xy), **kw)

    def ellipse(self, xy, **kw):
        return self.d.ellipse(self._pts(xy), **kw)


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
    d = ScaledDraw(ImageDraw.Draw(img))
    d.rectangle([0, 0, 1280, 8], fill=GREEN)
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
    d.text((1280 - 80 - d.textlength(num, font=F_NUM), 66 if not spk else 152), num, font=F_NUM, fill=GRAY)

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
    d.rectangle([0, 720 - 6, int(1280 * done), 720], fill=(214, 226, 219))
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

    codec, _ms = pick_encoder()
    container = av.open(out_path, mode="w", options={"movflags": "+faststart"})
    vs = container.add_stream(codec, rate=FPS)
    vs.width, vs.height = W, H
    vs.pix_fmt = "yuv420p"
    vs.time_base = Fraction(1, FPS)
    vs.options = dict(ENCODER_OPTS[codec])
    aus = container.add_stream("aac", rate=AOUT)
    aus.layout = "stereo"
    aus.bit_rate = 128000
    aus.time_base = Fraction(1, AOUT)

    pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int16)
    src = av.AudioFrame.from_ndarray(pcm.reshape(1, -1), format="s16", layout="mono")
    src.sample_rate = RATE
    rs = av.AudioResampler(format="s16", layout="stereo", rate=AOUT)
    pts = 0
    for af in list(rs.resample(src)) + list(rs.resample(None)):
        af.pts = pts
        pts += af.samples
        for pkt in aus.encode(af):
            container.mux(pkt)

    static = {}
    static_arr = {}
    repeat_base = {}
    sec_cache = {}

    PBX, PBY, PBW, PBH = [int(round(v * S)) for v in (BAR_X, BAR_Y, BAR_W, BAR_H)]
    PSX, PSY, PSW, PSH = [int(round(v * S)) for v in (SEC_X, SEC_Y, SEC_W, SEC_H)]

    def sec_patch(n):
        if n not in sec_cache:
            im = Image.new("RGB", (PSW, PSH), BG)
            ImageDraw.Draw(im).text((0, 0), "%d s" % n, font=_sf(F_TAG), fill=ORANGE)
            sec_cache[n] = np.asarray(im).copy()
        return sec_cache[n]

    def repeat_array(it2, frac, color):
        key = (it2["idx"], it2["spk"])
        if key not in repeat_base:
            repeat_base[key] = np.asarray(render_line(it2, "repeat", 1.0, color)).copy()
        arr = repeat_base[key].copy()
        w = int(PBW * max(0.0, 1 - frac))
        arr[PBY:PBY + PBH, PBX:PBX + PBW, :] = ORANGE
        if w < PBW:
            arr[PBY:PBY + PBH, PBX + w:PBX + PBW, :] = LIGHT
        remain = int(it2["dur"] * (1 - frac) + 0.99)
        arr[PSY:PSY + PSH, PSX:PSX + PSW, :] = sec_patch(min(99, max(0, remain)))
        return arr

    total_items = max([t["idx"] for t in timeline if t.get("idx")] or [1])

    def frames():
        """按顺序产出 (帧号, RGB 数组)；在单独线程里跑，和编码重叠。"""
        idx = 0
        for it in timeline:
            f0 = int(round(it["start"] * FPS))
            f1 = int(round((it["start"] + it["dur"]) * FPS))
            for f in range(f0, f1):
                if idx >= n_frames:
                    return
                if cancel is not None and cancel.is_set():
                    raise RuntimeError("已取消")
                t = f / FPS
                kind = it["kind"]
                if kind == "card":
                    arr = np.asarray(card_in if it.get("card") == "intro" else card_out)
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
                yield idx, arr
                idx += 1
            if on_progress:
                on_progress(it["start"], total)

    # 渲染线程 + 编码主线程：渲染耗时和 x264 编码重叠，实测快 30% 以上
    q = queue.Queue(maxsize=6)

    def producer():
        try:
            for item in frames():
                q.put(item)
        except Exception as e:  # noqa: BLE001
            q.put(e)
        finally:
            q.put(None)

    worker = threading.Thread(target=producer, daemon=True)
    worker.start()
    try:
        while True:
            got = q.get()
            if got is None:
                break
            if isinstance(got, Exception):
                raise got
            idx, arr = got
            frame = av.VideoFrame.from_ndarray(arr, format="rgb24")
            frame.pts = idx
            for pkt in vs.encode(frame):
                container.mux(pkt)
    except Exception:
        container.close()
        raise
    worker.join(timeout=5)

    for pkt in vs.encode():
        container.mux(pkt)
    for pkt in aus.encode():
        container.mux(pkt)
    container.close()
    return total


def write_mp3(audio, path):
    pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int16)
    src = av.AudioFrame.from_ndarray(pcm.reshape(1, -1), format="s16", layout="mono")
    src.sample_rate = RATE
    rs = av.AudioResampler(format="s16", layout="stereo", rate=AOUT)
    chunks = [f.to_ndarray() for f in list(rs.resample(src)) + list(rs.resample(None))]
    inter = np.concatenate([c.reshape(-1) for c in chunks]).astype(np.int16)
    enc = lameenc.Encoder()
    enc.set_bit_rate(128)
    enc.set_in_sample_rate(AOUT)
    enc.set_channels(2)
    enc.set_quality(2)
    data = enc.encode(inter.tobytes())
    data += enc.flush()
    with open(path, "wb") as f:
        f.write(bytes(data))


# ------------------------------------------------------------------ 对外接口
async def generate(text, out_path, *, mode="auto", voice=None, voices=None,
                   rate="+0%", gap_factor=1.4, min_gap=2.6, repeats=1, cue=True,
                   audio_only=False, title=None, cancel=None,
                   on_stage=None, on_progress=None, translate=False, offline=None,
                   piper_model=None):
    if offline is not None:
        set_offline(offline)
    if piper_model:
        set_piper_model(piper_model)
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
MODEL_INFO = None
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


def _setup_cuda_dlls():
    """把 cuBLAS / cuDNN 所在目录加进 DLL 搜索路径（找不到就什么也不做）。"""
    import glob
    cands = []
    env = os.environ.get("SHADOW_CUDA_DIR")
    if not env:                       # 也支持在程序目录放一行 cuda_path.txt
        try:
            with open(os.path.join(HERE, "cuda_path.txt"), encoding="utf-8-sig") as f:
                env = f.readline().strip()
        except Exception:  # noqa: BLE001
            env = None
    if env:
        cands.append(env)
        envs = [env]
    else:
        envs = []
    base = HERE
    cands += [os.path.join(base, "cuda"),
              os.path.join(base, "cuda", "bin"),
              os.path.join(LIB_DIR, "nvidia", "cublas", "bin"),
              os.path.join(LIB_DIR, "nvidia", "cudnn", "bin")]
    for root in [os.path.join(base, "cuda"), LIB_DIR] + envs:
        cands += glob.glob(os.path.join(root, "nvidia", "*", "bin"))
    global _DLL_DIRS
    for d in cands:
        if not os.path.isdir(d):
            continue
        try:
            _DLL_DIRS.append(os.add_dll_directory(d))   # 句柄必须留着，否则目录会被移除
        except Exception:                      # noqa: BLE001
            pass
        os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
    return True


_cuda_dlls_ready = False
_DLL_DIRS = []


def whisper_device():
    """有 NVIDIA 显卡 + CUDA 运行库就用 CUDA，否则用 CPU。"""
    global _cuda_dlls_ready
    if os.environ.get("SHADOW_FORCE_CPU") == "1":
        return "cpu", "int8"
    if not _cuda_dlls_ready:
        try:
            _setup_cuda_dlls()
        except Exception:  # noqa: BLE001
            pass
        _cuda_dlls_ready = True
    try:
        import ctranslate2
        if ctranslate2.get_cuda_device_count() > 0:
            return "cuda", "float16"
    except Exception:  # noqa: BLE001
        pass
    return "cpu", "int8"


def get_model():
    global _model, MODEL_INFO
    if _model is None:
        from faster_whisper import WhisperModel
        threads = max(4, min(8, os.cpu_count() or 4))
        dev, ct = whisper_device()
        try:
            _model = WhisperModel(model_dir(), device=dev, compute_type=ct, cpu_threads=threads)
            if dev != "cpu":              # 试跑 1 秒静音，确认 CUDA 真能用（缺 cuBLAS 会在这里暴露）
                import numpy as _np
                list(_model.transcribe(_np.zeros(16000, dtype=_np.float32),
                                       language="en", beam_size=1)[0])
            MODEL_INFO = "%s/%s" % (dev, ct)
        except Exception as e:            # CUDA 不可用（缺 cuBLAS / cuDNN）就退回 CPU
            print("GPU 识别不可用（%s），改用 CPU" % e)
            _model = WhisperModel(model_dir(), device="cpu", compute_type="int8",
                                  cpu_threads=threads)
            MODEL_INFO = "cpu/int8"
        print("语音识别设备：%s" % MODEL_INFO)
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
    if OFFLINE_MODE:
        cue = False
    if cue:
        cue_texts = ["%s句。" % cn_num(i) for i in range(1, total + 1)]
        if OFFLINE_MODE:
            cues = await asyncio.to_thread(_offline_batch, cue_texts, ["+0%"] * len(cue_texts), cancel)
        else:
            cues = await _prefetch([synth(t, CN_VOICE, "+0%", cancel) for t in cue_texts], 12)
    else:
        cues = []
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
                              sentences=None, translate=False, offline=None,
                              piper_model=None):
    if offline is not None:
        set_offline(offline)
    if piper_model:
        set_piper_model(piper_model)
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
