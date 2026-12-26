# 工具入口与验证边界

先按[首次使用](../references/setup.md)设置环境，在工作区根目录用 `uv run --project "$VLOG_SKILL" --frozen python -B` 执行。Editroom 的工程命令由主会话按授权操作。视频规格检查另需 ffprobe。新文件存到对应旅行项目内，运行帮助可见精确参数。

## 素材库与选片

脚本统一放在 `"$VLOG_SKILL"/scripts/`。从工作区根运行，例如 `uv run --project "$VLOG_SKILL" --frozen python -B "$VLOG_SKILL"/scripts/media_library.py --help`。

- [建库与续跑](../references/media-library.md)用 `media_library.py` 刷新清单、查看覆盖、补写证据。已有库按[剪辑意图](../references/retrieval.md)检索，已知编号用 `lookup`。
- [审片前](../references/video-review.md#源片窗口预检)用 `review_windows.py` 核实窗口。按[选材标准](../references/curation-preferences.md)写出候选后用 `validate_model_output.py` 校验，跨批合并用 `merge_model_analysis.py`。二者对照清单和已登记的排除，不替代原件核验、音画覆盖检查或创作判断。
- [处理反馈与核对原件](../references/edit-library.md)用 `edit_guard.py`。复用[共享资产](../references/shared-assets.md)用 `shared_assets.py` 核对上游依赖与排除。
- [Live 动态入轨](../references/live-photo.md#将-live-动态交给-editroom)用 `prepare_live.py`。独立视频返回原件路径，JPG 内嵌视频按原字节提取、核验和复用。命令不操作编辑器。

## Editroom 工程核对

按[应用探测、操作样例、分轨与恢复](../references/editroom.md)使用 `editroom.py`，全局参数放在子命令前。先用 `probe` 看本机工具，按工程相对路径选定唯一目标。只有 `new` 和 `open` 会主动切换目标。`run` 接收一个本机工具名和 JSON 对象，调用时校验该版本公布的参数。脚本只开放部分项目命令，不会替你判断创作授权、素材许可或整版确认。

- `status` 读取活动工程和媒体，`saved_mapping_issues` 对照已保存的片段、基础时间及源绑定。未保存的增删片段也可能产生差异。字体、变速曲线、调色和全部效果另查。检查选音时兼看媒体就绪状态、实际声轨和导出。
- `status.portrait_checks` 按横版序列和转正后的视频尺寸估算整个片段的峰值，使用当前变换及动画起点。横版序列按原画幅执行 `run export`（`shape=original`）时，取序列和导出中更高的分辨率，检查范围内非隐藏轨。遇到 `portrait_fill`、`portrait_upscale` 或尺寸、倍率未知时阻止发送。只检查直接引用，不能识别烘焙在横片里的竖拍。预合成前用 [room_framing.py](../references/live-photo.md#算清实际放大倍率) 核对原件与实际窗口。改画幅、遮罩、偏移和已合成的窗口按实际输出另查。仅导声音时不检查画幅。
- `checkpoint` 离线保留已保存的同目录基线，不复制媒体。`sources` 离线列[原件映射及待展开项](../references/edit-library.md#检查正在剪的内容)。两者都无需启动编辑器。
- `room_diff.py` 比较两个保存的 v1 工程，默认要求无改动。以稳定 ID 允许字段、整组子字段或指定实体增删，允许的目标也必须实际变化。锁定对象及关联原件不能用字段许可放行。保持同路径和相对路径的媒体书签刷新只计数。只报告字段和 ID，目标值要另行读回。

例如仅修改已有花字的文案。TITLE 取工作版本的实际片段 ID，P 为旅行目录。词稿、排版、音轨、源文件和其余区间按授权范围核对。

```sh
uv run --project "$VLOG_SKILL" --frozen python -B "$VLOG_SKILL"/scripts/room_diff.py \
  --project "$P" edit/before-text.room edit/main.room --allow "${TITLE}:text.string"
```

`--allow`、`--add`、`--remove` 可重复。首次增加调色组时目标是片段的 `grade`，已有组只改反差时可具体到 `grade.contrast`。序列和轨道顺序等结构改变单列复核，不扩大字段许可来消除报告。

## 后期制作

[Sound 生成资产](../references/sound-design.md#登记与复用)用 `sound_asset.py register` 登记落盘的原始 PCM WAV 与生成说明，`check` 在复用前只读核对。工具不提交生成任务，不改变混音。

[按场景设计换景](../references/scene-bridges.md)用 scene_bridge.py 根据局部设计和两侧实拍渲染无声短片，覆盖原剪点。支持实物穿越、沿景物轮廓换景、前景遮挡、相册收放、越岭与明信片路线。按时间线确定前后长度和是否连续读两路把手。各项 JSON 示例可直接用作起点。

[主体位置匹配和轮廓转场](../references/scene-motion.md)用 match_move.py 接两段持续运动的视频，输出无声预览或 UHD60 MOV。[配乐让位](../references/music.md#让现场动作带动剪点)用 music_duck.py 对已确定的时间区间单独处理 PCM WAV 配乐。

[Live Photo 与多画面叙事](../references/live-photo.md)可用 live_collage.py 合成 2–4 路已选视频，保持原画幅和原生像素上限。用 `--design` 指定本镜头的构图、位置与层次关键帧、遮罩与装饰出现时机，`--reuse` 复用已验证的结果。原声另轨处理。

[首次地点说明](../references/finishing.md#首次地点说明)用 place_overlay.py 按已核实的地名和选定角落渲染透明 MOV。与动态路线共用 `local_motion.py` 的隔离离线浏览器和 ProRes 编码。选片和剪辑时决定地名、首次出现与摆放，脚本只绘制和复用指定的贴片。

[动态路线、片名、票根与随动标注](../references/hyperframes.md)用 `motion_overlay.py` 根据一层 JSON 设计排版、生成可编辑源和透明 MOV。`--plan` 可先看布局提示，`--asset` 接入项目素材库。

[四套旅行转场](../references/travel-templates.md)共用 travel_templates.py，输入已选图片、视频定格或穿越后的动态末镜，输出全画幅 MOV。

[图形包装](../references/graphics.md)用 motion_graphics.py 生成片头、主题花字、相纸边框和彩条转场，项目目录内输出带透明通道的 4K60 MOV。`arc`、`brush`、`pop`、`slices` 和 `settle` 可用 `--artwork` 读取已校对的透明 PNG，或用 `--text` 排字。

用[后期制作](../references/finishing.md)安排图层与声音。`finishing.py` 可按帧快照和词稿生成 SRT 或检查输入颜色。`dissolve` 只计算对称叠化所需的两侧帧数。实际转场以 Editroom 取用的原片区间为准。

## 客观检查

[实片校验](../references/delivery.md#实片校验)用 `check_export.py` 对照剪辑计划核对项目内 MP4/MOV，`--decode` 逐流解码计数。下列 `probe` 用于元数据和正式 UHD60 规格检查。

[包装与切点复查](../references/delivery.md#包装与切点复查)用 `review_motion.py` 从获准的实际导出窗口取指定帧和剪口相邻帧。小屏对照图用于定位问题，连续动作与声音回到实片复查。

以下 `edit_tools.py` 的快照命令接受帧清单，不能直接传入原生 `.room` 或以秒为单位的 MCP 输出。

```text
edit_tools.py check SNAPSHOT.json
edit_tools.py rhythm SNAPSHOT.json [--track N]
edit_tools.py diff BEFORE.json AFTER.json --allow-id CLIP_ID
edit_tools.py targets AFTER.json TARGETS.json
edit_tools.py probe ORIGINAL_OR_OUTPUT --ffprobe /path/to/ffprobe
edit_tools.py probe FINAL --uhd60
edit_tools.py verify-files FILES.json
edit_tools.py archive-plan PLAN_INPUT.json
```

diff 默认不允许任何变化。允许的片段仍须 targets 检查；重建片段同时列旧、新 ID。有意改变总长等元信息用 --allow-field end 明确允许。check 报告每轨空隙/重叠，不把叠加轨空隙判成黑屏。检查失败退出码为 1，成功为 0。

TARGETS 示例：`[{"id":"clip-id","expect":{"start":108000,"end":108090,"source_path":"/media/shot.mov"}}]`。按实际要保持/改变的属性添加断言；嵌套 properties 使用完整字典比较。

FILES 示例：`[{"path":"/project/final/title.png","size":1234,"fingerprint":"1234:mtime_ns"}]`。size/fingerprint 可选；不使用虚构指纹。指纹适用于原位变更检测，字节等价搬迁应另用内容 hash。未提供的文件不在验证范围内。

## 定位节奏复看点

需要找全片前后段落时，`rhythm` 只读现有快照。粗剪也可从清单临时投影成下面的格式，无需打开编辑器。`start / end` 是成片时间线的绝对帧，含入点、不含出点。`fps` 用已核实的数值或分数。`id` 对应清单中的片段实例，同一素材用两次给两个 ID。

```json
{"fps":"30000/1001","start":100,"end":220,"clips":[
  {"kind":"video","track":2,"id":"a","start":100,"end":130},
  {"kind":"video","track":2,"id":"b","start":130,"end":180},
  {"kind":"video","track":2,"id":"c","start":150,"end":170}
]}
```

```sh
uv run --project "$VLOG_SKILL" --frozen python -B "$VLOG_SKILL"/scripts/edit_tools.py rhythm SNAPSHOT.json --track 2
```

默认 V1。示例选 V2，全片 4.004 秒，`checkpoints` 在全长的 0%、25%、50%、75% 向下取整到帧 100、130、160、190，分别命中 `a`、`b`、`b + c`、空。`elapsed_seconds` 从片头计。`median_clip_seconds` 只统计所选轨的片段时长。空隙和重叠还要结合其他轨道看实际输出。工具不判定节奏好坏，不生成剪点。

## 按项目检查清理计划

项目模式保护整个 `assets/` 和旧版 Sound 原始包。共享资产使用 [shared_assets.py](../references/shared-assets.md#清理前核对) 的专用计划检查依赖。其他生成物先按[版本复用与清理](../references/delivery.md#版本复用与清理)核实依赖。旅行项目用相对项目根的路径，keep 可列文件或受保护目录，candidates 逐文件列出。示例中新版仍引用 V1 的相册。

```json
{"keep":["edit/v2/demo.mp4","edit/v1/album.mov"],"candidates":["edit/v1/test.mp4"]}
```

```sh
uv run --project "$VLOG_SKILL" --frozen python -B "$VLOG_SKILL"/scripts/edit_tools.py archive-plan "$P/cleanup.json" --project "$P"
```

工具从 PROJECT.md 读取原片根，额外保护 PROJECT.md 和 analysis/decisions。返回候选、指纹、逻辑字节数和阻止原因。它只核对给出的路径，不发现隐含依赖，也不删除文件。退出码非零时先修订计划。重用已有计划文件，只在本轮交付记录保留实际执行结果。无 `--project` 的通用模式仍接受 root、source_roots、keep、candidates 四个字段。

## 复用转场和花字

先用[共享资产](../references/shared-assets.md)查找或确定项目内路径。`travel_templates.py` 与 `motion_graphics.py` 的 `--reuse` 在首轮渲染验收后写入小型校验记录。后续相同路径按输入字节、参数、渲染代码、字体、工具版本和输出内容核验。命中后直接复用，冲突时拒绝覆盖。未加该参数时只接受新路径。脚本不扫描其他目录自动找副本。

## 编辑执行为何不做万能脚本

替换镜头需保留不同工程中的变速、调色、合成、声音和时间参照，不能安全地套一个通用删除重建函数。复用快照、修改清单和验证工具，实际改动用当前 MCP 支持的操作；只有当前版本小试验证通过后，才在项目内批量化。

## 测试

从工作区根运行 `uv run --project "$VLOG_SKILL" --frozen python -B -m unittest discover -s "$VLOG_SKILL"/tests -v`。覆盖快照、范围外变更、文件状态、路径保护、叠化、字幕和颜色分流。实测范围见 [VALIDATION.md](../VALIDATION.md)。

行为场景见[选片](../evals/evals.json)和[剪辑](../evals/scenarios.json)。已有数据检查的合成测试和编辑决策的无工具走查分别记录，不把文档匹配或模拟 API 叫作真实剪辑/听审测试。
