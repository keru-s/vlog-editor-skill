# vlog-editor 0.5.0

从 0.2 系列升级时，日常使用有两处变化。已有素材库先检索，需要时再增量刷新。剪片时让 Agent 直接看画面、听原声，按场景选择现成的花字、转场和相册设计。

## 保留与恢复

- [素材库](../skills/vlog-editor/references/media-library.md)继续用 SQLite 保存素材身份、观察和时间区间。沿用人工排除，保留照片、Live、普通视频、竖拍和原声的处理能力。
- [Editroom](../skills/vlog-editor/references/editroom.md)负责可编辑工程，保留源时间映射、画面裁切、选音、工程差异和[导出核对](../skills/vlog-editor/references/delivery.md)。
- [创作工具](../skills/vlog-editor/references/creative.md)保留五种花字、透明转场、场景换景、Live 拼图、相纸套娃、镂空穿越、立体手账、唱片、路线、票根和地点标注。两款中文字体与许可随包提供。

## 移除与替代

- 移除本地视觉模型下载、转换、推理、模型结果合并和独立转写脚本。由具备相应能力的 Agent 直接理解获准素材，记录可复核的源区间。无法听取或查看的部分标为待补。
- 移除预筛、首轮选片、扩选、审片网页与结果导入。已有人工决定继续生效，新反馈按素材和区间登记。
- 停止维护并行的旧分析索引和双份清单写入。依赖旧 JSONL 自动更新的脚本需改用 `media_library` 的查询结果。既有工程和历史文件无需删除。
- 移除独立节拍分析、预烘焙音乐闪避和重复的工程检查入口。按实际原声调整音轨，通过工程回读和成片解码复核。

## 新增

- [旅行邮册与乐句换景](../skills/vlog-editor/references/postcards.md)收录 27 处逐镜设计、两处章节动作和八种乐句接法。每处邮册设计给出剪点前后帧数和可调整的 JSON。
- `scene_bridge` 新增跟光、杯口收景和窗框换景，扩展齿孔邮票、三联退场、前景枝叶、轮廓纸边和圆物开窗。按实拍重测位置与遮挡。
- `travel_templates album` 支持连续横移，经过中间照片时减速，首尾铺满接回实景。

## 安装与开发

Python 最低版本为 3.12。默认只装 PyYAML。按[环境说明](../skills/vlog-editor/references/setup.md)选择图形依赖 `graphics` 或浏览器依赖 `browser`。公共测试和[验证说明](validation.md)放在仓库根目录的 tests 和 docs 中，不随 Skill 安装。
