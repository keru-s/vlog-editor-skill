---
name: vlog-editor
license: MIT (see LICENSE and THIRD_PARTY_NOTICES.md)
compatibility: Python 3.12, uv, FFmpeg and ffprobe. Editing requires Editroom on Apple silicon macOS 14 or later.
metadata:
  version: "0.2.0"
description: 旅行 Vlog 首次配置与新建项目、建库、找镜头与原声、选片、拆参考片、编排故事、配乐与混音、字幕与动效、Editroom 粗剪和精剪、局部改片、故障诊断与 4K60 交付。
---

# 旅行 Vlog

核对本轮要求、工作区已有规则和项目的 `PROJECT.md`。先确定用户要看的结果、当前版本与允许改动的范围。单项任务做到约定的结果即止。

## 工作区与权限

- 始终从用户的剪辑工作区根目录运行。把 `VLOG_SKILL` 设为本文件所在目录的绝对路径，按[首次使用](references/setup.md)检查工具。工作区和 Skill 安装目录分开，示例命令中的项目路径相对于工作区。
- 一趟旅行一个 `projects/<trip>/PROJECT.md`。由用户指定独立的原片目录 `media_root`，只读访问。项目产物只写到该旅行目录。外传素材需单独授权，未授权时按[本地路线](references/video-review.md#选择输入)处理。没有看过、听过的内容保留待审。
- 主剪是剪辑工程唯一写入者。审片只读，禁止通过浏览器、播放器或桌面自动化播放审片。复杂剪辑、大范围或高风险时间线修改、杜比视界处理，先由未参与实施的审查者独立核对[修改范围与恢复办法](references/editroom.md#保存与恢复)。无法复核时仅暂停相关操作。

## 从哪里开始

| 任务 | 走到哪里 |
| --- | --- |
| 首次使用、创建项目或指定原片 | 按[首次使用](references/setup.md)引导用户，代建或接续项目。只检查环境时不读素材。 |
| 新片、从头重剪 | [建库与选片](#建库与选片) → [完整粗剪](#完整粗剪)。主剪自主选片、试配，交完整有声 Demo。用户确认整版后进入[精剪与交付](#精剪与交付)。 |
| 续剪、局部修改、[短版或改画幅](references/editorial.md#短版与改画幅) | 按[版本与确认](references/editroom.md#版本与确认)找回工作 `.room`。局部修改沿用当前授权，复查改动、两侧和锁定项。另剪保留原版，重排故事先交新 Demo。 |
| 盘点、建库、找片或找原声 | 只做[对应的素材任务](#建库与选片)。 |
| 拆参考片、提方案、诊断 | 只读[参考片拆解](references/reference-cut.md)或[问题排查](references/diagnostics.md)，给出依据、建议和未核实项。 |
| 单做声音或包装 | [选曲与混音](references/music.md)或[按镜头选择包装](#按镜头选择包装)。只交素材时保留可编辑源和预览。只换歌时锁住剪点、时长、画面、字幕与其他声轨。 |
| 继续导出、归档或清理 | [中断后续做](references/delivery.md#中断后续做)先查已有结果，按[版本复用与清理](references/delivery.md#版本复用与清理)核对保留项和实际依赖。 |

## 视觉主线

**大胆用色，保留实拍的真实感、摄影质感和空间关系。** 从现场找颜色和光线。让观众看清主体、动作与远近。主剪根据这段故事选择节奏、镜头和包装，保留已经打动人的原镜头。

竖拍视频进横片，连同 Live 动态、转场底片和已合成的竖拍层，按[完整原幅与显示尺寸](references/live-photo.md#竖拍视频进横片)构图。保留好镜头，禁止直接放大裁满横屏。

## 建库与选片

每次查找、审看、预览前按[人工决定](references/selection.md)排除历次 drop，覆盖画面、声音、上下文和转场余量。原件只读。只在确需当事人辨认或用户点名时做[定点确认](references/clarification.md)。

- **技术盘点**核对[清单](references/inventory-schema.md)与[预筛](references/prescreen.md)。跨日期、机位、方向和音轨抽查 20–50 项的解码与时间，小库全取，交付范围、索引和失败项。仅在没有历史决定、视频清单和素材库的新项目试跑时用 `scripts/run_pilot.py`。
- **建库**多项目分别加锁，错开大批 SMB 解码。按[项目素材库](references/media-library.md)分批看完获准照片、视频并听原声，含竖拍、[内嵌动态](references/media-library.md#动态照片)及未入选素材。按事件保存证据，核对覆盖与缺口。
- **查找与选片**先用[编号或路径](references/edit-library.md#查找与补写)、[事件或台词](references/media-library.md#找镜头)检索，按[剪辑意图](references/retrieval.md)找互补画面与声音。用[授权音画窗口](references/video-review.md)补缺，按[选材标准](references/curation-preferences.md)分别判断画面和声音。结果能定位到原件、源区间和取舍依据。新证据与明确反馈[写回素材库](references/edit-library.md)。

## 在 Editroom 剪辑

**从第一版 Demo 到精剪，在同一份可编辑的 `.room` 里剪。** 写入前核对[应用、工程与授权](references/editroom.md#接入与目标)。脚本可以批量操作 Editroom，把剪辑决定留在时间线上。

1. **直引原件。** 从 `media_root`（含 SMB 挂载）直接导入选中的视频、照片和原声。用[源入点和时长](references/editroom.md#录入与分轨)取段，优先让构图、变速、调色和混音保留为可调参数。重复使用同一原件时复用媒体，分别设剪点。**Live 动态先[找到可导入的视频](references/live-photo.md#将-live-动态交给-editroom)**。独立配对视频直引，JPG 内嵌视频只为入选项无损提取一次，保留动态原声。
2. **按需生成。** 包装优先做独立上层。需要外部合成、格式适配或播放代理时，按[媒体来源与例外](references/editroom.md#媒体来源与例外)只处理受影响部分，保留回接依据。共享资产的路径约定只管生成物。
3. **核对工程。** 首组镜头保存后，先用 [`sources` 核对实际引用](references/edit-library.md#检查正在剪的内容)，确认普通镜头能沿原件调整剪点，再批量铺片。导出前逐层对照源区间、例外和人工排除。**1080p Demo 是导出选项，工程保留原始画质。**

## 完整粗剪

1. **找故事。** 从[最想重看的一刻](references/editorial.md)决定开头让人期待什么，中段如何变化，结尾落在哪里。在[当前计划](references/edit-handoff.md#最小可核对信息)把关键动作、原话、备选和缺口对应到源区间。
2. **试排音画。** 按[原件入轨流程](#在-editroom-剪辑)试接[镜头](references/shot-sequences.md)与[现场声](references/sound-design.md)。有多路录音时核对[实际选轨](references/editroom.md#同一文件的独立录音)。可[保留原声另配画面](references/music.md#保留原声另配画面)。按故事决定[哪里用音乐](references/music.md#先决定哪里用音乐)，需要时用 Sound 做[原创配乐](references/scoring.md)或音效。旁白默认关闭。让关键动作和原话在整版中成立。
3. **把设计剪进整片。** 按[首版包装与画质](#首版包装与画质)完成片头、画面衔接和包装，保留可编辑的图层和剪点。
4. **交付 Demo。** 从 Editroom [导出完整 MP4](references/delivery.md#导出)，[检查文件](references/delivery.md#实片校验)并实看实听[故事与节奏](references/editorial.md#粗剪复查)。修复后复看，交主播放链接、可编辑工程与核实范围，记录版本和确认状态。

### 首版包装与画质

新片或整片重剪时，首版完整 Demo 就要让人看出主题和视觉方向。以下要求以实际导出的整片为准。

- **片头标题做成主题花字。** 让字形、排版或动势体现这趟旅行的特点。可用 Codex [生图设计字样](references/graphics.md#用生图设计片头和趣味花字)，也可用字体排印。逐字校对，在实拍中原速看得清、读得完，不挡主体。
- **至少 5 处创意画面衔接。** 每处能看出前镜怎样把视线交给后镜。动作匹配、光影接力、实景遮挡都可以。普通切换、默认叠化或单靠声音过渡不计。其余剪点可直切。
- **至少 3 处包装。** 主题花字片头可计一处，正文至少两处，用设计帮助观众看懂地点、人物反应或事件变化。例如让路线沿车窗展开，或让几段 Live 同屏补全一个动作。普通片名、固定地名和对白字幕本身不计。
- **全片基础视觉设计。** 从实拍里找颜色、光线或材质，让片头和后续段落看得出联系。用后面的镜头、原声和包装回应片头引起的好奇。通看整片，修正明显的曝光和白平衡跳变。失焦或拖影修不清就换镜，[竖拍视频](references/live-photo.md#竖拍视频进横片)不直接裁满横屏。

**控制投入。** 先排通故事和声音，只做一个方向。优先复用可编辑图层，用实拍动作完成衔接。生图、逐帧跟踪、复杂合成等高成本试做最多选一处，局部修过一次仍不理想就换简洁做法。整版确认后再逐镜精调、打磨复杂特效。

**验收。** [原速看听整版](references/delivery.md#导出后复查)，按时间点分别核对衔接和包装。同一设计的多层或进出动画只算一处。同一时刻兼有两类时，须分别说清两镜怎样相接、包装增加了什么。缺项先补，受阻则说明，计划、占位和独立样片不计。

盘点、局部修订或用户指定的素剪不套用上述包装和衔接要求。用户明确要求无字或一镜到底时，分别免去文字或换镜要求。

## 精剪与交付

1. **接续确认版。** 先核对[版本与授权](references/editroom.md#版本与确认)，保留[可恢复基线](references/editroom.md#保存与恢复)。有代理或预裁片时[回接原件](references/edit-handoff.md#回接原件)，核准动作、原话和锁定剪点。
2. **完成后期。** 按[调色、特效、主题花字与创意转场](references/finishing.md)复查实际呈现，核对地点与对白。[高速段](references/diagnostics.md#快动作与运动模糊)修清楚或换镜。重开工程[对照保存前后](scripts/README.md#editroom-工程核对)，核实图层、混音和锁定项。
3. **交付。** 从 Editroom [导出并验收 4K60](references/delivery.md)，分开报告技术检查、实看实听范围与缺口。若只要求改工程，核实保存结果即止。

## 按镜头选择包装

| 需要 | 参考 |
| --- | --- |
| 认出新地方 | [首次地点说明](references/finishing.md#首次地点说明) |
| 片名、花字、照片排版 | [图形包装与生图字样](references/graphics.md) |
| 竖拍、低清 Live 或多机位同屏 | [同屏叙事](references/live-photo.md) |
| 地点、时间或视角变化 | [场景连接](references/scene-bridges.md) |
| 主体匹配、切片显字、光效 | [实拍动效](references/scene-motion.md)与[动作时序](references/shouzhuo-motion.md) |
| 路线、票根、随动标注 | [HyperFrames 动画](references/hyperframes.md) |
| 跟踪、遮挡、手绘与多层动效 | [实景合成](references/compositing.md) |
| 照片或定格串联回忆 | [旅行模板](references/travel-templates.md) |

维护时查[工具](scripts/README.md)、[来源](references/research-notes.md)、[验证边界](VALIDATION.md)和[选片](evals/evals.json)、[剪辑场景](evals/scenarios.json)。
