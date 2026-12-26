# 英语跟读视频生成器

> 把英语课文、对话、单词表，甚至一段现成的录音，变成「一句一停」的跟读视频：自动配音、自动留白、中英字幕跟着句子走。

![界面截图](docs/screenshot.png)

做跟读材料最费时间的从来不是内容，而是「把每句话切开、中间留出学生跟读的空白」。这个工具把这件事自动化了：粘进去一段英文，或者扔进去一个 mp3，几十秒后拿到一个可以直接投屏的 mp4。

## 使用前须知

这个工具会调用外部服务、也会替你做语音合成，用之前请先看这五条：

- **联网时会发送文本**：英文原文会发给微软（在线配音）和 MyMemory（在线翻译）。别把隐私信息、未公开的试题放进去。
- **音频不上传**：「导入音频/视频」的识别完全在本机完成，录音不会离开你的电脑。
- **结果需要校对**：语音合成和识别都可能出错（比如把 sorting 听成 searching），用于教学、考试或公开传播前请自己过一遍。
- **素材版权自负**：输入的课文、录音等，请确认你有合法使用权；生成内容怎么用、传到哪，由你负责。
- **无担保**：软件按「现状」提供，可能中断或出错；免安装版是没有数字签名的 exe，杀毒软件误报属常见，请从可信来源获取。

完整条款（含第三方服务说明、责任限制、未成年人使用等）见 [DISCLAIMER.md](DISCLAIMER.md)。

## 下载

| 版本 | 适合谁 | 怎么用 |
| --- | --- | --- |
| **在线安装器**（可选） | 想自由选版本 / 装旧版 | `ShadowingVideo-在线安装.exe`（约 12MB），打开后自动拉取 GitHub 上的版本列表，选版本 → 从仓库下载 → 解压安装 |
| **安装版**（推荐） | 普通用户 | 下载 `ShadowingVideo-v1.6-setup-win64.exe`（约 356MB），双击安装，自动创建桌面 / 开始菜单快捷方式，可在「应用和功能」里卸载 |
| 免安装版 | 想放 U 盘、免安装的老师 | 下载 `ShadowingVideo-v1.6-win64.zip`（约 423MB），解压后双击 `跟读视频生成器.exe`，**不需要装 Python** |
| 源码版 | 想改代码、二次开发 | 见下面的「源码运行」 |

