# 按时间窗看视频和听声音

用于源片选材、试配与粗剪复查。先检查授权和历史排除，再决定输入方式。所有时间窗用左闭右开秒数。

## 选择输入

- 已附视频用原始 sediment 文件指针直接调用 video_view。已获传输授权的本地文件用 get_metadata 一次，复用返回的 source_ref。不得猜测引用。get_metadata 可能传整份文件，缩短 video_view 时间窗不会限制上传范围。授权仅涵盖片段时，在项目内精确裁出允许范围并核对首尾和音轨，记录源时间映射。不要把临时引用作为永久素材 ID。
- NAS 可读不代表可上传。未获传输授权、要求离线或工具不可用时直接走本地路线。在可用且已授权的环境按 [本地视频](local-video-comparison.md) 检查有界窗口和实际张量，另查音频。也可复用 [已有描述](local-content.md)、转写和 [静帧](visual-strategy.md)，仅整条可看且无排除的视频可用 visual_inputs.py 生成全片接触表。缺少运动证据就补短时密集采样或换镜头。禁止 GUI 播放审片。
- 有历史 drop 的源只分析通过排除检查的窗口，包括概览、声音和剪点余量。跨窗拼接或变速代理必须能还原到原始时间。不要跨越排除段取上下文。

本地定位对白可用 `transcribe_audio.py --project "$P" --paths-file "$P/analysis/speech.tsv" --output "$P/analysis/speech.json"`。项目内 TSV 每行用制表符分隔相对路径、源起秒和止秒，每批 1–12 行，输出到新文件。用已缓存的 base 或 `--model` 指定含 tokenizer.json 的本地模型目录。只转写默认录音，无默认时取第一路。按输出的源秒和流索引复听，转写不计实听。

## 项目建库与复用

按[项目素材库](media-library.md)记录每一批实际看听的内容。新项目要覆盖全部获准窗口，下面的概览只用于安排工作。已有证据满足查找需求时直接引用。若只缺声音，在请求行写 `"audio_only":true`，在预检通过的范围内只取音频，独立补录听到的内容。

## 两遍判断

1. 概览用 video_view 的 start、end、fps 和 resolution 控制成本。短片覆盖起中末，长片先分布取约 8–12 个样本，超过五分钟首轮不高于 0.2 fps。结合已有场景变化、语音和事件线索补查短暂反应。稀疏画面不能证明中间没有事件。
2. 对入选事件缩到前后几秒，提高 fps，观察动作准备、变化、反应和结束。例，如果 18 秒有人跳进水里，复看 15–23 秒，比较起跳前吸气、水花声和同伴笑声，决定画面何时切走、原声是否延续。快速动作或精确帧界用本地时间戳核对，不能把最近采样点当成精确剪点。
3. 有听觉输入且声音有用时请求 modalities=["frames","audio"]。分页照抄 next_cursor 到 cursor，其余参数保持不变。声音缺页时继续翻页或单取 audio。区分无音轨、未收到声音、仅转写和实际听到。转写可定位台词，无法确认唱腔、混音或乐句。
4. 在项目已有运行记录关联相对路径、指纹、源窗口、代理偏移及速度、工具版本（未知标明）、采样参数、实际返回的时间与模态、遗漏和判断。工具返回的是采样画面和可选声音，不能据此声称逐帧看完或连续听完。失败时记明哪一步失败、替代依据及剩余影响。

## 源片窗口预检

对有项目索引的原片，用 [review_windows.py](../scripts/review_windows.py) 预检，脚本仅读取记录并核对文件属性，不解码或上传。附件直接按授权范围调用 video_view。试配和成片复查按当前输出版本与成片经过时间定位，先把所有轨道及转场余量映射回原片核对排除范围。输出也要有传输授权。

在项目本轮目录准备 JSONL，每行一个问题，时间为原片秒数。指纹从本轮 inventory 取。transfer 默认 local，仅根据已有明确授权选择 excerpt 或 file。填写文件不产生授权。

```json
{"relative_path":"camera/a.mp4","source_fingerprint":"100:200","start":15,"end":23,"question":"水花之后同伴的笑声何时结束？","transfer":"local","listen":true,"fps":4}
```

