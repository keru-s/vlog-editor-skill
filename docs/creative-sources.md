# 从两个开源项目借来的剪辑思路

开发时优先找旅行实拍里能用的动作、声音和构图关系。下次比对上游时，先从这些固定版本的具体文件看起。使用入口在[创作指南](../skills/vlog-editor/references/creative.md)。

## OpenMontage

参考 [OpenMontage cdf36a0](https://github.com/OpenMontageInc/OpenMontage/tree/cdf36a075870201b164c1d865c00dbf7243c9ac0)。按目录梳理创作流程、分析工具、渲染组件、测试与重复的 Agent 指引，重点阅读与本地剪辑有关的源码和实例。

| 参考 | 在 vlog-editor 里的用法 | 要验证的事 |
| --- | --- | --- |
| [补充镜头规划][broll]、[参考片拆解][reference] | [按事件分组查动作、景物和声音](../skills/vlog-editor/references/media-library.md#检索与修订)，用现场接触声校准两个机位 | 区分发生在同一事件、同时发生和因果关系。提前换机位时原声不跟着错位 |
| [错时拼贴][burst] | [Live 窗口](../skills/vlog-editor/references/live-photo.md#试排和定制)按自己的 span 取帧 | 迟入的一格从原片段第一帧开始。消失后不留纸边，不用尾帧填空 |
| [画面定位][ground]、[手绘运动][ink] | 从实拍量坐标，按已走过的长度画线，以关键帧平移整笔 | 回到同一帧，笔锋和落点应相同。竖版要重测 |
| [成片检查][qa]、[字幕时间][subs] | [指定区间验声](../skills/vlog-editor/references/delivery.md#核对不能丢的原声)与[独立字幕](../skills/vlog-editor/references/finishing.md#对白和独立字幕) | 声轨起点可能偏移。非零电平不能证明说出了指定的话 |

## HyperFrames

以 [HyperFrames e632441 的注册表][registry] 为范围，核对 213 个场景块、239 个组件和 9 个示例。相近方案按作用合并。另看镜头指导、时间线注册和 CLI 检查逻辑。登记项的静态核对不代表每个上游模板都实际渲染过。

| 参考 | 在 vlog-editor 里的用法 | 取舍 |
| --- | --- | --- |
| [甩镜][whip]、[撕纸][tear] | [同向换景](../skills/vlog-editor/references/scene-bridges.md#顺着运动或纸边换景) | 用两幅原画沿单轴取样。撕口按同一个种子生成，纤维随纸边走 |
| [翻卡][turn] | [双面明信片](../skills/vlog-editor/references/travel-templates.md)和自绘卡背 | 照片、邮票都由用户提供。卡片侧立时换面，字正读，最后留阅读时间 |
| [局部运动][cine]、[对照滑动][wipe]、[位置匹配][match] | [水动岸静](../skills/vlog-editor/references/live-photo.md#局部动态照片)和[两次潮水同框](../skills/vlog-editor/references/scene-motion.md#两个可直接试的接法) | 局部动态保留真实时长。对照分界与连续对位已能用原工具完成 |
| [画圈][circle]、[箭头][arrow]、[短语标记][caption] | [手绘线和原声强调](../skills/vlog-editor/references/hyperframes.md#手绘线和原声强调) | 字句保持原位，按实听时间指向某次重复。无字手绘层不带字体 |
| [取帧检查][snap]、[对比度工具][contrast]、[时间线适配][adapter] | [原帧号检查](../skills/vlog-editor/references/delivery.md#实片复查)、[可选源包交接](../skills/vlog-editor/references/hyperframes.md#可选的-hyperframes-交接) | 扁平成片无法单独隐藏文字测背景，按实拍复查。源包只暴露一条 Canvas 时间线 |

## 安装与素材边界

- 保持素材库、编辑器和本地渲染入口。地图、票根、花字、镂空、手账、唱片、圆窗和多格换景已有对应能力。需要时先看[邮册里的原有做法](../skills/vlog-editor/references/postcards.md)。
- 不引入生成服务、云渲染、自动发布、下载器、模型仓库或前端工程。屏幕演示、商业片包装、密集抖动与强闪烁缺少旅行实拍中的通用动机。个别镜头根据需求另做。
- [OpenMontage 许可][om-license]与 [HyperFrames 许可][hf-license]分别查原项目。此次新增实现独立编写，未复制上游程序、提示词、音乐、字体或模板。原有随包文件及许可见[第三方声明](../skills/vlog-editor/THIRD_PARTY_NOTICES.md)。可选 CLI 只在可信副本内操作，禁止把私人画面或原声当成公共示例。

[broll]: https://github.com/OpenMontageInc/OpenMontage/blob/cdf36a075870201b164c1d865c00dbf7243c9ac0/skills/creative/broll-planning.md
[reference]: https://github.com/OpenMontageInc/OpenMontage/blob/cdf36a075870201b164c1d865c00dbf7243c9ac0/skills/meta/video-reference-analyst.md
[burst]: https://github.com/OpenMontageInc/OpenMontage/blob/cdf36a075870201b164c1d865c00dbf7243c9ac0/remotion-composer/src/CollageBurst.tsx
[ground]: https://github.com/OpenMontageInc/OpenMontage/blob/cdf36a075870201b164c1d865c00dbf7243c9ac0/.agents/skills/motion-graphics/grounding/PROTOCOL.md
[ink]: https://github.com/OpenMontageInc/OpenMontage/blob/cdf36a075870201b164c1d865c00dbf7243c9ac0/ink-theater/ink-theater.js
[qa]: https://github.com/OpenMontageInc/OpenMontage/blob/cdf36a075870201b164c1d865c00dbf7243c9ac0/tools/analysis/visual_qa.py
[subs]: https://github.com/OpenMontageInc/OpenMontage/blob/cdf36a075870201b164c1d865c00dbf7243c9ac0/tools/subtitle/subtitle_gen.py
[om-license]: https://github.com/OpenMontageInc/OpenMontage/blob/cdf36a075870201b164c1d865c00dbf7243c9ac0/LICENSE
[registry]: https://github.com/heygen-com/hyperframes/blob/e632441f460f36461756c177456c9fe513f0783e/registry/registry.json
[snap]: https://github.com/heygen-com/hyperframes/blob/e632441f460f36461756c177456c9fe513f0783e/packages/cli/src/commands/snapshotReview.ts
[contrast]: https://github.com/heygen-com/hyperframes/blob/e632441f460f36461756c177456c9fe513f0783e/packages/cli/src/commands/contrast-measure.ts
[adapter]: https://github.com/heygen-com/hyperframes/blob/e632441f460f36461756c177456c9fe513f0783e/packages/core/src/adapters/gsap.ts
[hf-license]: https://github.com/heygen-com/hyperframes/blob/e632441f460f36461756c177456c9fe513f0783e/LICENSE
[whip]: https://github.com/heygen-com/hyperframes/blob/e632441f460f36461756c177456c9fe513f0783e/registry/components/whip-pan-cut/whip-pan-cut.html
[tear]: https://github.com/heygen-com/hyperframes/blob/e632441f460f36461756c177456c9fe513f0783e/registry/components/torn-paper-rip/torn-paper-rip.html
[turn]: https://github.com/heygen-com/hyperframes/blob/e632441f460f36461756c177456c9fe513f0783e/registry/blocks/transitions-3d/transitions-3d.html
[cine]: https://github.com/heygen-com/hyperframes/blob/e632441f460f36461756c177456c9fe513f0783e/registry/blocks/cinemagraph/cinemagraph.html
[wipe]: https://github.com/heygen-com/hyperframes/blob/e632441f460f36461756c177456c9fe513f0783e/registry/components/before-after-wipe/before-after-wipe.html
[match]: https://github.com/heygen-com/hyperframes/blob/e632441f460f36461756c177456c9fe513f0783e/registry/blocks/avatar-match-cut/avatar-match-cut.html
[circle]: https://github.com/heygen-com/hyperframes/blob/e632441f460f36461756c177456c9fe513f0783e/registry/components/hw-callout-circle/hw-callout-circle.html
[arrow]: https://github.com/heygen-com/hyperframes/blob/e632441f460f36461756c177456c9fe513f0783e/registry/components/hw-arrow/hw-arrow.html
[caption]: https://github.com/heygen-com/hyperframes/blob/e632441f460f36461756c177456c9fe513f0783e/registry/components/caption-clip-wipe/caption-clip-wipe.html
