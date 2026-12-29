# 素材库

从[工作区环境](setup.md)运行，P 指向本次旅行。先核对[反馈与取用范围](#反馈与取用)。已有库按编号或路径用 lookup，按内容找片用[检索](#检索与修订)。这些命令可能创建库锁或补建旧库编号索引。要求项目零写入时只读已有材料，缺证据处标待查。

```sh
P=projects/my-trip
vlog media_library lookup --project "$P" --asset A000001
```

缺库、记录过期或用户要求更新时，获准扫描整个 media_root 才用 refresh。续做缺口用 status，它会检查全库原件。只授权少数文件时按指定范围核查。`--limit` 控制每页条数，继续同一次查询时将 `next_offset` 传给 `--offset`。写入后从头查剩余待办。

```sh
vlog media_library refresh --project "$P"
vlog media_library status --project "$P"
```

## 原件、排除与隐私

- SQLite 位于 `analysis/library/catalog.sqlite3`。refresh 复用路径、大小和纳秒修改时间相符的技术记录，重试失败项。旧库首次刷新可能需重新检查 JPEG 内嵌动态。旧清单不再更新。保留数据库、历史决定和原工程。看 scan_errors、skipped_links、unsupported_extensions、probe_errors、motion_scan_errors 和 blocked，失败或素材离线时不要当作已看完。
- 自动读取 `analysis/decisions/` 下的 JSON、JSONL 和已登记文件。项目内其他历史决定首次用 `refresh --decisions "$P/文件.json"` 登记，可列多个。旧照片组逐张排除，父照片 drop 同时排除内嵌动态。动态单独 drop 只作用于对应源秒。keep 不抵销 drop，身份不明或要求撤销时保留原记录，核实明确人工决定后再处理。
- 已建库的原件在读取、预览或传输前核对最新 lookup 的 eligible、source_fingerprint 和 allowed_ranges。单独提供的片段可按授权直接看听，涉及已有项目仍先查历史排除。照片不可拆，视频按左闭右开源秒。以用户授权和未排除范围的交集为限，连同上下文一起检查。
- 元数据调用也可能上传整份文件。只准本地处理时只用已确认留在本机的能力。只准传片段、某路录音或静音画面时，先在本地精确解码重编码，仅保留允许的时间、轨道和模态，去掉元数据，复核边界再传。请求窗口、关闭返回音频或关键帧流复制都不能代替上传前裁切。
- JPG 可能含额外的 MP4 和原声，静照单独获准时先解码为干净的单帧。独立 MOV 和照片分别登记，核实后用相同事件关联。只对 JPG 内嵌视频使用 lookup 返回的子项路径和指纹。可在脚本中用 `with motion_photo.materialize_motion(project, media_root, motion) as path:` 临时本地读取，再按允许范围取段。临时路径只在上下文内有效。

## 看听与记录

只做技术盘点时交清单状态和失败项即止。照片看转正后的完整主图，HEIC 注意缩略图或局部瓦片。视频和 Live 动态优先通过当前会话的原生视频输入看听，先核对[授权范围](#原件排除与隐私)。

### 原生视频理解

**按事件看。** 可直接输入视频时，省去预切、抽帧和转写。短片连着同期声看完整动作。长片先找场景和声音变化，已知时间就直达那一段。跟着一次谈话从开口听到回应，跟着一次转弯从前景遮挡看到海湾露出。工具需要分次返回时，跨页接着看听同一件事。前后文限于同一连续获准区间。

**使用 `video_view` 时**，直接传宿主给出的已上传视频引用。本地文件确认整份可传后调用一次 `get_metadata`，后续复用同一 `source_ref`。需要同期声且能听音时一起请求 `frames` 和 `audio`。有 `next_cursor` 就保持参数不变续页。即使 `audio_status=present` 也要核对声音实际截止到哪里。`pending` 表示还没返回，可续页或单独请求该段音频。区分无音轨、未取得音频和实听安静。

**回看决定剪点的几秒。** 听到笑声却没看到缘由、相邻画面跳过动作时，缩小时间窗、提高取样帧率，带上前后声画。比如同伴放下手又挥了一次，回看中间的停顿，听清画外喊声，再定入出点。不确定谁在回应就保留疑问。

**主动找短动作。** 眼神、掠过镜头的前景可能没有声响，概览里前后两幅画面也可能相同。找这类瞬间时，在可能发生的区间主动加密回看。只看过稀疏采样时，不要断言原片里没有。要借遮挡切到下一景，用[原帧核对](delivery.md#逐帧定位)哪几帧遮满画面。

**格式或大小受限时**，在本地制备获准的兼容片段，保留源时间映射再交给原生视频输入。只能取得静帧或转写时，用来定位候选，写明未核实的运动、语气或同步。

### 写入观察

仅在获准建库或更新时写入。完整建库按 `status.next` 的 `needs` 和 `gaps` 补齐缺口，包含竖拍和未入选素材。只缺声音就补听。相连的缺口放在一起，按事件决定一次看多少。需要上下文时先核对 `allowed_range` 和本次授权。

每行 JSONL 写一张照片或同一来源的一段观察，路径相对原片根。长镜头可以整段记录。值得单独找到的动作另记源秒，与整段共用事件名。在画面描述里写清变化，例如“前景雨伞向左让开，右后方的人放下手又挥了一次”。有依据时补 `people`、`shot_scale`、`subject`，同场沿用一致叫法。保留实听原话，把推测留在 `uncertainty`。下面的例子里，离岸画面看了 45 秒，中间有 3 秒录音尚未听取。

```jsonl
{"relative_path":"海边.jpg","source_fingerprint":"123:456","visual":"白船在画面右上","events":["离岸"],"evidence":{"method":"原图","image_seen":true}}
{"relative_path":"船.mov","source_fingerprint":"789:123","start":4,"end":49,"visual":"白船驶离码头，同伴放下手又挥了一次","sound":"开头响起汽笛，结尾有人笑","events":["离岸"],"evidence":{"method":"原生视频","visual_ranges":[[4,49]],"audio_ranges":[[4,22],[25,49]]}}
```

- `start`、`end` 用原片秒数，含头不含尾。裁出的小片按实际偏移换回源秒。直接看原片时，已是源秒的时间戳保持不变。无法核对起止时只留定性判断。
- `evidence.method` 写实际看听方式。画面用 `visual_ranges` 记已看区间，声音用 `audio_ranges` 记实听区间，可以各自缺段。只看或只听时只写相应字段。台词用 `transcript` 和 `evidence.transcript_ranges`，转写不计实听。
- 只有采样画面时，用 `frame_times` 记返回的采样时间，别把请求窗口当作已看区间。核实动作后可补写对应的 `visual_ranges`。工具没有提供帧时间或版本时省去这些字段。分页工具收完对应页才写 `more_pages=false`，不分页时省略。

```sh
vlog media_library add --project "$P" --observations "$P/analysis/batch.jsonl"
vlog media_library status --project "$P"
```

报告待看、待听、仅采样的秒数和排除、阻塞项。默认 `status` 沿用旧库采样记录，`described` 允许仅有采样画面。`sampled_only_seconds` 单列尚无已看区间的采样时长。完整建库时用 `status --review-samples` 查漏，已听的声音无需重听。只能取得采样的部分如实列明。单个剪点直接回看该处和两侧即可。

## 检索与修订

**找备选。** 整片选片、查无结果或候选太相似时，按动作、景物、原话分组搜。已知准确事件名或在命中记录里找到 `events` 时，另查同场。只查指定事件可直接用第二条。下面以[第二次挥手](shot-sequences.md#从一个瞬间向外找)为例。

```sh
vlog media_library search --project "$P" --query "挥" --query "岸线" --query "汽笛" --brief
vlog media_library search --project "$P" --event "离岸" --variety --brief
```

`--event` 和 `--highlight` 会限制每一组关键词。重复 `--query` 分组找，`via` 标明命中组。同组用空格或逗号分词，要求证据时间有交集。只有采样画面时，采样点要落在实听区间内。`--query "挥手 汽笛"` 会漏掉先挥手、后鸣笛的两段独立记录。即便时间重合也要回听回看，不能据此认定谁在回应谁。

**同场挑镜头用 `--variety`。** 每组查询按素材类型、画面或声音等通道、有无人和景别轮换，同组内再轮换文件。只改变顺序，保留全部命中。它会先读完匹配记录，适合具体事件或关键词。精确查找可沿用默认顺序。翻页沿用相同参数和 `next_offset`。简报会带出已有的景别、镜头、清晰度和推荐理由。`sampled_only=true` 表示只有采样画面。

合并两路命中，按路径、指纹、源区间和通道辨认重复记录。照片和内嵌 Live 可能共用 `asset_no`，两者分别保留。按[原件与排除](#原件排除与隐私)用 lookup 查状态、反馈和可用区间。缺少标注的机位仍有机会，放开事件名和评级，沿同地相邻拍摄、另一台设备或同一长镜头继续找。

**比较取段。** 用[原生视频理解](#原生视频理解)在目标画幅对看候选。遇到只有游客背影、遮挡或定格可用的关键地点，回看进场、等待、离场的连续原片，找人流散开、对焦落稳、光打进来的几秒。对齐连拍和 Live，检查眨眼、表情、手势及重叠动作。照片本身有更好的神态或叙事价值时保留它。晃动画面里的好对白可以[分开取用](music.md#保留原声另配画面)。选定前把最有差异的候选[放回邻镜比较](shot-sequences.md#换视角试剪)。

**排查旧库漏检。** 获准查全库时看 `status.event_index`。在所有有效观察中，`with_events / observations` 表示直接标了事件的条数与总条数，`paths_with_events / paths` 按来源计。照片与内嵌动态分开计，配对带出的命中不算直接标注。即使每条都有标注，同一场仍可能用了不同名称。

**获准更新库时**再选写入方式。

- add 按路径、指纹、区间和通道更新。重放相同证据保留补标，改正文会整条替换，先读取原记录。冲突批次回滚。
- enrich 用 --observations 传同一身份和 lookup 返回的 channel，仅补 people（present、absent、unknown）、subject、shot_scale、lens、sharpness 或成对的 highlight（high、normal、weak）与 reason。照片不填秒数。可用 search --highlight high。
- bind 用 --observations 每行传 asset_no、relative_path 和 source_fingerprint，给已核实的原件加旧号。旧号不能转给替换文件。

## 反馈与取用

检索前核对旧决定适用的版本、位置、原件、源秒和声画范围。已登记的排除按[原件规则](#原件排除与隐私)执行。旧版未选只代表当时的取舍。旧筛选表先查依据，限制不明时避开相关范围。

**带条件的反馈**如“这版别放片尾”“这段只用声音”，获准记录时只将原话和适用范围写进当前剪辑计划。检索、预览、复用和导出前逐层核对。工具无法代查这些条件。

调用 `edit_guard` 用项目内独立 JSONL，放在决定目录之外。每行列 relative_path、source_fingerprint。视频和动态另列 source_start、source_end。

- **核实实际取用**用 `vlog edit_guard check --project "$P" --input "$P/analysis/use.jsonl"` 检查全部取段，可加 layer 和 segment_id。
- **记录项目级取舍**仅限用户明确对原件或源区间的声画整体作出决定时。加 status（keep 或 drop）和原话 note，不带 layer、segment_id。用 `vlog edit_guard feedback --project "$P" --input "$P/analysis/feedback.jsonl"` 保存。原样保留生成的带哈希决定文件，重新检查相关检索、缓存和时间线。
