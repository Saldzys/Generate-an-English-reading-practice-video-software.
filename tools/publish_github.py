# -*- coding: utf-8 -*-
"""把当前文件夹发布到 GitHub（不需要安装 git）。

用法：
    双击「发布到GitHub.bat」，或在命令行运行：
    python tools/publish_github.py

需要先准备一个 Personal Access Token：
    GitHub → 右上角头像 → Settings → Developer settings
    → Personal access tokens → Tokens (classic)
    → Generate new token，勾选 repo 权限，生成后复制

令牌只在你本机使用，脚本不会把它写到任何文件里。
"""
import base64
import hashlib
import getpass
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.github.com"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP_DIRS = {".git", "libs", "models", "cache", "生成的视频", "__pycache__"}
SKIP_EXT = {".pyc", ".mp4", ".mp3", ".npy"}

DESCRIPTION = "把英语课文/单词表/录音变成带停顿和中英字幕的跟读视频（Windows 桌面工具）"
TOPICS = ["english-learning", "shadowing", "tts", "whisper", "education", "tkinter", "video-generator"]


def call(method, path, token, payload=None, raw=False):
    url = API + path
    data = None
    headers = {
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "User-Agent": "shadowing-video-publisher",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            body = r.read()
            return (r.status, raw and body or (json.loads(body) if body else {}))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "ignore")
        try:
            msg = json.loads(body).get("message", body)
        except Exception:  # noqa: BLE001
            msg = body
        return (e.code, {"message": msg})


def git_blob_sha(data):
    """Git 的对象哈希：blob <长度>\0<内容>，和 GitHub 返回的 sha 可直接比较。"""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def collect_files():
    out = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        for fn in filenames:
            if fn in {"python_path.txt", "error.log"}:
                continue
            if os.path.splitext(fn)[1].lower() in SKIP_EXT:
                continue
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, ROOT).replace("\\", "/")
            out.append((rel, full))
    out.sort(key=lambda x: (x[0].count("/"), x[0]))
    return out


def main():
    print("=" * 56)
    print(" 发布到 GitHub")
    print("=" * 56)

    if "--dry-run" in sys.argv:
        files = collect_files()
        print("将要上传 %d 个文件（dry-run，不做任何请求）：" % len(files))
        for rel, full in files:
            print("  %-38s %6.1f KB" % (rel, os.path.getsize(full) / 1024))
        return 0

    token = os.environ.get("GITHUB_TOKEN") or getpass.getpass("粘贴你的 GitHub 令牌（输入时不显示）：").strip()
    if not token:
        print("没有令牌，退出。")
        return 1

    status, user = call("GET", "/user", token)
    if status != 200:
        print("令牌无效或没有权限：%s" % user.get("message"))
        return 1
    login = user["login"]
    print("已登录：%s（%s）" % (login, user.get("name") or ""))

    default_repo = "english-shadowing-video"
    repo = input("仓库名 [%s]：" % default_repo).strip() or default_repo
    vis = input("公开仓库？[Y/n]：").strip().lower()
    private = vis == "n"

    status, res = call("POST", "/user/repos", token, {
        "name": repo,
        "description": DESCRIPTION,
        "private": private,
        "has_issues": True,
        "has_wiki": False,
        "auto_init": False,
    })
    if status == 201:
        print("仓库已创建：%s" % res["html_url"])
    elif status == 422:
        print("同名仓库已存在，直接往上推。")
    else:
        print("创建仓库失败：%s" % res.get("message"))
        return 1

    full_name = "%s/%s" % (login, repo)
    branch = "main"
    files = collect_files()
    print("准备上传 %d 个文件…" % len(files))

    ok = 0
    skipped = 0
    for n, (rel, full) in enumerate(files, 1):
        with open(full, "rb") as f:
            raw = f.read()
        content = base64.b64encode(raw).decode("ascii")
        path = "/repos/%s/contents/%s" % (full_name, urllib.parse.quote(rel))
        status, res = call("GET", path + "?ref=" + branch, token)
        payload = {"message": "add " + rel, "content": content, "branch": branch}
        if status == 200:
            if res.get("sha") == git_blob_sha(raw):
                skipped += 1
                print("  · %s（没变化，跳过）" % rel)
                continue
            payload["sha"] = res["sha"]
            payload["message"] = "update " + rel
        for attempt in range(3):
            status, res = call("PUT", path, token, payload)
            if status in (200, 201):
                break
            time.sleep(1.5 * (attempt + 1))
        if status in (200, 201):
            ok += 1
            print("  ✓ %s" % rel)
        else:
            print("  ✗ %s  (%s)" % (rel, res.get("message")))
    print("上传完成：%d 个更新，%d 个没变化" % (ok, skipped))

    call("PUT", "/repos/%s/topics" % full_name, token, {"names": TOPICS})

    url = "https://github.com/%s" % full_name
    print("\n完成：%s" % url)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n已取消")
        sys.exit(130)
