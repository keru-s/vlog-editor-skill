# 用静帧初筛

先按[音画窗口](video-review.md)核对来源和人工排除。整条视频都允许查看时，用 select_batch.py 选小批，按需做 prescreen.py 技术检查、visual_inputs.py 取样和 model_manifest.py 汇总。授权限于片段、只听声音或已有局部排除时，改用 review_windows.py 核对允许区间，只取相关证据。

多批并行时，给 select_batch.py 的 `--output` 取不同批名。prescreen.py 和 visual_inputs.py 的 `--selection` 指向同一份批次清单。用 visual_inputs.py 回执中相对项目的 `visual_manifest`，把完整路径传给 model_manifest.py 的 `--visual-manifest`，用 `--output-directory` 分开保存各批结果。累计清单可能含其他批次。选批工具每批最多 40 条，整片取样和模型清单最多 50 条。

短片先从关键帧找场景变化，再在空隙补采样。长片可跳过场景扫描，按时长分布取样。静帧有助于判断构图和光色，容易漏掉短暂动作。visual-manifest.jsonl 的 timestamp 是请求取样的秒数，精确剪点要核对实际帧时间戳。

动作、变速、反应或声音拿不准时，缩小到相关事件，核对连续画面与原声。离线可用[本地视频](local-video-comparison.md)或带时间的密集帧序列，标明实际覆盖范围。由主剪补查，只有具体事实需要当事人辨认时才用[定点确认](clarification.md)。
