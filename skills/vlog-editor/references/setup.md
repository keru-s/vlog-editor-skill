# 首次使用

## 环境

从用户的剪辑工作区根运行。下面按项目级安装举例，其他安装位置将 VLOG_SKILL 换成当前 SKILL.md 的父目录。不要在原片目录安装。每个新 shell 重新设置。

```sh
export VLOG_SKILL="$PWD/.agents/skills/vlog-editor"
export UV_PROJECT_ENVIRONMENT="$PWD/.venv-vlog-editor"
vlog() {
  local script="$1"
  shift
  uv run --project "$VLOG_SKILL" --frozen --python 3.12 python -B "$VLOG_SKILL/scripts/$script.py" "$@"
}
```

只检查环境时查看文件、`uv --version`、`ffmpeg -version`、`ffprobe -version` 和已有环境的 Python 与 PyYAML。缺项只报告。获准安装时运行下列命令，Python 环境留在工作区。仅建库不需要启动编辑器。

```sh
uv sync --project "$VLOG_SKILL" --frozen --python 3.12
vlog media_library --help
```

## 新项目

用户给出旅行名、原片目录和目标即可。已有项目先读 PROJECT.md、确认挂载和本轮授权。找不到指定目录时停止相关读取，不另建同名空目录。新项目使用未占用的单层目录名，工作区和原件分开。

```sh
P=projects/my-trip
vlog media_library init --project "$P" --media-root "/path/to/originals"
```

init 仅创建 PROJECT.md，记录名称和原片绝对路径。可在正文补充要求。只建项目时告知配置位置即止。用户要整理或剪片时再进入[建库](media-library.md)。整个 projects/ 保持私有并单独备份。
