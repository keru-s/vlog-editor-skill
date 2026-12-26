# 项目共享资产

这里管理跨版本复用的生成物。原件和项目自有文件按[剪辑计划](edit-handoff.md#最小可核对信息)直接引用。先按[镜头需要](editroom.md#媒体来源与例外)判断是否生成，再查本项目已有资产。生成物用资产 ID 和项目相对路径引用，路径独立于剪辑版本。

## 一种素材一个文件夹

按 `assets/<类别>/<素材名>/<素材名>-<可见差异>.<扩展名>` 保存。

```text
assets/composites/小船邮票/
  小船邮票-窗光纸纹.mov
  小船邮票-实景落床.mov
assets/graphics/海岛片名/
  海岛片名-手写透明.png
```

类别用 `footage`（处理后的镜头）、`composites`、`transitions`、`graphics`、`audio`、`fonts` 或 `maps`。差异写实际变化，如“暖光横版”“冷光竖版”。用文件属性排序，首次登记时间和校验指纹留在库里。改剪点或换片中顺序时，引用原文件。改变内容时另取差异名，保留旧文件。

- NAS 原片只读。试渲染和可丢弃的预览放本项目的缓存目录。已有项目原地沿用仍在用的旧文件。另行迁移时先列出全部引用，回连全部保留的 `.room`、合成、旧版引用和恢复清单，重开验证后再处理旧副本。
- [Live 原动态](live-photo.md#将-live-动态交给-editroom)由 prepare_live.py 登记。保留 `assets/footage/素材名/素材名-原动态.mp4` 这一命名给完整内嵌视频。它是长期工程依赖，清理前检查全部仍用它的工程和恢复点。
- [Sound 原始素材包](sound-design.md#登记与复用)保留专用目录及校验记录。加工出的混音按音频资产登记。生图原稿、独家录音、字体等无法精确重建的输入设 `rebuildable=false`。授权、原始工程和私有回执分别保护。
- [可编辑动画](hyperframes.md#试排与复用)用 `--asset` 生成计划。保留 MOV 旁的 `.mov.source/`，登记、复用和按 ID 检查时会按 `recipe.bundle_sha256` 核对设计、HTML、字体与许可。清理计划只列出影片和渲染回执，源包仍需保留。

## 生成和复用

使用[现有素材库](media-library.md)的 `analysis/library/catalog.sqlite3`。首次登记增加 `generated_assets` 表。原片编号、事件和人工决定保持独立。准备和复用只查本次依赖。由剪辑会话在项目内复用一份请求文件和一份执行计划。

以下是纯程序图形的请求示例。将实际配置写入 `$P/edit/current/asset.json`。

```json
{
  "type": "graphics", "name": "海面日光", "variant": "金色细线",
  "ext": "mov", "rebuildable": true,
  "recipe": {"tool": "sun-rays", "version": "2", "params": {
    "width": 3840, "height": 2160, "fps": 30, "frames": 18,
    "color": "#FFBA36", "stroke": 3, "alpha": true
  }},
  "sources": [], "dependencies": []
}
```

1. `recipe` 记录可重建的完整参数、代码或工具版本。包括影响输出的画幅、帧率、色彩、种子及外部输入内容摘要。不同生成结果要有独立的输入身份。省略绝对路径和私有凭证。
2. `sources` 列出直接使用的[原件与源区间](edit-library.md#检查正在剪的内容)，每项沿用原件检查的 JSONL 行格式。图像、原声、遮罩、Live 动态和把手都要覆盖。`dependencies` 按实际输入顺序列出已登记的上游资产 ID。复合镜头逐层登记，检查时递归核实上游字节、回执、原片身份及人工排除。
3. 在工作区根运行。P 为项目目录，D 为项目内已有的当前清单目录。按返回的 `path` 与项目根拼出输出路径。

```sh
A="$VLOG_SKILL"/scripts/shared_assets.py
D="$P/edit/current"
uv run --project "$VLOG_SKILL" --frozen python -B "$A" list --project "$P" --query 海面日光
uv run --project "$VLOG_SKILL" --frozen python -B "$A" prepare --project "$P" --input "$D/asset.json" > "$D/target.json"
```

4. `reused=true` 时直接引用返回的已验证文件。首次输出时 `prepare` 只建目标目录，按返回路径独占写入。支持 `--reuse` 的工具仍须带该参数并保留配套回执。核对画面、声音与技术规格，再用原计划登记。配方变化但差异名冲突时改用更具体的名字。遇到已有未登记文件、原件过期或校验冲突，先核查来源。
5. 将返回的 `asset_id` 和 `path` 写入已有剪辑清单。重新上轨或交付前按 ID 核实。检索结果仅供定位。脚本只能检查声明的输入，仍要按实际时间线核实完整的[剪辑交接](edit-handoff.md)。

```sh
uv run --project "$VLOG_SKILL" --frozen python -B "$A" register --project "$P" --input "$D/target.json"
uv run --project "$VLOG_SKILL" --frozen python -B "$A" check --project "$P" --asset "$ASSET_ID"
```

## 清理前核对

按[留档依赖](delivery.md#留档依赖)从实有工程、全部保留时间线、隐藏图层、粗剪、恢复点和仍在进行的任务重建引用。给每个范围一个键，列出引用的共享资产 ID 或准确的项目相对路径。确认没有遗漏后才写 `complete=true`。候选只填已被取代的资产 ID。下例的 ID 用实际查询结果替换。

```json
{"complete":true,"references":{"主时间线":["gen_主片头"],"对比版":["gen_旧片头"],"合成与恢复点":["gen_遮罩"],"活动任务":[]},"candidates":["gen_弃用试验"]}
```

```sh
uv run --project "$VLOG_SKILL" --frozen python -B "$A" cleanup-plan --project "$P" --input "$D/asset-cleanup.json"
```

脚本保护所有未列入候选的在库文件、不可重建资产及其上游依赖。缺失、篡改、未知引用或仍被使用时停止。通过时只返回逐文件计划、配套渲染回执、指纹和逻辑字节数。按[执行与验收](delivery.md#执行与验收)复核后处理。清完的条目保留登记信息，`list` 显示 `present=false`。需要重建时按原配方和校验值验证。
