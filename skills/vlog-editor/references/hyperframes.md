# 可编辑的旅行动画

用在需要观众跟住一段路、认出一件东西或读到一句话的时候。先看人物、环境和声音能交代多少。试着把票根的撕口接到检票声上，或让指引线顺着人物抬头的方向出现。若抢走表情或提前揭晓目的地，推迟出现或拿掉。普通地名沿用[首次地点说明](finishing.md#首次地点说明)。

按修改范围拆层。比如只改日期时，应能保留航线、地名、底图和声音。每个设计文件只描述一层。下例使用虚构地点和日期，实际文案和时间要有现场依据。按[本次旅行的光色](graphics.md#做出这一趟的样子)选字形和颜色。图层无声，按[事件落点](edit-handoff.md#从源事件定位图层)对齐原声或另轨音效。

## 路线

先核实[底图与轨迹](compositing.md#以动作定时)。底图、实拍、画面遮罩分别放在独立轨道，沿用原件检查和来源记录。坐标按最终画幅归一化，左上为 `[0,0]`，右下为 `[1,1]`。变更裁切或改竖版后重新定位。工具不读取 GPS、不联网取图。

```json
{
  "kind":"route", "from":"南湾港", "to":"灯塔岛", "marker":"boat",
  "shape":"schematic", "points":[[0.22,0.62],[0.40,0.22],[0.54,0.77],[0.72,0.41]],
  "labels":[[0.19,0.50],[0.63,0.33]], "travel":[0.15,0.76],
  "line":"#FFD659", "accent":"#FF6842"
}
```

- **有轨迹**时先投影到同一底图，将坐标依次写入 `points`。默认 `polyline` 按折点连线。标记沿路径长度推进，速度经过设计，不代表实测速度。
- **仅知起终点**时，明确是示意。可给两点直连，也可用 `schematic`，起点后每组三点依次为两个控制点和终点。按现场选 `boat`、`plane` 或中性的 `dot`。`travel` 控制出发和抵达时刻。
- 两个地名默认尝试避开路线和彼此。`labels` 可指定起终点文字的中心。长地名可用 `\n` 在语义边界换行。核对地图缩放、海岸线、引线、车辆和字之间的位置。

## 片名、票根和随动标注

下面每行是独立文件的内容。`title` 用于片名或章节，`ticket` 适合地点和时间同时变化的段落，两者的 `detail` 均可省略。`callout` 将文字留在干净的区域，指引线跟随目标。

```jsonl
{"kind":"title","text":"去看灯塔","center":[0.23,0.21],"font":"brush"}
{"kind":"ticket","text":"南湾港 － 灯塔岛","detail":"10 / 18     07:40","center":[0.62,0.71]}
{"kind":"callout","text":"出发啦！","center":[0.38,0.75],"target":[[0,0.22,0.66],[0.55,0.32,0.57],[1,0.48,0.56]]}
```

`center` 为文字或票根中心。`target` 每项是 `[局部时间,x,y]`，按实拍测量，点间线性插值，两端保持。只给一个点就固定。转弯时补点，机位切换或目标被挡时拆层或加[前景遮罩](compositing.md)。图层不做自动跟踪。

通用的 `hold` 和路线的 `travel` 都用图层首帧 0、末帧 1 的时间比例。例如 `"hold":[0.12,0.84]` 表示入场结束和退场开始。首尾全透明。`scale` 调图形大小，`font` 可选 `brush`、`round`，`ink`、`paper`、`accent`、`line` 按需改深色、浅色、强调色和线色，均用 `#RRGGBB`。

## 试排与复用

脚本只用随仓库提供的模板与字体，在独立离线环境中逐帧绘制。先探测 Playwright 的 Chromium，再尝试本机 Chrome。缺浏览器时仍能用 `--plan`，普通文字可直接在时间线制作。

从工作区根运行。P 为当前旅行目录，设计文件和输出都相对 P，父目录须已存在。先将本次设计写到项目内，例如 `edit/current/route.json`。用当前时间线帧率和实际帧数替换示例。横版试样为 1080p30，正式默认 4K60。竖版加 `--vertical`，其他帧率用 `--fps` 明确指定。

```sh
S="$VLOG_SKILL"/scripts
uv run --project "$VLOG_SKILL" --frozen python -B "$S/motion_overlay.py" --project "$P" edit/current/route.json \
  --preview --frames 150 --plan
(set -C; uv run --project "$VLOG_SKILL" --frozen python -B "$S/motion_overlay.py" --project "$P" edit/current/route.json \
  --preview --frames 150 --output cache/route.mov --reuse > "$P/edit/current/route-preview.json")
```

`--plan` 只估排版。看 `layout_size`、文字或卡片静止时的 `bounds` 与 `warnings`，检查缩字、越界、路线穿字和标注遮住目标。工具看不到底片和其他层。

从[实际合成文件](delivery.md#包装与切点复查)复查。整层同帧率原速放置时，`--layer` 用本次渲染报告和成片入点换算关键帧。假设 150 帧的航线从成片第 90 帧开始，含两端的 `[88,242)` 窗口已获准，可这样核对进入和消失。

```sh
uv run --project "$VLOG_SKILL" --frozen python -B "$S/review_motion.py" --project "$P" edit/current/demo.mp4 \
  --start 88 --end 242 --layer edit/current/route-preview.json 90 --cut 90 240 --out edit/current/route-check
```

核对字形、手机宽度、动作最远处、出入场和声音。截短、变速、混合帧率或关键时刻太多时按[实际取帧](edit-handoff.md#从源事件定位图层)分窗指定 `--key`。原速同帧率下，成片帧等于图层入片帧加局部帧再减源入点。只检查本版取用的帧。

保留版先查[共享资产](shared-assets.md)。已有项目素材库时，`--asset` 合并准备、复用与渲染，回传登记计划。下例在正式制作阶段按相同五秒生成横版。选新计划文件名，保留旧版引用。只做独立动画且项目没有素材库时，用 `--output` 加 `--reuse` 指定新路径，无需为此扫描原片。

```sh
(set -C; uv run --project "$VLOG_SKILL" --frozen python -B "$S/motion_overlay.py" --project "$P" edit/current/route.json \
  --frames 300 --asset 离岸航线 小船横版 > "$P/edit/current/route-plan.json")
```

`reused=true` 直接引用已验证的 `asset_id` 和 `path`。新生成时先按[实片校验](delivery.md#实片校验)核对透明层和使用效果，再执行登记。

```sh
uv run --project "$VLOG_SKILL" --frozen python -B "$S/shared_assets.py" register --project "$P" \
  --input "$P/edit/current/route-plan.json"
```

## 交接与改版

保留 `.mov`、`.mov.render.json` 和相邻的 `.mov.source/`。源包包含 `design.json`、本地 HTML、字体与许可。改字、改色或改时长时，从源包复制设计到当前工作目录，改好后用新的差异名只做这一层。设计、脚本、字体、工具版本和输出一致才复用。渲染中断后，若只留下完整未改的源包，可沿用原参数重试。有成品缺回执或校验冲突时先核查，保留原文件。

把透明 MOV 当作无声素材放在独立画面轨，记录实际源入点、帧数、轨道和片段 ID。回读工程再查实际输出的透明边、遮挡和落点。旧版有可复用的渲染和原设计时先查资产记录。换渲染器、字体或规格后需要重做时另起文件名。

自定义图形可参考[模板](../templates/motion.html)按帧求状态。根画布等于输出尺寸，等字体与资源就绪再取帧。按[可重复输出](compositing.md#验证可重复的输出)抽查乱序取帧。HDR 工程另核图形亮度、色彩与透明边缘。
