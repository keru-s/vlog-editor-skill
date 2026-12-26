# 首次使用

在用户选定的剪辑工作区根目录执行命令。以当前加载的 `SKILL.md` 所在目录为 `VLOG_SKILL`，允许项目级安装、全局安装或开发软链接。不要进入安装目录运行项目命令。不要覆盖已有项目、虚拟环境或用户的 Agent 配置。

## 准备工具

使用 [Node.js](https://nodejs.org/en/download) 的 npx 安装 Skill。需要 [uv](https://docs.astral.sh/uv/getting-started/installation/) 管理 Python 和 [FFmpeg](https://ffmpeg.org/download.html) 读写媒体。下例按 Codex 项目安装位置设置变量。每次独立运行命令时保留这两个变量，其他安装位置按实际路径替换第一行。

```sh
export VLOG_SKILL="$PWD/.agents/skills/vlog-editor"
export UV_PROJECT_ENVIRONMENT="$PWD/.venv-vlog-editor"
uv sync --project "$VLOG_SKILL" --frozen --python 3.12
ffmpeg -version
ffprobe -version
uv run --project "$VLOG_SKILL" --frozen python -B "$VLOG_SKILL/scripts/media_library.py" --help
```

切换剪辑工作区后重新设置变量。仅剪辑时需要 [Editroom](https://github.com/robbietilton/Editroom/releases/latest)。经用户授权后按[接入与目标](editroom.md#接入与目标)探测当前应用。仅检查安装时不启动应用、不连接编辑器、不扫描真实目录。

## 新项目

先从用户消息和已有项目找原片位置与本轮目标。只问会改变操作的缺口。项目名可沿用用户给的名称或从目录名推断，时长、配乐和风格可以稍后再定。

> 你可以把原片文件夹拖进来，或发它的完整路径。想先整理素材，还是直接剪一版 Demo？有特别想留的声音或镜头，也可以一起告诉我。

1. **确认原片。** 核对用户指定的本地或已挂载目录可读。路径不明确、附件只有缩略图或硬盘未挂载时，说明缺哪项。不要自行扩大到上级目录或上传原片。
2. **已有项目。** 先读对应的 `PROJECT.md`。路径一致就沿用素材库和人工排除。项目重名但原片位置不同，先确认是原盘换了挂载位置还是另一趟旅行，不覆盖旧项目。
3. **新建项目。** 用户要求建项目、建库或剪片时，由 Agent 创建 `projects/<trip>/PROJECT.md`，例如 `projects/my-trip/PROJECT.md`。项目目录名只用单层文件夹名。解析实际路径后，确保输出与原片目录互不包含。把下方占位路径换成用户给出的原片绝对路径，正文写本轮真实要求。

```markdown
---
name: my-trip
media_root: "/path/to/originals"
---

先建立索引，按事件关联照片、视频和原声。
```

告诉用户项目保存位置、原片指向和下一步。只建项目就停在这里，不自动扫描。

## 按目标继续

- **先整理。** 按[建库流程](media-library.md#新建和续跑)处理授权范围，返回可检索的内容和缺口。可举一条基于实际素材的查询示例。无需打开 Editroom。
- **直接剪。** 从[建库与选片](../SKILL.md#建库与选片)接到[完整粗剪](../SKILL.md#完整粗剪)。检查 Editroom 后自主选片，交可播放的 Demo 和可编辑工程。用户确认整版后再精剪。已有明确授权的修订按原范围续做。

首次[刷新清单](media-library.md#新建和续跑)只建立技术索引。内容描述要基于实际画面和原声补写。没有音画理解能力时报告缺口，不能把技术检查当作已经审完。
