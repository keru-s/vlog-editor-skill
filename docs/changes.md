# vlog-editor 0.8.0

- [整段修订](../skills/vlog-editor/references/editroom.md#整段收口)可以用 `remove_range` 一次剪去一段并收口，用 `insert_gap` 给新镜头让位。默认影响所有未锁轨。保留连续配乐时请明确选轨，剪后单独核对章节标记和入出点。
- `room status --summary` 查看工程概况，`--span` 只看剪点附近。保存后用 `room_diff` 按区间汇总完整平移和删除的片段，单独检查跨界裁切和其他变化。
- [批量操作](../skills/vlog-editor/references/editroom.md#按目的选命令)优先用 Editroom 原生列表。不同参数可用对象数组连续铺镜头、调音或设置样式。中途失败会停在当前项，复核后从未完成处继续。
- 支持工程内搜索、转录、取帧、定格、倒放和撤销重做。修复 Editroom 1.6 添加视频后因回执缺少片段类型而误报失败的问题。

# vlog-editor 0.7.0

- [原生视频理解](../skills/vlog-editor/references/media-library.md#原生视频理解)按完整事件看听。建库取消固定切段和采样间隔，画面与原声可以分别记录实际范围。工具无法提供帧时间或版本号时可以省略。
- 已有库无需重建。`media_library status --review-samples` 可找出只有采样依据的画面，继续保留实听记录。联合搜索按已看区间或实际采样点匹配声音。新写入 `visual_ranges` 后，请用支持该字段的版本查询，旧版会把整条记录都计为已看。
- 素材库查询可以自行指定每页条数。用 `frame_strip` 核对剪点时，选取的帧较多会自动换行。

# vlog-editor 0.6.0

这一版让两段实拍按运镜方向接在一起，让短 Live 在合适的时刻入画，也能用旅行照片做一张片尾明信片。先按[镜头和声音选做法](../skills/vlog-editor/references/creative.md)。[参考项目与取舍](creative-sources.md)留在源码仓库。

- `scene_bridge` 增加同向甩镜、纸边撕开和双面翻卡。`travel_templates postcard` 可直接用两张照片、标题和可选日期排版。原有邮册设计、花字与乐句换景继续可用。
- `live_collage` 的每格可独立定起止帧。给一格加灰度遮罩，可让局部保持运动，其他区域保留首帧。工具继续拒绝用尾帧补时长。
- `motion_overlay` 增加手绘圈、弯箭头、描线和按原声定时的短句强调。源包可交给已使用 HyperFrames 的协作者。日常渲染仍在本机进行。
- `frame_strip` 按实际帧号查看短片和透明层，单独用只增装 Pillow。`check_export --audible` 能指出所选音轨在指定时段缺帧或全静音。实际内容仍须回听。
- 更新前保留已经确认的成片、源包和回执。新生成的 SDR 图层、插入段会标明方形像素和完整 Rec.709 参数。旧文件缺这些标签时先核实来源和色彩，重做用新文件名。模板与转场使用项目内独立素材，拒绝借链接直接取用原片。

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
