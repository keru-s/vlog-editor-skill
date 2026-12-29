# 首次使用

## 环境

从用户的剪辑工作区根运行。下面按项目级安装举例，其他安装位置将 VLOG_SKILL 换成当前 SKILL.md 的父目录。不要在原片目录安装。每个新 shell 重新设置。

```sh
export VLOG_SKILL="$PWD/.agents/skills/vlog-editor"
export UV_PROJECT_ENVIRONMENT="$PWD/.venv-vlog-editor"
vlog() {
  local script="$1"
  local -a extras
  extras=()
  case "$script" in
    motion_graphics|travel_templates|live_collage|scene_bridge|scene_overlay|match_move) extras=(--extra graphics) ;;
    frame_strip) extras=(--extra frames) ;;
    motion_overlay|place_overlay) extras=(--extra browser) ;;
  esac
  shift
  uv run "${extras[@]}" --project "$VLOG_SKILL" --frozen --python 3.12 python -B "$VLOG_SKILL/scripts/$script.py" "$@"
}
```

只检查环境时查看文件、`uv --version`、`ffmpeg -version`、`ffprobe -version` 和已有环境的 Python 与 PyYAML。缺项只报告。获准安装时运行下列命令，Python 环境留在工作区。安装和环境检查时，可列出当前会话发现的编辑器及 MCP 工具，区分“已发现”和“已接通”。不启动编辑器，实际剪辑时再按[任务选择编辑器](edit-handoff.md#选择编辑器)。

```sh
uv sync --project "$VLOG_SKILL" --frozen --python 3.12
vlog media_library --help
```

## 包装按需安装

上面的函数按脚本选择依赖。单独取帧用 frames（Pillow）。花字、实景动效、翻票入弯、旅行模板、场景转场和拼图用 graphics（Pillow、NumPy、SciPy）。网页绘制的路线、手绘标记、原声强调、短票根、随动文字与地点角标用 browser（Pillow、Playwright），实渲染还需本机已有的 Chrome 或 Playwright Chromium，离线使用临时配置。没有浏览器也能用 `motion_overlay --plan` 检查排版，或选择原生标题轨。四款 [OFL 字体](../THIRD_PARTY_NOTICES.md) 已附带，无需系统安装。

首次使用对应命令时 uv 获取相应包。离线前需要预装所有可选依赖时用 `uv sync --project "$VLOG_SKILL" --frozen --python 3.12 --all-extras`。随后单独执行不带选项的 uv sync 会移除额外依赖。仅检查环境时不要为测试而下载。

## 新项目

用户给出旅行名、原片目录和目标即可。已有项目先读 PROJECT.md、确认挂载和本轮授权。找不到指定目录时停止相关读取，不另建同名空目录。新项目使用未占用的单层目录名，工作区和原件分开。

```sh
P=projects/my-trip
vlog media_library init --project "$P" --media-root "/path/to/originals"
```

init 仅创建 PROJECT.md，记录名称和原片绝对路径。可在正文补充要求。只建项目时告知配置位置即止。用户要整理或剪片时再进入[建库](media-library.md)。整个 projects/ 保持私有并单独备份。
