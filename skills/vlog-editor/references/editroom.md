# Editroom 粗剪与精剪

## 版本与确认

- **新片、整片推倒重剪。** 自主选片、试配。先在可编辑的 `.room` 中完成连贯的开头、中段和结尾。按[首版包装与画质](../SKILL.md#首版包装与画质)把主题花字片头、创意画面衔接和包装剪进整版，结合原声和选定的配乐判断效果。导出[完整 Demo](delivery.md#导出)，复查看听后给一个主播放链接。无需用户先审候选、试样、字稿或歌单。
- **另剪短版或改画幅。** 保留原版，独立编排时从工程副本开剪。重排故事先交该版 Demo。只改导出规格沿用当前授权，另存输出。
- **待确认。** 将工程相对路径、已保存基线、Demo 版本、播放路径和反馈记在[当前计划](edit-handoff.md)。用户只要求改一处时在粗剪内修改、复看受影响段落和两侧，交整版。局部认可、回答定点问题、技术通过或沉默都不代表确认全片。
- **已获授权。** 用户确认完整版本或明确指定该版进入精剪，记下版本、原话与授权范围，尊重“先别做”等限制。直接在同一工程续做。需替换代理时按[回接原件](edit-handoff.md#回接原件)核准同一剪点。

## 接入与目标

主会话是唯一写入者。先查本轮授权、工作目录、上次用的工程、运行中的应用及任务。默认找系统或用户“应用程序”里的 Editroom.app。可用 `EDITROOM_APP` 或 `--app` 指向本机的应用包。尚未运行时启动核实过的应用，已有实例保留窗口和标签。先探测再打开含特殊选音的旧工程。

从工作区根运行。以下例子共用 P、R 和 S。P 是旅行目录，R 是相对 P 的原生工程，父目录先建好。

```sh
P=projects/my-trip
R=edit/main.room
S="$VLOG_SKILL"/scripts
uv run --project "$VLOG_SKILL" --frozen python -B "$S/editroom.py" probe add_clip set_source_audio_tracks set_sequence export
```

核对应用路径、PID、版本、监听端口、工具名和本轮会用的参数。脚本按进程查本地 MCP，连到该进程独占的回环端点，不改全局配置。多个候选时在子命令前指定核实过的 `--pid` 或 `--port`。若直接用应用的 `--mcp` 标准输入输出连接，也须确认接通的是目标实例。每次连接先读 `tools/list`，按返回参数和实际媒体判断能力。相同版本号可能支持不同功能。自动更新沿用本机选择，剪辑不要求 Local Magic、Apple Intelligence 或额外编辑软件。

```sh
vlog_editroom_current() {
  uv run --project "$VLOG_SKILL" --frozen python -B "$S/editroom.py" --project "$P" --room "$R" "$@"
}
vlog_editroom_current status
```

- **已有工程**先核对完整路径。已在前台用 `status`。已确定要打开或切回本片才用 `vlog_editroom_current open`。返回 `was_open=true` 可能只是选中了旧标签，不能证明落盘后重开。手动切换、路径冲突、工程失踪时停止写入，先找原件与本轮状态。
- **本片第一次建工程**确认没有现成的目标 `.room`，用 `vlog_editroom_current new`。下列例子是横版 SDR 4K60。按实际画幅与[色彩路径](diagnostics.md#颜色)设置，先设序列再导入。试看片可以降低导出分辨率，保留正式剪点。
- **每次写前**核对 `get_project` 的路径、序列、片段 ID 和锁定轨，用 `list_media` 对齐素材。HTTP 请求沿用初始化的 `Mcp-Session-Id`。读工程会更新绑定，切错标签时不得凭重试重新认领。脚本写前后均核路径，可用 `vlog_editroom_current --expect "$REV" run …` 防止按过期状态写入。REV 取上次返回的 `revision`，只反映可见时间线字段，不能替代恢复点。超时或部分成功先查实况，避免重复添加或导出。

## 媒体来源与例外

先从[原件入轨](#录入与分轨)。例如取长片第 2.5 秒起的 3 秒，导入一次原文件，片段保留 2.5 秒的源入点。缩短、换序或再用另一段时改时间线。项目内原有的照片、音乐和录音也直接引用各自的文件。

| 遇到的情况 | 处理与核对 |
| --- | --- |
| 原件离线、导入失败 | 先查挂载、路径、权限与指纹，再用代表段确认解码问题。挂载失效时保留原绑定，报告受阻项。 |
| 实测播放跟不上 | 先试降低预览负载。确需代理时，只为受影响素材制作，核实时间、方向、声音和[回接](edit-handoff.md#回接原件)后再扩大范围。 |
| [Live 动态](live-photo.md#将-live-动态交给-editroom) | 导入已核实的配对视频或稳定提取的 MP4。导入静照只得到静帧。检查实际动作、源秒、显示方向和录音。 |
| 容器或独立录音无法直接取用 | 优先无损提取所需流或转封装。确需转码时保留所需画质、色彩、时间映射和声音。 |
| 原生能力达不到镜头效果 | 优先叠加可关闭的透明层。效果需要底片像素时，只渲染有关区间与必要余量，保留原件、参数和可重做的源。 |

首次遇到同类例外，在[当前计划](edit-handoff.md#最小可核对信息)记下实测限制或效果需要，关联实际受影响的素材和区间。可复用的生成物按[共享资产](shared-assets.md)登记，临时试片放缓存。用保存后的 [`sources`](edit-library.md#检查正在剪的内容) 对照实际用途和来源。若普通镜头只有从零开始的本地短片，先查清来源并恢复原件剪点，再继续同类操作。

## 录入与分轨

按[人工排除](selection.md)检查全部获准区间。只导入本次需要的文件，文件夹可能连带导入或持续监看。下面的路径和 ID 需按实际输入替换。带引号的路径可把 JSON 从标准输入送入 `run import_media -`。

```sh
vlog_editroom_current run set_sequence '{"width":3840,"height":2160,"fps":60,"hdr":false}'
vlog_editroom_current run import_media '{"paths":["/path/to/originals/departure.mov","/path/to/approved/ambience.wav"]}'
vlog_editroom_current status
vlog_editroom_current run add_clip '{"asset_id":"VIDEO_ID","track":"V1","start":0,"source_start":2.5,"duration":3}'
vlog_editroom_current run add_clip '{"asset_id":"WAV_ID","track":"A2","start":0,"source_start":1,"duration":3}'
vlog_editroom_current run set_audio '{"clip_id":"WAV_CLIP_ID","gain_db":-8,"fade_out":0.3}'
```

1. 从导入结果和 `status.media` 按来源、完整相对路径、指纹和素材 ID 对号。秒数从 0 起，`start` 为成片位置，`source_start` 为源入点，原速段 `duration` 为取用时长。以 `added` 和随后读到的实际片段 ID 记录每次摆放。照片可能缺 `asset_id`，保存后可由同一片段 ID 在 `project.clips[].assetID` 找回，脚本标记 `asset_id_from=saved_room`。
2. V1 在底，V2 及更高轨放补充画面、字幕、透明动效等。按需用 `add_track`，重读实际轨名。先看占用与锁定，给关联声音也留足空间。脚本检查新增片段、标题和色块的目标区间。移动、裁边、变速及跨轨连带变化另核完整清单。相邻镜头共用同一帧边界换算的秒数。`get_project` 可能只显示三位小数，遇到舍入冲突先保存，核对 `sources` 的精确区间再接，不挪一帧凑数。
3. 原声跟随画面时保留链接。需要[声音先行、延续](sound-design.md#声音的进出)或只换画面时，先保存同步点和各路源区间，再按需 `detach_audio`，重查新 ID、位置、试听与剪口。把环境、音乐、音效等分开，用实际音频片段 ID 设增益和淡变。`set_audio` 的淡变作用于传入对象，传视频或标题会改变画面。
4. `trim_clip` 改时间线边缘，`ripple` 会牵动其他片段。恒速慢放按[源事件映射](edit-handoff.md#慢动作是显式能力分支)核实 `set_speed` 前后源段、记录时长、关联音频及后续位置。变速曲线、倒放和冻结另验实际取帧。

横片放入竖拍视频后，先看 `status.portrait_checks`，按[完整竖幅与实际像素](live-photo.md#竖拍视频进横片)确定主次、位置和大小，再做推拉与转场。重开旧工程也核对一次。对已经做成横版的载体，向上查到原视频。

## 同一文件的独立录音

- **常规剪辑**省略 `source_audio_track_ids`，保留旧版默认声。一路立体声的左右声道属于同一录音。没有专门选轨能力时，仍用默认声和获准的外置音轨完成剪辑与交付。素材库预览、默认转写可能只反映第一路。
- **冷开**先等 `list_media` 中的 `source_audio_loading` 结束。`status` 有界等待。仍在 loading 时稍后重查该文件，missing 时查挂载和绑定，default_only 表示接口未给选轨信息。已声明有声却没有可用录音时查真实流、解码能力及缺失标记。不要把加载、无声、丢失和版本差异混为一谈。
- **明确要某一路或混多路**先核实该素材 `source_audio_tracks` 的 ID、时长、起始偏移、声道及各自内容。新增时把实际 ID 数组交给支持该参数的 `add_clip`。重选用 `set_source_audio_tracks`，传视频 ID 或其关联音频 ID 和**完整**目标集合，省略的录音会被移除。仅选择时不要把其他路一起混进来。
- **回读**以视频 ID、关联片段 ID、`asset_id`、`source_audio_track_id` 和 `uses_default_audio` 核实。A1 可能仍是先选的领夹麦，A2 才是相机。被移除的音频 ID 不能再用。保存重开后对照音频片段的 `sourceAudio`（id、isFirst、file），逐路核增益、同步及实际导出。
- **无法保留选音时**保护原 `.room` 和已选录音。缺能力的版本不要打开后覆盖它。指定录音不能降级成第一路。若能从授权原件确认源流和起点，可只把所需区间无损解出为独立本地音轨，核对采样率、声道、偏移、波形与实际声音，再在 Editroom 中与画面对齐并消除重复原声。Editroom 录音 ID、容器流索引、声道序号不能互换。转封装、移动或重绑后重新验证。无法核实时只报告受影响部分，继续独立工作。

## 保存与恢复

修改前核对实际基线、反馈对应的片段与可改范围。创作建议不扩大执行授权。按[分工](../SKILL.md#工作区与权限)需要独立复核时，交付源区间与排除、目标工程、轨道、拟改项、锁定项、恢复办法和改后检查，通过后只执行核定部分。

```sh
vlog_editroom_current status
# 保护确认版或高风险修改前，先保留有效的磁盘版
vlog_editroom_current checkpoint edit/before-fine.room
vlog_editroom_current sources
```

- 保护确认版或准备高风险修改时，用 `checkpoint` 留同目录、不同名的可恢复基线。它离线逐字节核对，只复制工程文件。手动修改尚未同步时，先保护上一份有效磁盘版，再核实要保存的内容。保留依赖的原片与[共享资产](shared-assets.md)，日常小修沿用工作工程。
- 确认无需再编辑的轨道可用 `set_track` 锁定。应用锁轨后仍可能允许静音或改电平，脚本要求将获准的解锁单独执行。核对整条时间线的锁定、独奏、隐藏、静音、增益和关联关系。用户锁定的决定始终有效，应用里能编辑也不能越界。
- `sources` 离线读已保存的摆放、关联与源秒。按[原件检查](edit-library.md#检查正在剪的内容)补足标出的额外依赖。在比较过的原生 v1 结构以外先小试。工程文件只由 Editroom 写，脚本不改内部 JSON。
- 改后 `save_project`，确认 `saved_mapping_issues` 为空。它只核部分映射、选音与时间。按实际权限比较[保存前后文件](../scripts/README.md#editroom-工程核对)，再单验处理效果。确认版、精剪交付和迁移后在不会中断他人的时机重开目标文件，复查片段、声音、标记、标题、效果、媒体在线和输出。不要关闭用户的其他标签或窗口。
- 出错先停相关写入，保留当前文件。将 `R` 指向基线，执行 `vlog_editroom_current checkpoint edit/restored.room`，换成未用过的文件名。再把 `R` 改为恢复后的文件，执行 `vlog_editroom_current open`。核对工程身份、依赖、选音、锁定项及受影响段落后再续做。仅有时间线摘要或 MP4 无法恢复原生工程。
