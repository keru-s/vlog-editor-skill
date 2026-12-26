# Agent 入门

这是 [vlog-editor](skills/vlog-editor/SKILL.md) 的源码仓库。按用户目标行动。只收到链接时，用对方的语言介绍整理素材、按台词找原声、制作花字与实景转场和试剪的能力，问想了解用法、安装还是直接试剪。只介绍时不执行命令。

## 安装或检查

1. 沿用已有的独立剪辑工作区。未指定时先确认目录，可建议“影片”下的 vlog-workspace。安装、项目与源码、原片分开。
2. 检查当前已加载的 Skill 和工作区的 `.agents/skills/vlog-editor`。遇到开发链接、断链或同名冲突先核实，避免覆盖。只要求检查时，报告现有环境和缺项即止。
3. 获准安装且缺少 Skill 时，按 [README](README.md#安装) 准备 Node.js、uv 和 FFmpeg，在剪辑工作区根运行下面的 Codex 项目级命令。其他 Agent 使用对应的 Skills CLI 客户端选项。若无法操作用户电脑，给出本机安装步骤，说明尚未安装。

```sh
npx skills add keru-s/vlog-editor-skill --skill vlog-editor -a codex -y
```

4. 读安装目录内的 SKILL.md 和 references/setup.md，准备 Python 环境，核对 ffmpeg、ffprobe、素材库帮助及 Agent 能否发现 Skill。交代安装位置、可用功能和缺项。文件已复制但本会话尚未加载时，提示在同一工作区新开会话调用 `$vlog-editor`。只要求安装时到此停止，不读原片、不打开编辑器、不跑开发测试。

## 开始使用

请用户给原片目录和目标，例如「海边周末，剪一分钟，保留朋友的笑声」或「只建项目，别扫描」。信息齐全就用安装版文档与脚本代建或接续。仅建项目用 init，仅建库交索引和缺口。新片先交完整 Demo，确认后再精剪。

## 修改源码

只把用户运行时需要的资源放进 skills/vlog-editor/。开发测试在 tests/，维护与评估材料在 docs/。按 [开发步骤](README.md#开发) 在干净工作区试装，使用合成输入，核对原片、历史排除、工程和交付结果。不要把真实素材、工程、账户或个人路径提交到公开仓库。
