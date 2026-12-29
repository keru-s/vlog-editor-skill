# 复用与清理

普通镜头直接引用原件。需要跨版本复用 Live、合成、包装或音效时，在同一旅行项目内登记来源与生成参数。不要替换已用文件。依赖、历史决定和原稿与工程一起保留。

## 项目资产

`vlog shared_assets list --project "$P"` 列出已登记资产，复用前执行 `vlog shared_assets check --project "$P" --asset "$ID"` 核验文件、依赖和原件排除。prepare_live 已自动登记内嵌视频。

自制层可按下例写项目内 JSON。sources 逐行使用[原件检查](media-library.md#反馈与取用)的字段，dependencies 填其他已登记资产 ID。配方要足以区分不同产物。路径保持相对。独一份的素材设为不可重建。

```json
{"type":"graphics","name":"航线","variant":"夜间","ext":"mov","rebuildable":true,"recipe":{"tool":"route","version":"1","params":{"fps":60}},"sources":[],"dependencies":[]}
```

```sh
vlog shared_assets prepare --project "$P" --input "$P/recipe.json" > "$P/plan.json"
# reused=false 时在返回的新 path 创建并检查产物，保留可编辑源
vlog shared_assets register --project "$P" --input "$P/plan.json"
```

类型可用 footage、composites、transitions、graphics、audio、fonts、maps。冲突用新 variant 或修正参数。重复生成前确认旧资产仍有效，缺失或损坏先查备份。

## 原创声音

需要 Sound 时按当前插件能力生成。保留原始 WAV、生成说明和可用的续写文件。要跨版本核验时，在 `assets/audio/generated/<id>/` 保存 take.wav、可选 take.dat 和 brief.json，例如 `{"kind":"sfx","seconds":1.2,"description":"一声短促的汽笛"}`。id 用小写英文、数字、下划线或连字符。kind 可用 music、ambience、sfx、narration。

用 `vlog sound_asset register --project "$P" --asset "$ID"` 登记，复用时改用 check。丢失续写文件不代表音频无效。核实实际时长和听感，勿将合成声音当作原声证据。

## 清理前核对

确认全部保留版本、工程、原件、嵌套依赖、配方和可编辑源。跨编辑器时同时核对保留的 .room、Resolve 各时间线、媒体池和 Fusion 引用。只为已登记资产生成计划，用 `vlog shared_assets cleanup-plan --project "$P" --input "$P/cleanup.json"`。输入形如 `{"complete":true,"references":{"主工程":["保留的资产ID"]},"candidates":["拟清理的资产ID"]}`。逐个列出所有引用范围，未核全时不要声明 complete。命令不会删除文件。获准后仍须重新核对路径、指纹和恢复办法。无法确认的文件留在原处。
