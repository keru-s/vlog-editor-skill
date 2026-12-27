# 素材库

从[工作区环境](setup.md)运行，P 指向本次旅行。只找素材时先 search 或 lookup。没有库、发现过期记录或用户要求更新时才 refresh。扫描会遍历整个 media_root，仅限获准目录。只授权少数文件时不要扫描父目录。

```sh
P=projects/my-trip
vlog media_library search --project "$P" --query "海边 笑声" --brief
vlog media_library lookup --project "$P" --asset A000001
```

只有获准全目录盘点或更新时才运行下面的刷新。续做缺口直接用 status。

```sh
vlog media_library refresh --project "$P"
vlog media_library status --project "$P" --limit 10
```

## 原件、排除与隐私

- SQLite 位于 `analysis/library/catalog.sqlite3`。refresh 复用路径、大小和纳秒修改时间相符的技术记录，重试失败项。旧库首次刷新可能需重新检查 JPEG 内嵌动态。旧清单不再更新。保留数据库、历史决定和原工程。看 scan_errors、skipped_links、unsupported_extensions、probe_errors、motion_scan_errors 和 blocked，失败或素材离线时不要当作已看完。
- 自动读取 `analysis/decisions/` 下的 JSON、JSONL 和已登记文件。项目内其他历史决定首次用 `refresh --decisions "$P/文件.json"` 登记，可列多个。旧照片组逐张排除，父照片 drop 同时排除内嵌动态。动态单独 drop 只作用于对应源秒。keep 不抵销 drop，身份不明或要求撤销时保留原记录，核实明确人工决定后再处理。
- 读取、预览或送给模型前核对最新 lookup 的 eligible、source_fingerprint 和 allowed_ranges。照片不可拆，视频按左闭右开源秒。以用户授权和未排除范围的交集为限，连同上下文一起检查。元数据调用也可能上传整份文件。只准本地处理时只用已确认留在本机的能力。获准传片段时本地精确解码重编码，仅保留允许的时间、轨道和模态，去掉元数据，复核边界再传。禁止用关键帧流复制代替精确裁切。
- JPG 可能含额外的 MP4 和原声，静照单独获准时先解码为干净的单帧。独立 MOV 和照片分别登记，核实后用相同事件关联。只对 JPG 内嵌视频使用 lookup 返回的子项路径和指纹。可在脚本中用 `with motion_photo.materialize_motion(project, media_root, motion) as path:` 临时本地读取，再按允许范围取段。临时路径只在上下文内有效。

## 看听与记录

技术盘点只交清单状态和失败项。完整建库时分批按 status.next 的 needs 查看照片、视频与原声，包含竖拍和未入选的素材。gaps 给出缺失范围，上下文不算已看。用 Agent 原生音画能力核实，照片看转正后的完整主图，HEIC 注意缩略图或局部瓦片。缺声音只补听。转写不能代替听音。无需用户逐批挑片。

每行 JSONL 写一张照片或同一来源的一段实证。下面是格式示例，替换为实际事实和源秒，路径相对原片根。事件使用稳定名称。区分观察、不确定性与剪辑设想。

```jsonl
{"relative_path":"海边.jpg","source_fingerprint":"123:456","visual":"白船在画面右上","events":["离岸"],"evidence":{"method":"原图","version":"未知","image_seen":true}}
{"relative_path":"船.mov","source_fingerprint":"789:123","start":4,"end":7,"visual":"白船驶离码头","sound":"汽笛后有笑声","tags":["海边"],"events":["离岸"],"evidence":{"method":"授权音画片段","version":"未知","frame_times":[4,5,6],"audio_ranges":[[4,7]],"more_pages":false}}
```

视频每段最多 30 秒，首尾与采样间隔不超过约 2 秒，快动作加密。frame_times 用实际帧时间，audio_ranges 写实听范围。只看到或只听到时只写相应字段。声音有缺口时和画面分行。收完对应页才写 more_pages=false。可写 transcript 和 evidence.transcript_ranges 标注台词。短片局部秒数换回原片时间。工具未提供证据时不编时间戳。

```sh
vlog media_library add --project "$P" --observations "$P/analysis/batch.jsonl"
vlog media_library status --project "$P"
vlog media_library search --project "$P" --event "离岸"
```

每批后重查缺口。中断从 status 续做。报告各类覆盖、待看待听秒数、排除、阻塞与可复查的例子。described 代表所记的采样和实听覆盖，不能证明逐帧看过。

## 检索与修订

想剪出[第二次挥手](shot-sequences.md#从一个瞬间向外找)里的不舍，分别找动作、能看出距离的景物和当时的声音。用库里已有的准确事件名。

```sh
vlog media_library search --project "$P" --event "离岸" --query "挥手" --query "岸线" --query "汽笛" --brief
```

重复 `--query` 分组找，`via` 标明命中组。同组用空格或逗号分词，要求证据区间有交集。`--query "挥手 汽笛"` 会漏掉先挥手、后鸣笛的两段独立记录。即便区间重合也要回听回看，不能据此认定谁在回应谁。

用 `--offset` 接 `next_offset`，查无结果也看缺口。用 lookup 按编号或准确相对路径核对状态、反馈与实际剪点。证据失效或命中排除时仅在允许范围补查。

- add 按路径、指纹、区间和通道更新。重放相同证据保留补标，改正文会整条替换，先读取原记录。冲突批次回滚。
- enrich 用 --observations 传同一身份和 lookup 返回的 channel，仅补 people（present、absent、unknown）、subject、shot_scale、lens、sharpness 或成对的 highlight（high、normal、weak）与 reason。照片不填秒数。可用 search --highlight high。
- bind 用 --observations 每行传 asset_no、relative_path 和 source_fingerprint，给已核实的原件加旧号。旧号不能转给替换文件。

## 反馈与取用

用项目内独立 JSONL，每行列 relative_path、source_fingerprint。视频和动态另列 source_start、source_end。用 `vlog edit_guard check --project "$P" --input "$P/analysis/use.jsonl"` 核实所有实际取用范围，可加 layer 和 segment_id。输入不能放进决定目录。

仅用户明确反馈时，用同样的原件字段，加 status（keep 或 drop）和原话 note，不带 layer、segment_id。用 `vlog edit_guard feedback --project "$P" --input "$P/analysis/feedback.jsonl"` 保存。不要编辑生成的带哈希决定文件。重新检查相关检索、缓存和时间线。
