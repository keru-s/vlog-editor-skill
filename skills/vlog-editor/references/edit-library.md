# 剪辑时维护素材

主会话负责写入。审片助手各交独立批次。沿用本项目的素材库、人工决定和当前剪辑清单。用户照常说想换什么，无须维护表格。

```sh
P="projects/<trip>"
S="$VLOG_SKILL"/scripts
L="$S/media_library.py"
G="$S/edit_guard.py"
B="$P/analysis/library"
```

## 查找与补写

1. 知道素材号或原件相对路径就查 `lookup`。找内容用 `search`，找替补或呼应用[分组检索](retrieval.md)，同场画面和原声按事件展开。在 lookup 的 feedback 里查指纹匹配的明确决定。另查未绑定的历史决定和项目文字限制。命中只代表有证据，取用前仍要核对动作、声音和剪点。
2. 发现新内容时，按[实际音画证据](media-library.md#记录格式)分批 `add`。按动作、反应、清晰度或说话内容变化分段，长片保留原件。只查一处就只补这一处。没有新发现时跳过写入。
3. 只补景别、主体或高光时，用 `enrich` 更新指定记录，保留原有描述和证据。回查一个有区分度的词，确认命中正确的源秒和通道。命令失败先核对指纹、端点和决定，别去掉检查重试。

```sh
uv run --project "$VLOG_SKILL" --frozen python -B "$L" search --project "$P" --query "踩水 笑声"
uv run --project "$VLOG_SKILL" --frozen python -B "$L" search --project "$P" --highlight high
uv run --project "$VLOG_SKILL" --frozen python -B "$L" lookup --project "$P" --asset A000042
uv run --project "$VLOG_SKILL" --frozen python -B "$L" enrich --project "$P" --observations "$B/marks.jsonl"
```

`marks.jsonl` 每行从 `lookup` 抄原件路径、指纹、channel 和原记录起止秒，照片省略时间。只填要改的字段。下例仅演示格式。

```jsonl
{"relative_path":"day2/2.mov","source_fingerprint":"789:123","channel":"visual+sound","start":4,"end":7,"people":"present","subject":"孩子后退避浪","shot_scale":"近景","sharpness":"红桶清楚，浪尖有拖影","highlight":"high","reason":"提桶后退的动作清楚，能听到水声和画外笑声"}
```

- 画面可填 people（present、absent、unknown）、subject、shot_scale、lens、sharpness。景别和镜头分开。焦段无法核实时不填。清晰度看主体和运动，不能照抄像素尺寸。
- 看过或听过的素材可填 highlight（high、normal、weak），同时写 reason。独立的好声音按实听区间标在声音记录上。未评留空。以上字段也可随 `add` 直接写入。
- 不要把候选意见、生成素材、混音或未经核实的旧转写填成现场观察。跨项目找高光时逐个查获准库，结果带项目名、短号、原路径、指纹和时间。取用前在来源库重查限制。

## 收到反馈

先从用户正在看的成片位置，按实际图层和声轨反查原件。人名、对象或边界不清时，暂停复用有疑问的组合，核实后再落决定。

| 用户意图 | 当轮动作 |
|---|---|
| 这次换个画面，声音留下 | 只改当前清单的画面摆放，保持独立声音映射。不写跨版本 drop |
| 这几秒以后别用、这张照片不要 | 明确原件后写 drop。源秒左闭右开，默认连同原声。整张照片的排除也作用于内嵌动态。只禁动态片段用动态子项路径和指纹 |
| 明确喜欢某个片段 | 同样定位后写 keep。保留理由，不能撤销以前的 drop，也不要求每版采用 |
| 只限制字幕、某个声轨、某类人物或特定场景 | 写进当前计划或适用的项目规则。工具不自动理解这些条件，不得扩大成整条原片禁用 |

`feedback.jsonl` 每行只写一项明确决定。视频填实际源秒，整条视频用 0 到已核实片长。静照不填秒数。note 留用户原话及出处。路径与指纹取自本项目库。

```jsonl
{"relative_path":"day2/2.mov","source_fingerprint":"789:123","source_start":4.65,"source_end":5.1,"status":"drop","note":"挡镜头的这几帧以后都不要"}
```

```sh
uv run --project "$VLOG_SKILL" --frozen python -B "$G" feedback --project "$P" --input "$B/feedback.jsonl"
```

写入后核对 `analysis/decisions/` 的决定文件，再查受影响的素材和清单。与禁区相交的观察退出检索，必要时只补允许范围。保留原决定和依据。强制撤销、仅删除部分限制等情形按[人工决定](selection.md)核实有效范围，不能用 keep 冲掉 drop。

## 检查正在剪的内容

用 [Editroom 命令](editroom.md#保存与恢复)的 `sources` 对照已保存工程。只读本片引用和文件状态，不扫描原片库。按 `placements` 逐一核对片段 ID、关联、轨道 ID、成片与源秒、选用的独立录音及相对路径。观察到的文件指纹要和本版计划、库中原件核实。静态照片按整张检查。原速或正向恒速的直接引用可从 `base_leaves` 取检查行。

[内嵌动态](live-photo.md#将-live-动态交给-editroom)的 placements 保留工程文件路径、Editroom 媒体 ID 和 `shared_asset_id`。已登记的原动态经核对后，正向恒速的 base_leaves 自动回到 `#motion.mp4` 子项的路径、指纹和实际选段。反馈落在对应动态源秒，不要按新生成的 MP4 写成另一条原片。

**先展开 `additional_checks`。** 转场要核前后镜头可能露出的两侧把手和关联音频。速度曲线、倒放、定格按实际映射还原。项目内代理、已裁素材和旧预合成沿用原始清单展开到每个原件。独立外置音轨、生成图形按录音来源和[资产记录](shared-assets.md)核实。工具不会从文件名还原隐含依赖，也不会自动把整版判为可用。

预览、导出或复用合成前，从当前制作清单展开所有实际取用的原件，批量生成 `leaves.jsonl`。画面、分离原声、画中画、照片序列每一张、遮罩底片、转场把手和尾音都要覆盖。只给出组名或中间文件时先还原来源，无法确认的部分换用可追溯的原件。独立生成的素材按制作清单另查。

```jsonl
{"segment_id":"s04","layer":"picture","relative_path":"day2/1.heic","source_fingerprint":"123:456"}
{"segment_id":"s04","layer":"sound","relative_path":"day2/2.mov","source_fingerprint":"789:123","source_start":5.1,"source_end":7}
```

```sh
uv run --project "$VLOG_SKILL" --frozen python -B "$G" check --project "$P" --input "$B/leaves.jsonl"
```

检查失败时撤换或裁掉冲突段。精确相接可用，任何正重叠都要处理。重新生成并检查当前清单。检查只覆盖提交的原件和已登记的决定，无法证明没漏图层、原声符合语境或同名副本等价。主会话要对照实际时间线和项目意见复核。换版不抄写历史用量。

## 已有项目接入

有 `analysis/library/接入说明.md` 时先核对接入进度和待处理限制。保留旧清单和人工决定。只导入已经能以相对路径和指纹核实的编号。下例中的 `ids.jsonl` 由主会话从现有对照生成，不能按新排序猜旧号，也不能把项目内另存的照片冒充原片根目录中的文件。

```jsonl
{"asset_no":"V42","relative_path":"day2/2.mov","source_fingerprint":"789:123","kind":"video","duration":12.5,"audio":true}
```

- 首次刷新前执行 `uv run --project "$VLOG_SKILL" --frozen python -B "$L" seed --project "$P" --observations "$B/ids.jsonl"`。旧清单只提供定位线索，provisional 不参加剪辑。首次[刷新](media-library.md#新建和续跑)时一并登记项目内所有历史排除，核实无法映射的决定。旧照片组只有展示名时，从原审片清单恢复有序的 `photo_paths`，逐一核对成员指纹。无法还原时保留待核，不得跳过排除文件。旧号只绑定匹配的原件修订。
- 已刷新时改用 `bind` 给当前原件补旧号。查询可用短号或完整相对路径。内嵌 Live 共用父号，取段时使用动态子项的路径、指纹和源秒。
- 只有 current 且在允许范围内的原件才进入下一步。stale 先查原件位置和修订，blocked 核实探测或决定冲突，excluded 跳过。核实前不把旧描述或旧号改绑给新内容。
