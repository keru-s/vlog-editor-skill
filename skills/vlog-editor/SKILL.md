---
name: vlog-editor
description: 旅行 Vlog 配乐混剪与日常记录，用 Editroom 或达芬奇（DaVinci Resolve MCP） 试剪、精剪、从头重剪或局部修订。也用于看听旅行原片、选剪点、新建项目、素材建库、按事件或原声找片、拆解参考片、制作实景 MG 动画、主题花字、实拍转场、明信片、旅行手账和 Live 拼图、诊断成片与核对导出。
license: MIT
metadata:
  version: "0.8.0"
---

# 旅行 Vlog

## 从哪里开始

读工作区约定和已有 PROJECT.md，确认目标、可读原片和可改版本。命令在剪辑工作区根运行。`VLOG_SKILL` 指向本文件所在目录，`vlog` 是[环境示例](references/setup.md)中的临时 shell 函数。

- **安装检查或新项目**按[首次使用](references/setup.md)检查环境或创建配置。到约定的步骤就停，不自动扫描。
- **只分析或提方案**时项目只读。[拆解参考片](references/reference-cut.md)、[诊断成片](references/diagnostics.md)或[构思剪法](references/editorial.md#整片试排)，给出建议和证据缺口即止。
- **建库或找片**用[素材库](references/media-library.md)按事件记录或查找素材。找一句话时返回相对路径、源秒和听到的内容，区分原声、转写和推测。
- **新片或整片重剪**先做[整片试排](references/editorial.md#整片试排)，从原片选出值得期待的画面和声音。按[编辑器选择](references/edit-handoff.md#选择编辑器)交完整有声 Demo 和可编辑工程。
- **确认整版后精剪**先按[编辑器选择](references/edit-handoff.md#选择编辑器)核对指定工具与工程。默认[检测达芬奇 MCP](references/resolve.md#检测连接)，可用就用 Resolve，未接通则沿用 [Editroom](references/editroom.md)。保护确认版后[精剪](references/finishing.md)。
- **原工程修订**先查[改动范围与关联层](references/edit-handoff.md#修订前核对关联层)。用 [Resolve](references/resolve.md#认准工程) 核对时间线，或用 [Editroom 原生批量操作](references/editroom.md#按目的选命令)整段收口、让位。
- **单做转场、花字或拼图**按[实拍选设计](references/creative.md)。水面倒影、票根翻面或实物显字查[实景 MG 动画](references/compositing.md#用实拍做动效)。
- **交付**查[实际输出](references/delivery.md)。恢复工程按[当前编辑器](references/edit-handoff.md#选择编辑器)，复用或清理查[资产](references/shared-assets.md)。

## 素材与创作

原片只读。每趟旅行只写自己的项目。检索或复用前核对[历次反馈与排除](references/media-library.md#反馈与取用)，覆盖画面、原声、Live、预览上下文、转场余量和派生层。评级不等于授权。外传须另获许可，无法取得的画面或原声保留缺口。不要用桌面、网页或播放器自动化循环审片。

**理解视频、选剪点或审片**优先用[原生视频理解](references/media-library.md#原生视频理解)。直接看获准的原片，带同期声看完整事件，按动作和回应决定回看范围。单独提供的视频无需先建库。音画换接保留人物和事件的真实关系。音乐只用获准素材或原创生成，记录来源。保留可编辑源和重做方法。

**初剪关键段落，或反馈选片普通、节奏平、包装散**，在可改范围内[换视角试剪](references/shot-sequences.md#换视角试剪)，对照[整片风格](references/creative.md#让包装属于同一条片)和[实际观感](references/editorial.md#粗剪复查)。只提方案时给可定位的剪法，不写工程。

主剪是唯一工程写入者。完整确认版和原始素材始终保留。复杂剪辑、大范围或高风险时间线修改及杜比视界处理，执行前由独立审查者核对影响与恢复办法。无法复核时暂停相关写入。
