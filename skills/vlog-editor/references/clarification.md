# 只确认一个具体问题

选片、决定剪点、选歌和复查均由主会话完成。普通剪辑不运行页面生成器。只有用户明确想看某个细节，或确需当事人辨认且答案会影响片子时，才把相关片段放在同一页。先尝试根据已有信息查清，非必要信息可直接省略。无需画面就能问清的事直接在对话里确认。

使用 [review_windows.py 的输入格式](video-review.md)，单独创建本次问题的 JSONL。每行只含这个问题必需的区间，`question` 填同一个具体问题，默认本地生成。禁止直接使用整批试跑窗口、选片清单或审片包。

- 只辨认画面时写 `"listen": false`，生成无声 MP4。只辨认声音时写 `"audio_only": true`，须已确认有录音并允许听取，生成只有声音的 WAV。需要画面和声音时沿用默认 MP4。
- 有多路录音时只取标记为默认的第一条音轨。没有默认标记时取第一条音轨。`windows.json` 的 `source_audio_stream_index` 记录文件内的流索引。先核实问题对应的声音在该轨上。
- [内嵌动态照片](video-review.md#动态照片取段)填动态子项的相对路径和指纹，按动态视频的源秒取段。脚本在项目内临时还原视频，完成当前窗口后清除临时副本。

```sh
uv run --project "$VLOG_SKILL" --frozen python -B "$VLOG_SKILL"/scripts/clarify.py \
  --project "$P" --requests "$P/analysis/place-question.jsonl" \
  --output "$P/clarifications/place-01" --decisions "$D1" "$D2"
```

补齐全部已导入决定，确无任何历史决定时将 --decisions 及其参数换成 --first-round。用新目录，核对生成的 index.html、片段时间及音轨。只提供该页链接和问题，用户在对话里答复即可。事实回答仅更新本片相关信息，不能自动记为取舍或永久排除。原有选择模板保留为独立资源，不参与常规剪辑流程。
