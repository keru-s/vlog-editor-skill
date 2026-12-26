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

用户指定可读取的原片目录后，在工作区建立 `projects/my-trip/PROJECT.md`。将占位路径替换为用户提供的绝对路径。项目输出和原片目录不可相互包含。不要将项目、虚拟环境和原片提交到源码仓库。

```markdown
---
name: my-trip
media_root: "/path/to/originals"
---

先建立索引，按事件关联照片、视频和原声。
```

首次[刷新清单](media-library.md#新建和续跑)只建立技术索引。内容描述要基于实际画面和原声补写。没有音画理解能力时报告缺口，不能把技术检查当作已经审完。
