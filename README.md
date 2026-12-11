# 英语跟读视频生成器

> 把英语课文、对话、单词表，甚至一段现成的录音，变成「一句一停」的跟读视频：自动配音、自动留白、中英字幕跟着句子走。

![界面截图](docs/screenshot.png)

做跟读材料最费时间的从来不是内容，而是「把每句话切开、中间留出学生跟读的空白」。这个工具把这件事自动化了：粘进去一段英文，或者扔进去一个 mp3，几十秒后拿到一个可以直接投屏的 mp4。

## 下载

| 版本 | 适合谁 | 怎么用 |
| --- | --- | --- |
| **免安装版**（推荐） | 不想折腾电脑的老师 | 到 [Releases](../../releases) 下载 `ShadowingVideo-v1.2-win64.zip`（约 420MB），解压后双击 `跟读视频生成器.exe`，**不需要装 Python** |
| 源码版 | 想改代码、二次开发 | 见下面的「源码运行」 |

免安装版内置了 Python 运行环境、绘图库、视频编码器和语音识别模型，拷到别的 Windows 电脑上也能直接用。

## 功能

- **三种输入**
  - 直接粘贴课文 / 对话 / 单词表
  - 打开 `.txt` 文件
  - **导入音频或视频**：本地 Whisper 识别后，用**原声**切句、加停顿（学生跟的是真人发音，不是机器音）
- **自动切句**：按句号、问号、叹号切，`Mr.` `Ms.` `U.S.` 这类缩写不会切错；长句只在逗号处断开
- **对话自动分角色**：粘贴 `Amy: ...` 这样的对话，自动识别角色并轮换不同音色
- **自动翻译**：联网逐句翻成中文，画面里英中对照
- **跟读画面三态**：`请准备`（灰字）→ `正在朗读`（读的时候）→ `轮到你读`（橙色倒计时条），学生抬头就知道该干什么
- **参数可调**：停顿 1.2 / 1.4 / 1.6 / 2.0 倍、每句播放 1–2 次、语速三档、6 种英语音色、是否报序号、只出 mp3
- **离线模式**：断网时用内置 Piper 神经语音配音（离线、接近真人），可选美音女声/男声；只出英文字幕，识别录音照常可用

## 免安装版怎么用

```text
1. 下载 zip（约 420MB），解压到一个固定位置，比如 D:\跟读视频生成器
2. 双击「跟读视频生成器.exe」
3. 把英文粘进去，点「开始生成」
4. 成品在「生成的视频」文件夹里
```

第一次启动会慢几秒（加载识别模型），之后正常。

> 要把这个工具转给同事或学生？[下载安装说明.txt](下载安装说明.txt) 是可以直接复制、转发的一份傻瓜教程（含常见问题）。

## 源码运行

要求：Windows 10/11，Python 3.10 以上（安装时勾选 *Add Python to PATH*）。

```text
1. git clone 或下载本仓库
2. 双击「安装依赖.bat」   —— 装运行库 + 下载识别模型，约 220MB
3. 双击「启动.bat」       —— 打开界面
```

## 怎么用（三种输入）

打开界面后，把内容粘进上面的文本框，选好参数，点「开始生成」。

**课文**

```text
Ms. Green: Good morning, class. Today we talk about recycling.
Tom: What is recycling?
Ms. Green: It means using old things again.
```

**单词表**（英文后面可以直接写中文）

```text
recycle 回收利用
rubbish 垃圾
volunteer 志愿者
```

**录音**：点「导入音频/视频」，选 mp3 / wav / m4a / mp4 → 自动识别成一行一句 → 改错别字 → 勾着「用原声」生成。

