# vlog-editor

把旅行照片、Live、视频和现场声整理成可搜索的素材库，按源秒找到一句话，再剪成可继续修改的 Editroom 或达芬奇工程。

> “我记得有人在船上说『鞋湿了』。先找出这句原声和当时的画面，告诉我在哪个文件的第几秒。”

给一段视频就能直接看听，已有素材库也可以先搜索。确定剪点前，Agent 优先用[原生视频理解](skills/vlog-editor/references/media-library.md#原生视频理解)回看获准的原片，连着现场声看动作、停顿和回应。脚本保存素材身份、时间区间和人工排除，核对工程和导出。新片先交完整有声 Demo，确认后再精剪。

## 让镜头带出包装

如果前几条搜索结果全是同一机位，可以用 [`search --variety --brief`](skills/vlog-editor/references/media-library.md#检索与修订) 在同场轮流看不同来源、景别和声音。看看[同一班电车的两种剪法](skills/vlog-editor/references/shot-sequences.md#同一班电车的两种剪法)，一次把注意力留给等车的人，一次让海在车后突然出现。

> “浪扑上来的时候别切掉朋友的笑声。让下一镜的水面从浪花里露出来，旅途中的照片可以翻成手账。”

先找现场的动势、声音和留白。[创作入口](skills/vlog-editor/references/creative.md)给出几种可以直接试的剪法。喜欢哪一种，就替换自己的画面、文字和节奏。

[![主题花字、手账、动态拼图、相纸套娃、镂空片名、唱片、弹字、航线和票根的合成示例](docs/graphics.jpg)](docs/graphics.mp4)

[旅行邮册的 27 处逐镜设计与乐句换景](skills/vlog-editor/references/postcards.md) · [看动态样片](docs/graphics.mp4) · [花字与透明层](skills/vlog-editor/references/graphics.md) · [按实物选转场](skills/vlog-editor/references/scene-bridges.md) · [旅行模板](skills/vlog-editor/references/travel-templates.md) · [Live 拼图](skills/vlog-editor/references/live-photo.md) · [路线与票根](skills/vlog-editor/references/hyperframes.md)

图和视频用合成插画演示工具。剪实拍时按原片光色调整，保留原声和独立图层。套用前先看同一剪点的直切。

还可以这样试。

- 湖边低机位拍到浪花扑过来，让[片名从山后升起](skills/vlog-editor/references/compositing.md#水面接住标题)，倒影跟着水纹动，浪花盖住字时收尾。
- 验票声响起时落印，[翻过票根接到实拍弯道](skills/vlog-editor/references/compositing.md#从票背接到路面)。到站后让一张笑脸收进同款票根。
- 两段车窗外的树都向左掠过，试[顺着运动甩镜](skills/vlog-editor/references/scene-bridges.md#顺着运动或纸边换景)。照片和票根换页时可以撕开纸边。
- 给 0.5 秒的短 Live 在两秒拼图里[单独定入点](skills/vlog-editor/references/live-photo.md#试排和定制)，或让照片里的湖水继续动。
- 同伴连喊两次“快看”，在[第二句下划一笔](skills/vlog-editor/references/hyperframes.md#手绘线和原声强调)。已有 HyperFrames 的团队可以接收独立动画源包。
- 选一张合照，让照片一角的短片动起来，再[翻成双面明信片](skills/vlog-editor/references/live-photo.md#一张静照和一段短-live)。卡背印地名、日期，开场的风景变成邮票。

## 安装

可以把下面这句话发给能操作你电脑的 Agent。

> 请读 https://github.com/keru-s/vlog-editor-skill 的 AGENTS.md，在我的剪辑工作区安装 vlog-editor，检查环境，先别扫描素材。

手动安装需要 [Node.js 与 npx](https://nodejs.org/en/download)、[uv](https://docs.astral.sh/uv/getting-started/installation/) 和 [FFmpeg、ffprobe](https://ffmpeg.org/download.html)。主要验证环境为 Apple Silicon Mac、macOS 14 及以上和 Codex。建库和选片无需编辑器。试剪默认用 [Editroom](https://github.com/robbietilton/Editroom/releases/latest)。精剪优先用当前 Agent 已接通的 [DaVinci Resolve MCP](skills/vlog-editor/references/resolve.md)，没有达芬奇可继续用 Editroom。

在原片和源码之外选择一个剪辑工作区。已安装 Homebrew 时可用 `brew install node uv ffmpeg` 准备工具。

```sh
mkdir -p "$HOME/Movies/vlog-workspace"
cd "$HOME/Movies/vlog-workspace"
npx skills add keru-s/vlog-editor-skill --skill vlog-editor -a codex -y
export VLOG_SKILL="$PWD/.agents/skills/vlog-editor"
export UV_PROJECT_ENVIRONMENT="$PWD/.venv-vlog-editor"
uv sync --project "$VLOG_SKILL" --frozen --python 3.12
uv run --project "$VLOG_SKILL" --frozen --python 3.12 python -B "$VLOG_SKILL/scripts/media_library.py" --help
ffmpeg -version
ffprobe -version
```

默认 Python 依赖只有 PyYAML，用于读取和创建 PROJECT.md。随包附带两款中文字体和两款拉丁字体。按[工作区命令](skills/vlog-editor/references/setup.md#包装按需安装)取帧时只增装 Pillow，渲染时选装 graphics 或 browser。仅网页动画与地点角标需要本机 Chrome 或 Chromium。无需下载模型。素材理解取决于当前 Agent 实际能获取的音画。未获准外传时留在本机，无法查看或听取的部分列为缺口。

## 第一次剪片

在剪辑工作区新开会话，拖入原片文件夹或给出绝对路径。可以分步做。

- **建项目**　“$vlog-editor 这趟叫海边周末，先建项目，别扫描。”
- **整理**　“给这次旅行获准的照片、视频和原声建库，按事件关联。告诉我还缺什么。”
- **试剪**　“剪一分钟，从等船开始，让汽笛声在结尾回来。保留竖拍的完整画面，交 Demo 和可编辑工程。”
- **精剪**　“这版 Demo 确认了。保留烟花这一段，精修全片的色彩、声音和花字。”
- **修订**　“只降低第二段音乐的音量，保留所有剪点、对白和画面。”

原片只读。项目配置、素材库、人工决定、Editroom 工程和生成物留在本地 `projects/`。达芬奇工程保存在选定项目库，备份时一并保留外部依赖。技术扫描无法代替内容理解。进入精剪时，Agent 先[检测实际连接](skills/vlog-editor/references/edit-handoff.md#选择编辑器)。从 Editroom 转到达芬奇会保留原工程，按原件、独立音轨和图层重建并对照确认版。局部修订继续用原编辑器。原生 Windows 未适配。

[Agent 入门](AGENTS.md) · [工作流程](skills/vlog-editor/SKILL.md) · [环境与新项目](skills/vlog-editor/references/setup.md) · [建库与检索](skills/vlog-editor/references/media-library.md) · [Editroom](skills/vlog-editor/references/editroom.md) · [达芬奇 MCP](skills/vlog-editor/references/resolve.md) · [版本变化](docs/changes.md)

## 开发

公共运行文件在 `skills/vlog-editor/`，开发测试、[验证说明](docs/validation.md)和[OpenMontage、HyperFrames 参考取舍](docs/creative-sources.md)放在安装目录外。用合成素材运行以下命令，无需个人工作区、真实旅行或正在运行的编辑器。

```sh
export UV_PROJECT_ENVIRONMENT="$PWD/.venv-vlog-editor"
uv run --project skills/vlog-editor --frozen --python 3.12 --all-extras python -B -m unittest discover -s tests
```

只测核心可去掉 `--all-extras`。安装了 Chrome 或 Playwright Chromium 时，设置 `VLOG_TEST_LOCAL_MOTION=1` 加测离线动画源包和复用。

修改后可从空工作区运行 `npx skills add "/absolute/path/to/vlog-editor-skill" --skill vlog-editor -a codex -y` 试装本地源码。发布采用标准 Skills CLI，安装无需构建。项目原创部分采用 [MIT](LICENSE)。 附带字体和参考资料见[许可说明](skills/vlog-editor/THIRD_PARTY_NOTICES.md)。
