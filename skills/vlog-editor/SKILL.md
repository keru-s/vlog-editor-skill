---
name: vlog-editor
description: 旅行 Vlog 配乐混剪与日常记录，在 Editroom 试剪、从头重剪或局部修订。也用于新建项目、素材建库、按事件或原声找片、拆解参考片、制作实景 MG 动画、主题花字、实拍转场、明信片、旅行手账和 Live 拼图、诊断成片与核对导出。
license: MIT
metadata:
  version: "0.6.0"
---

# 旅行 Vlog

## 从哪里开始

读工作区约定和已有 PROJECT.md，确认目标、可读原片和可改版本。命令在剪辑工作区根运行。`VLOG_SKILL` 指向本文件所在目录，`vlog` 是[环境示例](references/setup.md)中的临时 shell 函数。

- **安装检查或新项目**按[首次使用](references/setup.md)检查环境或创建配置。到约定的步骤就停，不自动扫描。
- **只分析或提方案**时项目只读。[拆解参考片](references/reference-cut.md)、[诊断成片](references/diagnostics.md)或[构思剪法](references/editorial.md#整片试排)，给出建议和证据缺口即止。
- **建库或找片**查[素材库](references/media-library.md)。找一句话时返回相对路径、源秒和听到的内容，区分原声、转写和推测。
- **新片或整片重剪**先做[整片试排](references/editorial.md#整片试排)，用 [Editroom](references/editroom.md) 交完整有声 Demo 和可编辑的 `.room`，整版确认后[精剪](references/finishing.md)。
- **沿用原版修订**先查[改动范围与关联层](references/editroom.md#修订前核对关联层)，只改获准部分。
- **单做转场、花字或拼图**按[实拍选设计](references/creative.md)。水面倒影、票根翻面或实物显字查[实景 MG 动画](references/compositing.md#用实拍做动效)。
- **交付**查[实际输出](references/delivery.md)。恢复工程查[保存与恢复](references/editroom.md#保存与恢复)，复用或清理查[资产](references/shared-assets.md)。

## 素材与创作

原片只读。每趟旅行只写自己的项目。检索或复用前核对[历次反馈与排除](references/media-library.md#反馈与取用)，覆盖画面、原声、Live、预览上下文、转场余量和派生层。评级不等于授权。外传须另获许可，无法取得的画面或原声保留缺口。不要用桌面、网页或播放器自动化循环审片。

用 Agent 实际取得的照片、视频和声音判断事件、剪点与节奏。音画换接保留人物和事件的真实关系。音乐只用获准素材或原创生成，记录来源。保留可编辑源和重做方法。

主剪是唯一工程写入者。完整确认版和原始素材始终保留。复杂剪辑、大范围或高风险时间线修改及杜比视界处理，执行前由独立审查者核对影响与恢复办法。无法复核时暂停相关写入。
