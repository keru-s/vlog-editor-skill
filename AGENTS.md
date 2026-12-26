# Agent 入门

用户发来本仓库链接时，先按对方的目标行动。Skill 名为 `vlog-editor`，源码在 [skills/vlog-editor](skills/vlog-editor/SKILL.md)。

## 只收到链接

用用户的语言介绍能做什么，给出一个容易回答的问题。可以这样问。

> 我可以帮你整理照片和视频、按台词找原声，或剪一版能继续修改的旅行短片。你想先了解用法、安装，还是直接用一批素材试剪？

只介绍时不执行命令。已有明确请求就直接走对应步骤，不重复询问。看不到用户电脑时，给出[本机安装步骤](README.md#安装)，说明还没有安装。

## 安装或检查环境

1. 先确认用户想在哪个目录剪片。已有独立工作区就沿用，否则建议在“影片”下新建 `vlog-workspace`。安装和项目输出都放在原片目录之外。请把剪辑工作区与源码仓库分开。
2. 检查当前 Agent 已加载的 Skill 和工作区的 `.agents/skills/vlog-editor`。已有可用副本就复用。遇到开发软链接、断链或同名冲突时先核实目标，避免覆盖。用户只要检查环境时，核对现有安装、依赖与可用功能，报告缺项即止。
3. 获准安装且缺少 Skill 时，先查 [Node.js、uv、FFmpeg 的安装方式](README.md#安装)。在用户的剪辑工作区根目录执行以下 Codex 项目级安装命令。其他 Agent 按 [Skills CLI](https://github.com/vercel-labs/skills) 选择实际客户端。

```sh
npx skills add keru-s/vlog-editor-skill --skill vlog-editor -a codex -y
```

4. 打开安装后的 `.agents/skills/vlog-editor/SKILL.md`，按同目录的 [references/setup.md](skills/vlog-editor/references/setup.md) 准备 Python 环境，检查 FFmpeg、ffprobe 和素材库命令。确认 Agent 能发现 `vlog-editor`。会话尚未加载时，提示在同一工作区新开会话并调用 `$vlog-editor`。不要把文件已复制说成已加载。
5. 告诉用户安装在哪里、哪些能力可用、还缺什么。只要求安装时，给出下面的下一步示例后停下。无需跑开发测试、打开编辑器或读取原片。

## 开始第一条片

> 把原片文件夹拖进聊天框，或发完整路径。可以直接说「这趟叫海边周末，剪一分钟，保留朋友的笑声」。如果只想整理，说「先建库，别剪」就行。

已拿到素材和目标时，按[首次使用](skills/vlog-editor/references/setup.md#新项目)代建或接续项目。用户给出目录和意图即可，无需自己写配置。只建项目就停在建好配置后，只建库就交索引与缺口，试剪先交完整 Demo，确认后再精剪。剪辑前读安装版的 [SKILL.md](skills/vlog-editor/SKILL.md#从哪里开始)。用已安装版本的文档和脚本完成任务。