> 想让「导入录音」的识别走显卡？见下面的 [开启 GPU 加速](#开启-gpu-加速完全指南)，自己装 cuBLAS / cuDNN 即可。

免安装版内置了 Python 运行环境、绘图库、视频编码器和语音识别模型，拷到别的 Windows 电脑上也能直接用。

## 版本历史

每一版的完整改动见 [CHANGELOG.md](CHANGELOG.md)。
v1.5 的测试报告（功能 11/11、界面健壮性 16/16、新功能 15/15，共 42 项全通过）见 [docs/测试报告-v1.5.md](docs/测试报告-v1.5.md)。



| 版本 | 主要变化 | 下载 |
| --- | --- | --- |
| **v1.6**（最新） | 软件内「检查更新」：自动下载、安装新版本并重启 | [Releases](../../releases/tag/v1.6) |
| v1.5 | 长句自动分段（每段 3–12 词可调，默认 6，可在界面关闭）；语速滑块 −30%~+30%；修复导入音频后中文变繁体/乱码；修复「开始生成」无反应 | [Releases](../../releases/tag/v1.5) |
| v1.4.2 | 语速滑块 | — |
| v1.4.1 | 修复「开始生成」静默失败 | — |
| v1.4 | 全新界面：Win11 风格主题、深/浅色切换、三段式分栏 | [Releases](../../releases/tag/v1.4) |
| v1.3 | 1080p / 25 帧；H.264 High + faststart；AAC 44.1k 立体声 | [Releases](../../releases/tag/v1.3) |
| v1.2 | 离线改用 Piper 神经语音；新增离线音色下拉框 | [Releases](../../releases/tag/v1.2) |
| v1.1 | 新增离线模式；启动自动探测网络 | [Releases](../../releases/tag/v1.1) |
| v1.0 | 首个版本：三种输入、在线配音、自动切句、跟读三态画面 | [Releases](../../releases/tag/v1.0) |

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

## 开启 GPU 加速（完全指南）

这部分会讲清楚三件事：**GPU 到底能加速什么、怎么装、装完怎么验证**。按顺序做完大约 15 分钟，主要时间花在下载 1.8GB 的库文件上。

### 0. 先看清楚：GPU 能帮什么忙

| 环节 | 能否用 GPU | 实测数据（本机 RTX 3050） |
| --- | --- | --- |
| **导入录音的语音识别** | ✅ 能，收益最大 | 92 秒录音：**GPU 2.5 秒 / CPU 5.4 秒** |
| 视频编码 | ✅ 能，但通常不划算 | CPU x264 7.5 毫秒/帧，GPU NVENC 14.2 毫秒/帧 |
| 画面绘制、配音合成 | ❌ 完全不经过 GPU | 靠 CPU 和网络 |

**一句话结论**：如果你主要用「导入音频/视频」功能，装 GPU 值得；如果只是粘贴文本生成视频，装了也几乎用不上，可以跳过这一节。

### 1. 确认你的电脑能不能用

#### 1.1 有没有 NVIDIA 显卡

按 `Win + R`，输入 `cmd` 回车，然后执行：

```bat
nvidia-smi
```

正常会看到类似输出（型号和显存因机器而异）：

```text
+-----------------------------------------------------------------------------+
| NVIDIA-SMI 621.47       Driver Version: 621.47       CUDA Version: 12.9     |
|-------------------------------+----------------------+----------------------+
| GPU  Name            TCC/WDDM | Bus-Id        Disp.A | Volatile Uncorr. ECC |
| Fan  Temp  Perf  Pwr:Usage/Cap|         Memory-Usage | GPU-Util  Compute M. |
|===============================+======================+======================|
|   0  NVIDIA GeForce RTX 3050  WDDM  | 00000000:01:00.0  On |                  |
| 30%   45C    P8    12W / 130W |    320MiB /  6144MiB |      3%      Default |
+-------------------------------+----------------------+----------------------+
```

- **看到显卡型号** → 继续
- **提示“不是内部或外部命令”** → 没装 NVIDIA 驱动，或这台机器是 AMD / Intel 核显。程序仍然能用，只是识别走 CPU
- **提示“NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver”** → 驱动坏了或版本太旧，先去 NVIDIA 官网更新驱动

#### 1.2 检查三样东西

| 检查项 | 要求 | 怎么查 |
| --- | --- | --- |
| 驱动版本 | ≥ 520（要支持 CUDA 12） | `nvidia-smi` 输出右上角的 Driver Version |
| 显存 | ≥ 2GB（base 模型约占 1GB） | `nvidia-smi` 输出里的 `/ 6144MiB` |
| 磁盘空余 | ≥ 2.5GB | 资源管理器看 C 盘或程序所在盘 |

显存不足会报 `CUDA out of memory`，那时改回 CPU 即可（见第 7 节）。

#### 1.3 系统要求

- Windows 10 / 11，64 位
- 程序目录路径**最好不含中文和空格**（`D:\ShadowingVideo\` 这种最稳）
- 如果是笔记本双显卡（Intel 核显 + NVIDIA 独显），不用手动切换，CUDA 会直接用独显

### 2. 准备 CUDA 运行库（cuBLAS + cuDNN）

程序需要两个库：**cuBLAS**（矩阵运算）和 **cuDNN**（深度学习原语）。ctranslate2 自己不带这两个，所以要单独准备。

#### 2.1 方法一：用 pip 下载（推荐，不用装 CUDA Toolkit）

先确认有 Python（3.8 以上即可，和程序本身无关）：

```bat
python --version
```

有输出（如 `Python 3.12.4`）就继续。然后**在一个空目录里**执行：

```bat
mkdir D:\cuda-libs
cd /d D:\cuda-libs
python -m pip install --target cuda nvidia-cublas-cu12 nvidia-cudnn-cu12 -i https://pypi.tuna.tsinghua.edu.cn/simple
```

说明：

- `--target cuda` 表示装到当前目录下的 `cuda` 文件夹，不污染系统 Python
- `-i` 后面是清华镜像，国内下载快；网络不好可以换阿里云 `https://mirrors.aliyun.com/pypi/simple`
- 一共约 **1.2GB 下载 / 1.8GB 占盘**，视网速 3–20 分钟
- 成功时最后一行是 `Successfully installed nvidia-cublas-cu12-12.9.2.10 nvidia-cudnn-cu12-9.29.0.40`（版本号可能更新）

> **没有 Python 怎么办**：去 NVIDIA 官网装 CUDA Toolkit 12.x 和 cuDNN 9（需要注册账号）。
> 装完后库文件在 `C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v12.x\bin`，
> 下一步把这个 bin 目录的路径写进 `cuda_path.txt` 即可，不需要复制文件夹。

#### 2.2 检查文件是否齐全

进入 `D:\cuda-libs\cuda`，确认这两个目录存在，且里面的 dll 大小正常（不是 0 字节）：

```text
cuda\
└─ nvidia\
   ├─ cublas\bin\
   │  ├─ cublas64_12.dll          ≈ 95 MB
   │  └─ cublasLt64_12.dll        ≈ 620 MB
   └─ cudnn\bin\
      ├─ cudnn64_9.dll            （加载器，很小，正常）
      ├─ cudnn_graph64_9.dll      ≈ 95 MB
      ├─ cudnn_ops64_9.dll        ≈ 85 MB
      ├─ cudnn_engines_precompiled64_9.dll  ≈ 500 MB
      └─ ...（共约 10 个）
```

缺 `cublas64_12.dll` 或 `cudnn64_9.dll`，后面一定失败，先解决这一步。

### 3. 让程序找到这些库

程序按以下顺序查找，命中一个就停：

1. 环境变量 `SHADOW_CUDA_DIR`
2. 程序目录下的 `cuda_path.txt`（第一行写路径）
3. 程序目录下的 `cuda` 文件夹
4. 程序目录下 `libs\nvidia\*\bin`（源码版用 pip 装到 libs 时）

所以下面两种方式选一种即可。

#### 方式 A：把 cuda 文件夹搬到程序旁边（推荐）

```text
D:\ShadowingVideo\
├─ 跟读视频生成器.exe
├─ 使用说明.txt
├─ models\
│  ├─ base\
│  └─ piper\
└─ cuda\                 ← 把 D:\cuda-libs\cuda 整个复制过来
   └─ nvidia\
      ├─ cublas\bin\...
      └─ cudnn\bin\...
```

好处：整个文件夹可以打包带走，换电脑直接能用。

#### 方式 B：写一个路径文件

如果不想复制 1.8GB，就在 `跟读视频生成器.exe` 旁边新建 `cuda_path.txt`，**第一行**写 cuda 文件夹的完整路径：

```text
D:\cuda-libs\cuda
```

注意：

- 只写路径，不要加引号、不要写 `cuda64.dll` 之类
- 保存编码选 **UTF-8**（记事本：另存为 → 编码选 UTF-8）
- 路径含中文时，务必确认保存后中文没变成乱码（用记事本另存一次最保险）

### 4. 验证是否真的生效

#### 4.1 用自带自检（最直接）

在程序目录的地址栏输入 `cmd` 回车，执行：

```bat
跟读视频生成器.exe --selftest
```

等约 1 分钟，目录里会多出 `selftest.log`，打开看最后两行：

```text
asr ok  2 sentences  lang=zh  device=cuda/float16     ← 成功，走 GPU
asr ok  2 sentences  lang=zh  device=cpu/int8         ← 没成功，还是 CPU
```

`device=cuda/float16` 就是成功了。

#### 4.2 源码版看控制台

```bat
python app.py
```

第一次导入音频识别时，控制台会打印：

```text
语音识别设备：cuda/float16
```

如果是 `cpu/int8`，看第 5 节。

#### 4.3 体感对比

同一段 90 秒左右的录音，导入后识别：

- GPU：1–3 秒出结果
- CPU：5–6 秒出结果

差别很明显，也能侧面验证。

### 5. 排错手册

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| `Library cublas64_12.dll is not found or cannot be loaded` | 库没找到，或路径没生效 | 确认 `cuda\nvidia\cublas\bin\cublas64_12.dll` 存在；确认 `cuda_path.txt` 指向的是**包含 nvidia 子目录的那一层** |
| 同样报错但文件确实在 | DLL 依赖缺失（如 VC++ 运行库） | 装一次 [VC++ 2015-2022 x64 运行库](https://aka.ms/vs/17/release/vc_redist.x64.exe) |
| 一直 `device=cpu/int8` | ① 显卡没被识别 ② 路径文件编码错 ③ 显卡驱动太旧 | 依次排查：`nvidia-smi` 是否正常 → 用方式 A（放 cuda 文件夹）排除路径问题 → 更新驱动 |
| `CUDA out of memory` | 显存不够 | 关掉其他占显存的程序（游戏、浏览器硬件加速），或继续用 CPU |
| 程序启动后立刻闪退 | 库文件损坏 / 杀软拦截 | 删掉 cuda 文件夹先确认能回到 CPU 模式，再重新下载库 |
| 识别变慢而不是变快 | 用了 `float16` 但显卡不支持（很老的卡） | 这类显卡请直接用 CPU |

**回到 CPU 模式**（任何时候想撤）：

- 删掉 `cuda_path.txt`，或把 `cuda` 文件夹改名
- 或者设环境变量 `SHADOW_FORCE_CPU=1`（临时、彻底）

### 6. 可选：让视频编码也走 GPU

程序**首次生成视频时会自动测一次**本机 CPU（x264）和 GPU（NVENC）的速度，选快的那个，结果缓存在 `cache\encoder.json`，之后不再测。

本机实测（RTX 3050 + 12 核 CPU）：

| 编码器 | 速度 | CPU 占用 | GPU 编码单元占用 |
| --- | --- | --- | --- |
| CPU x264（默认选中） | 7.5 毫秒/帧 | 30% | — |
| GPU NVENC | 14.2 毫秒/帧 | **16%** | 64–84% |

所以默认选 CPU：静态画面下 x264 更快。但如果你**边办公边生成**，希望少占 CPU，可以强制用 NVENC：

1. 打开程序目录下的 `cache\encoder.json`（没有就先运行一次程序）
2. 改成：

```json
{"codec": "h264_nvenc", "ms": 9.5}
```

3. 重启程序生效；代价是慢 10–15%

**想恢复自动选择**：删掉 `cache\encoder.json`，下次生成会重新测。

### 7. 卸载 / 回滚

| 想做什么 | 操作 |
| --- | --- |
| 关掉 GPU 识别，保留文件 | 设环境变量 `SHADOW_FORCE_CPU=1` |
| 彻底卸载 | 删除 `cuda` 文件夹和 `cuda_path.txt` |
| 恢复自动选编码器 | 删除 `cache\encoder.json` |
| 清掉所有缓存 | 程序界面点「清理缓存」 |

### 8. 常见问题

**Q：笔记本双显卡，需要手动切到独显吗？**
不需要。CUDA 会直接用 NVIDIA 独显，和系统的「高性能显卡」设置无关。

**Q：AMD 显卡 / Intel 核显能用吗？**
不能，ctranslate2 只支持 CUDA。这类机器继续用 CPU，功能不受影响。

**Q：装完感觉没变化？**
只粘文本生成视频的话，GPU 本来就不参与，这是正常的。用「导入音频」才看得出差别。

**Q：会影响生成视频的画质吗？**
不会。GPU 只影响识别和编码的**速度**，不影响分辨率和画面。

**Q：多张显卡怎么指定？**
目前用默认显卡（0 号），暂不支持指定。

### 9. 命令速查

```bat
:: 1. 看显卡
nvidia-smi

:: 2. 下载 CUDA 库（在空目录执行）
python -m pip install --target cuda nvidia-cublas-cu12 nvidia-cudnn-cu12 -i https://pypi.tuna.tsinghua.edu.cn/simple

:: 3. 自检（在程序目录执行）
跟读视频生成器.exe --selftest

:: 4. 强制用 CPU（临时）
set SHADOW_FORCE_CPU=1
```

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

![画面示意](docs/frame.png)

| 状态 | 屏幕 | 声音 |
| --- | --- | --- |
| 请准备 | 角色名 + 英文（灰）+ 中文，`05 / 16` 进度 | “第五句” |
| 正在朗读 | 英文变黑加粗 | 该句语音 |
| 轮到你读 | 橙色倒计时条走完，秒数递减 | 静音，留白给学生 |

1920×1080（1080p），25 帧/秒，H.264 High profile + AAC 44.1kHz 立体声，已做 faststart；画面静态，文件很小（5 分钟约 8–15MB）。

## 常见问题

**需要联网吗？** 默认需要：配音走微软在线语音（edge-tts），翻译走 MyMemory。

**断网也能用**：勾上「离线模式」，配音自动改用内置 Piper 神经语音（离线、接近真人，可切换男女声），字幕只留英文；录音识别本来就是本机的。程序启动时会自动探测网络，连不上会自己切到离线。如果离线语音不可用，会退回联网模式并在状态栏提示。

**第一次生成很慢？** 冷启动约 20–30 秒（识别 + 合成 + 编码），同样内容第二次秒出。

**能处理多长的文章？** 建议单次不超过 60 句，太长等待时间会明显变长。

**音色不满意？** 界面上有 6 种：Aria / Jenny / Guy（美音）、Sonia / Ryan（英音）、Natasha（澳音）。

**能用显卡加速吗？** 能，但只对「导入录音的识别」有明显收益，装法看上面的[开启 GPU 加速（完全指南）](#开启-gpu-加速完全指南)。只粘文本的话装了也用不上。

**杀毒软件报毒？** 免安装版是把 Python 程序和依赖打包成的 exe，没有签名，容易被误报。添加信任即可；源码版可以直接看代码。

## 技术实现

> 界面用 tkinter + sv-ttk 主题；没装 sv-ttk 也能跑，只是样式退回默认。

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
- 使用本软件即视为接受 [DISCLAIMER.md](DISCLAIMER.md) 中的全部条款。

## 致谢

[OpenAI Whisper](https://github.com/openai/whisper) · [faster-whisper](https://github.com/SYSTRAN/faster-whisper) · [CTranslate2](https://github.com/OpenNMT/CTranslate2) · [edge-tts](https://github.com/rany2/edge-tts) · [PyAV](https://github.com/PyAV-Org/PyAV) · [FFmpeg](https://ffmpeg.org/) · [Pillow](https://python-pillow.org/)