成品在 `生成的视频\` 文件夹，缓存都在 `cache\` 文件夹，界面上有「清理缓存」按钮。同样内容再生成会秒出（命中音频缓存）。

## 生成的画面

| 状态 | 屏幕 | 声音 |
| --- | --- | --- |
| 请准备 | 角色名 + 英文（灰）+ 中文，`05 / 16` 进度 | “第五句” |
| 正在朗读 | 英文变黑加粗 | 该句语音 |
| 轮到你读 | 橙色倒计时条走完，秒数递减 | 静音，留白给学生 |

1280×720，10 帧/秒，纯文字画面所以文件很小（5 分钟约 4MB）。

## 常见问题

**需要联网吗？** 默认需要：配音走微软在线语音（edge-tts），翻译走 MyMemory。

**断网也能用**：勾上「离线模式」，配音自动改用内置 Piper 神经语音（离线、接近真人，可切换男女声），字幕只留英文；录音识别本来就是本机的。程序启动时会自动探测网络，连不上会自己切到离线。如果离线语音不可用，会退回联网模式并在状态栏提示。

**第一次生成很慢？** 冷启动约 20–30 秒（识别 + 合成 + 编码），同样内容第二次秒出。

**能处理多长的文章？** 建议单次不超过 60 句，太长等待时间会明显变长。

**音色不满意？** 界面上有 6 种：Aria / Jenny / Guy（美音）、Sonia / Ryan（英音）、Natasha（澳音）。

**杀毒软件报毒？** 免安装版是把 Python 程序和依赖打包成的 exe，没有签名，容易被误报。添加信任即可；源码版可以直接看代码。

## 技术实现

Python 负责流程编排，重活都在编译好的库里：

| 模块 | 用到的库 | 语言 |
| --- | --- | --- |
| 界面 | tkinter / Tcl-Tk | Python + C |
| 切句、说话人识别 | `re` | Python + C |
| 在线配音 | edge-tts（微软接口） | Python |
| 音频解码 / 拼接 | PyAV（FFmpeg）、numpy | C |
| mp3 导出 | lameenc（LAME） | C |
| 语音识别 | faster-whisper → CTranslate2，tokenizers | C++ / Rust |
| 画面排版 | Pillow（FreeType） | C |
| 视频编码 | PyAV → libx264、AAC | C（+汇编） |
| 翻译 | MyMemory 公开接口 | Python |
| 打包 | PyInstaller（内置 Python 运行时） | — |

## 目录结构

```text
app.py                 图形界面（tkinter）
core.py                引擎：切句 / 配音 / 翻译 / 时间轴 / 渲染 / 识别
requirements.txt       依赖清单
tools/download_model.py  下载 Whisper 模型（默认 base，可换 small）
示例/                  两份可直接试的输入样例
docs/screenshot.png    截图
安装依赖.bat / 启动.bat  源码版双击即用
下载安装说明.txt         可以直接转发给别人的教程
```

运行后被忽略的目录：`libs/`（依赖）、`models/`（模型）、`cache/`（缓存）、`生成的视频/`（成品），已写进 `.gitignore`。

> 如果电脑上装了多个 Python，或 `python` 是应用商店的占位程序，可以在本目录新建 `python_path.txt`，里面写一行 `python.exe` 的完整路径，两个 `.bat` 都会优先用它。

## 说明与许可

- 代码以 MIT 许可发布，随意使用、修改。
- 配音用的是 `edge-tts`，调用微软 Edge 的朗读接口，**非官方 API**，仅适合个人学习与教学使用，请勿用于商业服务。
- 语音识别模型是 OpenAI Whisper（MIT），通过 `Systran/faster-whisper-*` 的 CTranslate2 版本运行。
- 翻译用的是 MyMemory 的免费公开接口，有频率限制，量大时可能个别句子没有中文（不影响出片）。

## 致谢

[OpenAI Whisper](https://github.com/openai/whisper) · [faster-whisper](https://github.com/SYSTRAN/faster-whisper) · [CTranslate2](https://github.com/OpenNMT/CTranslate2) · [edge-tts](https://github.com/rany2/edge-tts) · [PyAV](https://github.com/PyAV-Org/PyAV) · [FFmpeg](https://ffmpeg.org/) · [Pillow](https://python-pillow.org/)
