# 可选外部软件与安装/配置清单

本插件**只保留并转接通讯桥**（接口、适配层和说明），**不随包附带具体的外部软件包**。
没有这些软件时，核心生活线仍能运行；只是对应工具不存在，模型不应假装已经安装。

## 给协助安装的 AI：先询问、确认后再拉取（必须）

1. **先读本文件，只做检测。** 先列出现有/缺少的可选组件，不要先下载、解包或安装。
2. **向用户说明并询问。** 列出：名字、用途、是否必需（以下全都不是必需）、官方来源、大概下载大小/磁盘位置、会改动什么。
3. **问清保留内容。** 默认全部不装。明确问用户：“你实际要用哪几个？要安装/保留哪些？下载包、模板、缓存、设置哪些要留？哪些可以清理？” **等用户明确确认名称后**才拉取，没确认就什么都不装。
4. **只从官方渠道拉取。** 官网、官方 GitHub Release、发行版的官方软件源或 PyPI 官方；给出链接、版本、校验值（sha256/签名）。不要网盘、改包、未知的一键安装脚本，不要把 curl 管道直接交给 shell。
5. **逐项来。** 安装前说明将执行的命令和写入位置；每装完一项就报告结果；不要一口气把清单全装。
6. **安装后自检并再次询问保留/清理。** 给版本号与关键自检结果；未经确认不要删除任何下载包、模板、缓存或用户设置。不想用时给卸载方式。
7. **密钥/令牌只放本地。** 不进入群聊、日志、截图或仓库；不要把个人配置打包公开。
8. 用户说“不要/不需要”时立即停止；**这不是强制安装清单**，核心功能不需要这些。

## 可选项（均非必需）

### 虚拟机 / “小电脑”（VM）
- 用途：隔离她的工作台、Blender/Godot、MCP 服务器等；没有 VM 也能用核心生活线。
- 需要：虚拟化软件（例：VirtualBox，官方 <https://www.virtualbox.org/wiki/Downloads>）、一份 Linux 镜像（例：Ubuntu 24.04 LTS，官方 <https://ubuntu.com/download/desktop>），以及**接入 MaiBot 的 VM 桥**（本包不附具体桥程序）。
- 建议：按本机能力分配 CPU/内存/磁盘（例如 4 核 / 8GB 内存 / 40GB 以上空闲空间，只是建议）；建普通用户、开 SSH、先做快照，再考虑装下面的软件。
- 配置：安装系统 → 配好 VM 桥的同名工具（接口见 `EXTERNAL_INTERFACES.md`）→ 再按需装 Blender/Godot 等。缺失时不要假装有 `vm_exec`。

### Blender（可选 3D 建模/渲染）
- 2026-12-22 验证版本：**5.3.1 Linux x64**（以后以官网最新稳定版为准）。
- 官方下载目录：<https://download.blender.org/release/>；当时文件 `blender-5.3.1-linux-x64.tar.xz`，约 406MB（解压后更占磁盘）。
- 官方 sha256（5.3.1 Linux x64）：`32949925325bb85ee4273ea4c05841aa7abad81c5549c1543409f6824bc182fe`。
- 用户确认后，Linux 示例：下载到临时目录 → 用官方校验值核对 `sha256sum` → 解压到 `/opt/blender`（`--strip-components=1`）→ 链到 `/usr/local/bin/blender` → `blender --version`。
- 配置/自检：无头用 `blender -b --factory-startup -noaudio --python 脚本.py`。输出路径/引擎写在脚本里；无头 EEVEE 可能卡，建议先试 CYCLES CPU（samples=1、256×256）做小图。只渲染成功、文件存在才算通过。

### Godot（可选做游戏）
- 2026-12-22 验证版本：**4.8-stable Linux x86_64**（以官方最新稳定版为准）。
- 官方：<https://github.com/godotengine/godot/releases/tag/4.8-stable>；资产 `Godot_v4.8-stable_linux.x86_64.zip`（约 67MB，解压后约 133MB）。
- 官方 sha256（该 zip）：`df6cc1aa1dab73ae61bfe9607a4cbcd8e9d8312f1c2792bc7234c2c3bb3b8893`。
- 用户确认后：下载 → 校验 → 解压 → `chmod +x` → 链到 `/usr/local/bin/godot` → `godot --version` → 可选跑一个 `--headless --path ... --script ...` 的最小工程。
- **导出模板是另一个大包**（Godot 4.8 export_templates.tpz 约 1.35GB）：只有用户真的需要导出游戏/HTML5 时才下载，先问；不装也不影响编辑器/无头运行。

### 视频、音频、图像工具（可选）
- ffmpeg / ffprobe：剪辑、字幕、叠字、压缩、音频滤波等；从发行版官方源装（例：Ubuntu `sudo apt update && sudo apt install ffmpeg`，先经用户确认）。自检：`ffmpeg -version`，以及有无 `subtitles`/`ass`/`afftdn`/`atempo` 滤镜。
- 音频：fluidsynth + 官方 soundfont、sox；字体：Noto CJK；Python：Pillow、numpy、mido、soundfile（PyPI 官方）；录屏：Xvfb；网页动画：Playwright + 它官方安装的 Chromium。
- 这些也全是可选；用户只要做视频/音乐时再安装对应的一组，不要为了“以后可能用到”先拉全套。

### MCP 服务器 / 其他桥
- MCP 是协议；**桥只做转接通讯**，具体 MCP 服务器是外部软件，需要从那个项目的官方仓库单独安装并配置。只选你信任、确实要用的 server；安装前同样要问用户。
- 我们的 MCP 桥（`vm_mcp` / 0.1.2 计划）不附 server 本体，也不含外部程序；server 的配置路径、凭据由用户自己填。
- 群星：见 `extras/stellaris_bridge/README.md`（可选副包；需要 Windows + 正版游戏 + 对应 MCP + stl，不随主包保证）。
- Minecraft：游戏本体和外部桥都不随包；见 `EXTERNAL_INTERFACES.md`。
- DSH / DeepSeek Harness：是首版生成工具，**不是运行时依赖**。

## 让 AI 这样问（模板）

> 我检测到你目前缺少这些**可选**外部组件：〔列出名字/用途〕。它们都不随插件附带、也非必需。每个需要从官方来源下载，大约〔大小〕。
> 默认全部不装。你实际要用哪几个？装好之后，下载包/导出模板/缓存/配置哪些要保留、哪些可以清理？
> 你确认后我才会从官方渠道拉取，并把安装位置、版本和自检结果报给你。

## 安装后：自检与清理
- 自检：`blender --version`、`godot --version`、`ffmpeg -version`、对应 Python import，及一个最小 smoke test。
- 记录装了什么/哪个版本/在哪；**询问后再清理**下载包与缓存。卸载方式：删除你安装的目录/链接（例如 `/opt/blender`、`/opt/godot`、`/usr/local/bin/blender`、`/usr/local/bin/godot`）；如需回收大包，先确认它不再用于导出/渲染。
- 没确认就不下载、不安装、不删除。