```sh
C="$VLOG_SKILL"/scripts
# P 为旅行项目目录，R 为本轮请求 JSONL。只有确认从无人审决定才用 --first-round。
uv run --project "$VLOG_SKILL" --frozen python -B "$C/review_windows.py" --project "$P" --requests "$R" --first-round
# 复选时替换成全部已导入的决定路径，含保存在其他项目内子目录的导入结果。
uv run --project "$VLOG_SKILL" --frozen python -B "$C/review_windows.py" --project "$P" --requests "$R" --decisions "$D1" "$D2"
```

新导入的决定统一放在 analysis/decisions/，此目录只放完整的决定文件。脚本检查这个目录是否漏传。其他位置的决定须根据项目清单显式补齐。默认清单是 analysis/inventory.jsonl，可用 --inventory 指定同项目另一份完整清单。预检会拒绝指纹变化、越界、与排除段有交集的窗口，先拆分或重新核实身份。

- local 在本地准备证据，禁止调用 get_metadata 传输本地文件。
- prepare_excerpt 在本地按许可裁出独立 MP4/WebM，只包含允许的模态。按实际帧时间、音轨和起止复核，不能靠转封装把前一个关键帧或多余音频带出去。原片时间减去片段起点才是原速片段的工具时间。
- authorized_file 仅在整份文件确有授权时使用。通过预检后核对实际工具是否可用，调用时只传工具声明的参数，source_ref 不写入长期记录。

## 动态照片取段

内嵌 MP4 用照片清单 motion.relative_path 和 motion.fingerprint 预检。用预检结果的 motion，在本地按字节范围临时还原，离开上下文后临时文件清除。下例在脚本目录可导入时使用，project 和 media_root 来自 read_project，window 是本次已通过预检的窗口。

```python
from motion_photo import materialize_motion

with materialize_motion(project, media_root, window["motion"]) as clip:
    # 仅在此处读取已核准的窗口和模态，保留原始时间映射。
    prepare_local_evidence(clip, window["start"], window["end"], window["modalities"])
```

prepare_local_evidence 代表本次的本地取证步骤。不能将父 JPG 或完整临时 MP4 当作已授权片段上传。确有传输授权时只传经核对的独立片段。入选后按[Live 动态入轨](live-photo.md#将-live-动态交给-editroom)准备稳定视频，不能引用临时路径。

## 复核结果

实际取得工具响应后，将每页返回的时间换回源秒，合并到请求行的 received 对象，保留原始证据，重跑同一命令。例如下列记录在 18–19 秒缺音频。

```json
{"frame_times":[15,17,20,22],"audio_ranges":[[15,18],[19,23]],"more_pages":false}
```

没有时间戳的内容不要编造时刻。检查 coverage.needs、音频缺段、抽样位置和分页，缺项时补查或具体报告限制。空 needs 只代表所填回执未发现这些缺项。另记工具版本、分辨率、判断及未覆盖范围。听到和转写分开记录；涉及笑声、拍点或突响的次数和精确时刻时，用波形、时间戳和局部复听交叉核对。出现分歧先定位短窗，不能只靠波形判断声音含义。

成片审查先按章节抽看推进与收束，再按剪点前后查动作是否完整、转场是否露边、字幕是否挡人、音乐是否压住对白。对同一片段修改后重查相邻镜头和声音，保留版本与实际检查范围。需要独立意见时把这些证据给只读复审助手。代理、字幕稿或无声采样不能证明最终混音合格。

## 委派审片

- 只交给助手完成判断所需的短上下文、当前问题、全部有效排除、证据路径或已授权引用、窗口及模态。提供输入、只读边界和验收条件。助手收不到原生音画时，由主会话核实。独立复审给目标、范围与锁定项，保留审查者独立结论。
- 本地视频模型另列具体来源、帧数、分辨率、token 与内存上限、采样/预处理、时间映射、模型配置和允许产物。核实实际张量和时序。视频候选段缺运动证据时填 `"needs_motion_evidence": true`。具体来源、区间、问题和所需模态另按窗口请求交接，由主剪补查或换用可靠备选。
- 委派前记录只读审片任务对应的会话与角色名，完成后用 [audit_reviewer_sessions.py](../scripts/audit_reviewer_sessions.py) 的 `--reviewer-role` 指定该名称，核查对应会话的实际日志。省略参数仅用于旧日志。无法核实身份、缺少日志、调用 Computer Use 或尝试 GUI 播放时，弃用该次判断，改用合规证据重做。文件名出现在有界本地处理命令中本身不违规。
