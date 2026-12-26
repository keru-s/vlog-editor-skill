# 本地内容索引（文本优先）

选片时可按需补充本地内容描述。使用本地生成式多图视觉语言模型描述带时间戳的静帧；没有向量数据库，也不以 embedding 输出冒充场景描述。评分和最终取段由主会话完成，用户明确表达的决定单独保存。

## 先复用再处理

- 技术层仍使用 inventory/prescreen/visual_inputs 的缓存，局部内容索引不重跑全库抽帧。
- 原模型 JSONL、候选清单、人工决定保持各自身份。已有正确分析优先作上下文，不无条件覆盖；尤其不能把从候选反向生成的弱标签当成完整视觉描述。
- `local-content-index.jsonl` 保存独立的窗口状态：`running / complete / failed`，并记录尝试次数、错误和原始输出。`complete` 仅表示该窗口的结构化描述及绑定验证成功，不证明整条视频已覆盖或描述准确。
- 每个完成项绑定相对源路径、size/mtime 指纹、证据图片 SHA-256＋时间、模型配置/处理器/分词器摘要和权重指纹、推理配置、运行库、提示词/输出约束/脚本版本。
- 二次运行匹配全部绑定才跳过，跳过时不加载模型；源、图片、模型、配置或实现改变会失效。相同配置的失败不会误算完成，显式 `--retry-failed` 才重试；中断的 running 在下次有界运行中重新尝试。改变配置视作新分析，不受旧失败阻挡。

## 可选环境

历史小样在 Apple Silicon 上使用 MLX 0.32.3、MLX-VLM 0.7.6、Transformers 5.19.0、llguidance 1.9.1。按需用 uv 在当前项目的 `cache/local-vlm/runtime/` 建隔离环境。常规建库无需模型下载。显存预算为 MLX 8 GiB、缓存 256 MiB。

仅在允许下载时用 `download_local_vlm.py` 从魔搭取官方数据文件，校验 SHA-256 并保留来源。多图试验可选 Qwen/Qwen3.5-2B 或 Qwen/Qwen3-VL-2B-Instruct，4B 对照见[视频小样](local-video-comparison.md)。仅使用已核验的后端，本地转换和推理保持离线、`trust_remote_code=False`。下载或 GPU 不可用时报告限制，不改代理、安全设置或权重来源。

## 执行接口

从工作区根运行；项目缓存中的 Python 是隔离推理环境。以下参数中的 PROJECT 与 MODEL 替换为当前项目路径，不照搬其他旅行的身份。

```text
uv run --project "$VLOG_SKILL" --frozen python -B "$VLOG_SKILL"/scripts/download_local_vlm.py --project PROJECT --repo Qwen/Qwen3.5-2B --output PROJECT/cache/local-vlm/qwen3.5-2b-official
PROJECT/cache/local-vlm/runtime/bin/python "$VLOG_SKILL"/scripts/convert_local_vlm.py --project PROJECT --input PROJECT/cache/local-vlm/qwen3.5-2b-official --output PROJECT/cache/local-vlm/qwen3.5-2b-mlx4
PROJECT/cache/local-vlm/runtime/bin/python "$VLOG_SKILL"/scripts/local_content_index.py --project PROJECT --evidence PROJECT/analysis/local-content/pilot-evidence.jsonl --model PROJECT/cache/local-vlm/qwen3.5-2b-mlx4 --max-tokens 700
uv run --project "$VLOG_SKILL" --frozen python -B "$VLOG_SKILL"/scripts/query_local_content.py --project PROJECT --query 猴子,森林
```

证据 JSONL 复用相对路径、源指纹、源 fps 与 frames 表达；每个窗口包含 `relative_path/source_fingerprint/source_start/source_end/source_duration/source_fps/frames`。每帧有项目内图片 `path` 和真实源秒 `timestamp`。显式指定最多50个短名单窗口，每窗2–6帧；先选需要的窗口及密度，不把稀疏帧宣称为逐段全片覆盖。图片、声音证据和运动不确定点仍按现有 evidence-request 流程补齐。

模型提出的区间只能锚定到已给的帧编号，转换为实际源秒；越界、空区间、截断JSON均失败。候选输出 `.candidates.json` 使用既有 proposal 的源区间/用途字段，额外标 `description_only`、待模型补查运动证据；没有评级、keep/drop，不自动生成新的正式审片批次。人工排除在模型前和候选输出后都检查。

默认加载项目 `analysis/decisions/` 下所有 JSON 和 JSONL 决定文件；旧项目还有其他导入文件时必须把全部文件通过 `--decisions` 指定，不能仅凭这个目录自动涵盖所有历史格式。工具不撤销 drop、不改最终批准范围。

## 与既有流程衔接

`model_manifest.py` 自动读取本地索引：有效窗口进入 `local_content_windows`，并标 `partial_windows_complete`；不自动载入未绑定来源的旧描述。局部描述不替代整体视觉质量判断，也不跳过高风险运动/裁切核验。

可用 `--visual-manifest` 和 `--output-directory` 制作有界输入包，保留原包。旧调用参数与模型输出 schema 不变；索引元数据放在独立记录中，不强塞到严格旧输出 schema。`query_local_content.py` 是字面关键词检索，重新核对绑定与全部排除，仅输出描述窗口，不将匹配数量变成审美评分。

## 使用边界

只在有界小样上比较同一窗口的描述与实际证据。历史测试中模型曾虚构装备和动作，密集抽帧仍会猜测。禁止扩展为全库自动审片。保留原始回答和失败记录。`confidence=low` 和 `semantic_verification=unverified` 表示未经复核，`time_of_day=unknown` 表示停用时段推断。用[实际音画](video-review.md)复查动作、身份、装备、时间和切点，另核声音。记录性能时分开下载、转换、抽帧、加载、推理和复用，仅比较同口径数据。
