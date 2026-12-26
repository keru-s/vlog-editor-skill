# Vlog Editor Skill

**让剪辑 Agent 从旅行照片、视频和现场声里找到故事，交给你一条完整的 Demo 和一份能继续改的 Editroom 时间线。**

**[Agent 入门指南](AGENTS.md)** · 想让 Agent 帮你安装？复制下面这句话给能操作你电脑的 Agent。

> 请读 https://github.com/keru-s/vlog-editor-skill 的 AGENTS.md，帮我安装并检查环境，再引导我建第一个项目。先不要扫描素材。

比如，你记得朋友在海边喊了一句「鞋湿了」，却想不起拍在哪一段。你可以让 Agent 先找出原声，再从同一事件里选出更清楚的画面。下一次换个剪法，已记录的动作、台词、源时间和排除决定都能复用。

[安装](#安装) · [第一次剪片](#第一次剪片) · [工作流程](skills/vlog-editor/SKILL.md) · [工具清单](skills/vlog-editor/scripts/README.md) · [测试范围](skills/vlog-editor/VALIDATION.md)

## 它能做什么

| 你想做的事 | 可以直接这样说 |
| --- | --- |
| 找一段记忆 | “找出船刚离岸的镜头和汽笛声，列出原片与秒数，先别剪。” |
| 整理手机素材 | “把照片、Live 动态和普通视频按事件放在一起，竖拍也要看。” |
| 剪第一版 | “用等船的人开头，最后让汽笛声回来。先给我一条一分钟的 Demo。” |
| 只改一处 | “保留画面和原声，换掉中段的配乐，别动其他地方。” |

每趟旅行有自己的 SQLite 素材库。新片的[首版完整 Demo](skills/vlog-editor/SKILL.md#首版包装与画质)就有主题花字片头、至少 5 处创意画面衔接和至少 3 处包装，让你看出整片的故事和视觉方向。确认整版后再精剪。正式交付默认检查 4K60、声音、字幕、清晰度和竖拍构图。源片画质决定可用细节，导出规格不能恢复失焦画面。

## 安装

以下步骤面向 **Apple Silicon Mac、macOS 14 或更新版本、Codex 项目级安装**。只想整理素材可以先跳过 Editroom。

| 工具 | 用途 | 获取方式 |
| --- | --- | --- |
| Codex | 加载 Skill、理解素材、执行剪辑 | [安装与登录](https://developers.openai.com/codex/quickstart/) |
| Node.js 与 npx | 通过 Skills CLI 安装 | [Node.js LTS](https://nodejs.org/en/download) · [Skills CLI](https://github.com/vercel-labs/skills) |
| uv | 准备 Python 3.12 和锁定的 Python 依赖 | [安装 uv](https://docs.astral.sh/uv/getting-started/installation/) |
| FFmpeg 与 ffprobe | 读媒体、抽取音画、检查导出 | [FFmpeg 下载](https://ffmpeg.org/download.html) |
| Editroom | 粗剪、精剪、保存可编辑的 .room 和导出 | [下载 DMG](https://github.com/robbietilton/Editroom/releases/latest)，拖入“应用程序”后打开 |
| Chrome 或 Chromium（可选） | 渲染部分透明动效 | [Chrome](https://www.google.com/chrome/) · [Playwright 浏览器](https://playwright.dev/python/docs/browsers) |

### 1. 准备一个剪辑目录

已有 [Homebrew](https://brew.sh/) 可以用第一行装齐命令行工具。已安装的可以跳过。选择和原片分开的目录，后续命令都在这个目录执行。

```sh
brew install node uv ffmpeg
mkdir -p "$HOME/Movies/vlog-workspace"
cd "$HOME/Movies/vlog-workspace"
npx skills add keru-s/vlog-editor-skill --skill vlog-editor -a codex
```

### 2. 安装 Python 依赖并检查

```sh
export VLOG_SKILL="$PWD/.agents/skills/vlog-editor"
export UV_PROJECT_ENVIRONMENT="$PWD/.venv-vlog-editor"
uv sync --project "$VLOG_SKILL" --frozen --python 3.12
ffmpeg -version
ffprobe -version
uv run --project "$VLOG_SKILL" --frozen python -B "$VLOG_SKILL/scripts/media_library.py" --help
```

看到版本号和素材库命令列表，就能开始建库。新开终端时重新进入工作区并执行两行 `export`。可选的 Chromium 用 `uv run --project "$VLOG_SKILL" --frozen playwright install chromium` 安装。

### 3. 准备原片和项目

你可以直接告诉 Agent「项目叫海边周末，原片在这个文件夹，先建库」，并附上文件夹路径。Agent 会帮你建项目。

如果想手动配置，在工作区创建 `projects/my-trip/PROJECT.md`，写入以下内容。把示例路径换成实际原片目录的**绝对路径**。每趟旅行使用独立文件夹。

```markdown
---
name: my-trip
media_root: "/path/to/originals"
---

从出门前的手忙脚乱，剪到坐在海边吃晚饭。
```

原片只读。将素材库、剪辑工程、代理和导出留在本地旅行目录，单独备份。不要把个人工作区发布到 GitHub。

## 第一次剪片

在 Codex 里打开刚刚创建的剪辑工作区，开启新会话。

> $vlog-editor 先检查 my-trip 的环境。给所有获准的照片、动态照片、视频和现场声建库。告诉我哪些能看清、听清，哪些还缺证据。先不剪。

首次扫描只读取技术信息。内容理解取决于当前模型能否实际接收图片、视频和声音。长视频按窗口处理，素材量大时可以分批续跑。未授权外传的原片留在本地，无法核实的部分保留待审。

打开 Editroom 后，再发送下面这句。

> $vlog-editor 用 my-trip 的素材剪一版完整的 60 秒旅行 Vlog。保留现场声和同伴的反应，竖拍别裁满横屏。先给我 Demo 和可编辑工程，等我确认后再精剪。

## 使用边界

- **Editroom 版本**。先[探测本机功能](skills/vlog-editor/references/editroom.md#接入与目标)。普通素材可用默认音轨。同一文件内有多路独立录音时，先确认版本支持选轨，已有选音的工程要保留原选择。
- **模型和扩展**。无需指定个人模型或安装自定义角色。生图、音效生成、语音转写模型和本地视觉模型按需配置。Skill 不附带模型权重、账号、配乐或原片。
- **验证范围**。主要面向 macOS 和 Codex。其他 Agent 即使能安装，也需检查音画输入、命令权限和编辑器接入。原生 Windows 未适配。

## 开发与许可

安装、建库和剪片都无需运行开发测试。下列命令用于修改脚本后验证行为，部分测试会模拟编辑器，不能代替实际剪辑和成片复查。

源码位于 [skills/vlog-editor](skills/vlog-editor/SKILL.md)。克隆后在仓库根执行隔离测试，测试使用合成素材。

```sh
export VLOG_SKILL="$PWD/skills/vlog-editor"
export UV_PROJECT_ENVIRONMENT="$PWD/.venv-vlog-editor"
uv sync --project "$VLOG_SKILL" --frozen --python 3.12
uv run --project "$VLOG_SKILL" --frozen python -B -m unittest discover -s "$VLOG_SKILL/tests"
```

项目原创部分采用 [MIT](LICENSE)。内置字体与第三方参考文档分别保留原许可，见[第三方声明](skills/vlog-editor/THIRD_PARTY_NOTICES.md)。
