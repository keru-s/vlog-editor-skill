# Editroom

## 版本与确认

核对用户指定版本、最后保存的工程、反馈、锁定项和允许变更。已有授权沿用原范围。局部认可或技术通过不能代表整版确认。新片或[重排故事](editorial.md#整片试排)先交完整 Demo，确认版本与授权后在同一工程精剪。独立短版、改画幅或重新编排先留副本。记录工程相对路径、版本、播放文件、确认状态与未解决的问题。

## 修订前核对关联层

把反馈定位到对应版本和成片时间。局部修改只查该处及相邻影响。用户举例指出一类问题且授权整片修订时，逐处查同类位置。先对照[实际摆放](edit-handoff.md#从源事件定位图层)找出依赖这次改动的层。

- **删一句话**，查原声、字幕、跟着出现的数字或花字、等它回答的镜头和为它压低的配乐。对听原曲与工程用的文件，压低可能已经混进文件。
- **换一镜**，查同步声、跟踪点、转场两侧余量和地名首次出现的位置。

只改获准的关联层，遇到锁定冲突就保留该项并说明。保存后[核对工程差异](#保存与恢复)，再用[实际输出](delivery.md#实片复查)验收。

## 接入与目标

使用[工作区环境](setup.md)。确认应用和活动任务，必要时启动核实过的 Editroom。保留用户其他标签。执行写入前先探测本机实际工具和参数。多个实例时用 `--pid` 指定核实的进程。非默认安装用 `--app` 指定应用包。不要靠写入试探当前标签。

```sh
P=projects/my-trip
R=edit/main.room
vlog editroom probe
room() { vlog editroom --project "$P" --room "$R" "$@"; }
```

首次建工程先确认没有已有版本，创建 `"$P/edit"` 后执行 `room new`。已有目标用 `room status --summary` 核对，明确要切换到该文件才执行 `room open`。检查路径、序列、轨道、媒体与源录音。跨步骤可用 `room --expect "$REV" run …` 检查前次 revision。切错标签、超时或部分成功时停止写入，先查实际结果，避免重复编辑。

只查本次参数，例如 `vlog editroom probe remove_range`。`tools` 来自运行中的应用，`outside_run` 说明专用入口或限制。换版本后重新探测。项目脚本缺方法时先用这里的 `room run`，不要把脚本的命令表当作编辑器能力上限。

## 按目的选命令

| 要做的事 | 先用什么 | 影响范围 |
| --- | --- | --- |
| 剪去一段时间，后面统一提前 | `remove_range` | 自动切开跨界片段，移除区间，后段统一前移 |
| 插入一段空白，后面统一推迟 | `insert_gap` | 按 `at` 切开穿过该点的片段，腾出 `duration` 秒 |
| 只删几个对象 | `delete_clips` 一次传 `clip_ids` | 连带关联片段。保留时间用 `ripple:false`。开启波纹后空闲轨上的后续内容也可能移动 |
| 改一镜长度且后段跟随 | `trim_clip` 加 `ripple:true` | 缩短会从未锁轨抽掉时间。加长时正在播放的音乐可保持连续 |
| 移位、复制、切开一个对象 | `move_clip`、`duplicate_clip`、`split_clip` | 关联音画一起操作，一组只发一次。移位或复制前核实各目标区间空闲 |
| 一组镜头同色、标题同样式 | `set_grade`、`set_title_style` | 一次传 `clip_ids`，只写共同参数。保留不同文案就省略 `text` |
| 批量上字幕、校字 | `set_captions` 的 `clip_ids` 或 `edit` 数组 | 样式共用。省略 ID 可能涉及整轨，尤其注意 `remove:true` |
| 整轨调音或静音 | `set_track` 的 `gain_db`、`muted` | 只改某几句、淡入淡出用 `set_audio` |
| 同批导入、移除标记 | `import_media.paths`、`delete_markers.marker_ids` | 一次传确切文件或标记列表。只导入核准的文件 |
| 查一帧或试听一小段 | `get_frame` 或 `set_in_out` 加 `export` 的 `range_only:true` | 先记下原入出点，完成后恢复。局部检查不能代替整片交付 |

### 整段收口

例如剪掉时间线 12 到 17.5 秒。先用 `room status --span 11 19` 看两端及相交片段、轨道、字幕和后方片段数。时间单位是**时间线秒**，用原帧号除以序列帧率，应用会对齐最近一帧。核实获准范围、锁定项、[保存基线和恢复点](#保存与恢复)。把刚核对的 `revision` 填入 `REV` 后只发一次。

```sh
room --expect "$REV" run remove_range '{"start":12,"end":17.5}'
room status --span 11 14
```

- 只想给新镜头让位，改用 `room --expect "$REV" run insert_gap '{"at":12,"duration":2}'`。多处独立删段按原时间从后向前，逐次沿用返回的 revision。
- 两个命令默认作用于所有未锁轨。只处理部分轨时加 `"tracks":["V1","A1"]`，把关联音画选全。别传空数组。底乐、旁白或叠层跨过边界会被切开，先判断该随剪、保持连续还是局部重做。要留一条连续的音乐就明确选其他轨。
- 核对 `range_check` 的位移、完整移除和平移数量，再查接缝。跨界切片可能换 ID。语音字幕随其音频走，独立标题随所在轨走。**章节标记、入出点、外挂字幕与外部剪辑清单单独核对**。回执的 `review_markers` 列出从剪点起的标记，按内容决定哪些用 `set_marker` 更新，入出点用 `set_in_out`。复听接缝，核对转场余量后保存。
- 只有应用确实缺少该命令，或各段位移不同且无法用区间表达时，才逐项规划移动。超时或报错时先读回，不能接着再移一遍。

### 控制读写量

- `status --summary` 只看概况、锁定轨和 revision。`status --span 20 25` 返回局部片段、相关素材和区间内标记。都保留整份工程的保存差异提示。要查未上轨媒体、全部标记或交付时用完整 `status`，大结果在本地按字段筛选。新建或打开也支持这两种视图。
- 同值先用原生列表，例如 `room run set_grade '{"clip_ids":["A","B"],"exposure":0.06}'`。不同参数才传对象数组，例如 `room run set_audio '[{"clip_id":"A","gain_db":-6},{"clip_id":"B","gain_db":-9}]'`。替换为实际 ID。
- 已有排片表时用 `room run add_clip - < placements.json`，每项按下文单镜参数写。新增片段的 `ids` 按输入分组，含关联声音。支持数组的工具见 probe 的 `per_item_array`。数组共用会话，仍逐项核验和写入。中途失败保留已完成项，按提示复查当前项，别重放整批。整段统一移动不要传几百项 `move_clip`。
- 正常修订按一段完整意图保存和复核。用上一步回执继续，只在需要实际内容时再查状态。要撤销或重做，先确认活动标签、最后一项操作及授权，核对 revision 后用 `room --expect "$REV" run history '{"action":"undo"}'` 或 `redo`。每个原生操作独立撤销，批处理无法一次回滚。

### 就地查找与预览

限已获准的工程和素材。按对白或画面找已导入片段用 `search_media` 的 `said` 或 `shows`。结果是文件秒。缺转录时对单个素材用 `get_transcript`，需要逐词时间才加 `words:true`。`analyze_media` 可查音频节拍或画面候选，仍要实际看听。素材备注和识别结果只作线索。

```sh
room run get_frame '{"time":12.4}' --image edit/cut.png
room run look_at_media '{"asset_id":"VIDEO_ID","times":[1,3,5]}' --image edit/source.jpg
```

前者看成片时间，后者看文件时间。预览保存在项目内新文件，响应只返回路径与说明。需要现场定位可用 `playback` 的 `seek`。跨项目共享的素材备注、外部下载和交给 Magic 自动改整片均不在工程命令内。

## 录入与分轨

先用[素材库](media-library.md#反馈与取用)核对指纹、人工排除和源区间。只导入选中的原文件，保留剪点可调。独立配对 Live 直引已核实的视频。JPG 内嵌动态按视频子项的指纹和源秒准备，返回的 path 相对 root 指定的原片或项目目录。

```sh
vlog prepare_live --project "$P" --asset "海边.jpg" --fingerprint "$VIDEO_FP" --start 0.2 --end 1.5
```

提取会保留整段动态和原声。仅部分获准时禁止整段持久化，按授权取段并记录源偏移。不要导入临时提取文件。其他例外只处理受影响部分，保留源身份、区间、方向、色彩和回接方法。复用前检查[资产](shared-assets.md)。

下例为横版 SDR，按实际交付要求设置。替换占位路径和 ID。首次先少量导入、添加并保存，核对实际引用后再扩展。重复使用同一原件只需分别设置剪点。

```sh
room run set_sequence '{"width":3840,"height":2160,"fps":60,"hdr":false}'
room run import_media '{"paths":["/path/to/originals/departure.mov"]}'
room run add_clip '{"asset_id":"VIDEO_ID","track":"V1","start":0,"source_start":2.5,"duration":3}'
room run save_project
room sources
```

- 直接用导入回执 `result.imported` 的素材 ID。大批导入和调色可在本地解析回执，只把需要的字段传入上下文。start 是时间线秒，source_start 是原片秒。相邻剪点共用帧边界。界面可能舍入到毫秒，冲突先查保存后的精确时间。恒速段源时长为时间线时长乘倍率。倒放、定格、变速曲线和转场两侧余量单独核实。移动、变速、波纹裁切后检查后续位置及关联音频。
- 按实际轨名摆放，V1 在底。横片中的竖拍保留完整原幅，检查 status.portrait_checks、转正后的像素和动画最大放大。fit_scale 给出避免放大的参考。预合成可用 `vlog room_framing --source 1080 1920 --canvas 3840 2160 --window 900 1600`，有裁切用 --crop 指明实际源区域。检查清晰度、运动和主体位置。
- 先用原生图层和参数。需要独立包装时按镜头设计，保留源文件和透明层。合成后检查文字可读、透明边缘、遮挡与实拍细节。画质有疑问时回查原件和导出同一帧。

## 同一文件的独立录音

普通视频保留原声链接。立体声左右声道属于同一路录音。明确选轨时等 loading 完成，核对 source_audio_tracks 的录音 ID、内容、偏移、时长和声道。add_clip 的 source_audio_track_ids 或 set_source_audio_tracks 取完整目标集合，漏传会移除既有选择。保存后核对关联 ID、默认声、实际选音和导出听感。缺少选轨能力时不要覆盖已选音工程，指定录音不能默认为第一路。

分离声音前记录同步点。设置电平与淡变用实际音频片段 ID，传视频会影响画面。只换歌时保留画面、原声和锁定剪点。对白是否清楚、切口是否突兀以实际听到的混音判断。

## 只改一处音量

用 `vlog editroom probe set_audio` 查看实参，核实授权覆盖完整的目标音频片段。只改片内几秒时先明确边界和连带影响。保存基线后，以下例子把指定片段设为 −9 dB，替换实际 ID 和目标值。

```sh
room --expect "$REV" run set_audio '{"clip_id":"AUDIO_ID","gain_db":-9}'
room run save_project
room status --span 12 15
```

把 12 和 15 换成目标起止秒，核对实际增益，按下节检查差异。复听导出中的该段与两侧。

## 保存与恢复

- 风险修改或保护确认版前先核对磁盘版本，用 `room checkpoint edit/before.room` 留同目录未占用的逐字节副本。副本不包含媒体或未保存的修改。涉及独立复核时交代目标、授权、排除、锁定轨、改动与恢复步骤。
- `room run save_project` 后看 `room status --summary` 的 saved_mapping_issues，按改动范围检查时长、链接、选音、标题、效果和轨道状态。限定修改可用 `vlog room_diff --project "$P" edit/before.room "$R" --allow "CLIP_ID:gainDB"`，按实际字段列明允许且必须发生的变化。增删用 --add、--remove 加 ID。锁定范围不随授权列表放开。
- 检查上例整段删除用 `vlog room_diff --project "$P" edit/before.room "$R" --remove-range 12 17.5`，插空则换成 `--insert-gap 12 2`。如只动部分轨，追加同样范围的 `--tracks V1 A1`。只汇总精确平移和完整移除，跨界裁切、新片段、标记等仍会列出并要求复核。不要批量放行所有差异。
- 异常时保留当前文件，令 R 指向基线，用 checkpoint 另存未用过的恢复文件，改 R 再 open 核验。工程只由 Editroom 编辑。精剪交付前实际重开核验，was_open=true 只表示切换标签。最后做[交付检查](delivery.md)。
