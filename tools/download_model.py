# -*- coding: utf-8 -*-
"""下载 faster-whisper 的语音识别模型（默认 base，约 145MB）。

用法：
    python tools/download_model.py            # 下载到 models/base
    python tools/download_model.py small      # 下 small 模型（更准，约 484MB）

优先走 hf-mirror（国内可达），失败再试 huggingface.co。
"""
import os
import sys
import time
import urllib.request

MIRRORS = [
    "https://hf-mirror.com/Systran/{repo}/resolve/main/{name}",
    "https://huggingface.co/Systran/{repo}/resolve/main/{name}",
]
FILES = ["config.json", "model.bin", "tokenizer.json", "vocabulary.txt"]

PIPER_BASE = "https://hf-mirror.com/rhasspy/piper-voices/resolve/main/en/en_US/amy/medium/"
PIPER_FILES = ["en_US-amy-medium.onnx", "en_US-amy-medium.onnx.json"]

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def fetch(url, dest, tries=6):
    for attempt in range(1, tries + 1):
        have = os.path.getsize(dest) if os.path.exists(dest) else 0
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        if have:
            req.add_header("Range", "bytes=%d-" % have)
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                total = r.headers.get("Content-Length")
                total = int(total) + have if total else None
                mode = "ab" if have and r.status == 206 else "wb"
                if mode == "wb":
                    have = 0
                with open(dest, mode) as f:
                    while True:
                        chunk = r.read(1 << 16)
                        if not chunk:
                            break
                        f.write(chunk)
                if total and os.path.getsize(dest) < total:
                    raise IOError("只收到 %d/%d 字节" % (os.path.getsize(dest), total))
            print("  OK %-16s %10d 字节" % (os.path.basename(dest), os.path.getsize(dest)), flush=True)
            return True
        except Exception as e:  # noqa: BLE001
            print("  重试 %d：%s（%s）" % (attempt, os.path.basename(dest), e), flush=True)
            time.sleep(2 * attempt)
    return False


def main():
    size = sys.argv[1] if len(sys.argv) > 1 else "base"
    repo = "faster-whisper-%s" % size
    out = os.path.join(HERE, "models", size.split(".")[0] if size.endswith(".en") else size)
    os.makedirs(out, exist_ok=True)
    print("下载 %s 到 %s" % (repo, out))
    ok = True
    for name in FILES:
        dest = os.path.join(out, name)
        if os.path.exists(dest) and os.path.getsize(dest) > 0 and name != "model.bin":
            continue
        for mi, mirror in enumerate(MIRRORS):
            if fetch(mirror.format(repo=repo, name=name), dest):
                break
            if mi == len(MIRRORS) - 1:
                ok = False
    # 离线语音（Piper）音色
    pdir = os.path.join(HERE, "models", "piper")
    os.makedirs(pdir, exist_ok=True)
    print("下载离线语音（Piper，约 60MB）…")
    for name in PIPER_FILES:
        dest = os.path.join(pdir, name)
        if os.path.exists(dest) and os.path.getsize(dest) > 1000:
            continue
        ok2 = False
        for mirror in MIRRORS:
            if fetch(PIPER_BASE.replace("hf-mirror.com", "hf-mirror.com") + name, dest):
                ok2 = True
                break
        ok = ok and ok2
    print("完成" if ok else "有文件没下完，可以再运行一次（会断点续传）")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
