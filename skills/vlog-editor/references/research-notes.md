# 研究取舍

2026-10-12 只读核对以下作者仓库；借鉴工作方法，未复制/执行外来代码、安装依赖或下载音乐。项目规则与明确用户约束优先。

- [difanyi / travel-vlog-autoedit](https://github.com/difanyi/auto-video-editing-skills/blob/main/skills/travel-vlog-autoedit/SKILL.md)：采纳生活瞬间、动作语义、推进与真实收束，以及现场声/对白/BGM 各自处理。未采纳每次新版本、全片扫描、固定黑幕或固定结尾时长。
- [Alex2135 / editorial heuristics](https://github.com/Alex2135/codex-video-editor/blob/main/references/editorial-heuristics.md)：采纳短名单密集证据、动作中心取段、序列整体判断和有邻接约束的局部修订。未移植其 JSON 协议、固定片长/镜头时长、卡拍比例、禁用变速或多重强制批准。
- [junwen853 / travel-video-studio-skill](https://github.com/junwen853/travel-video-studio-skill)：采纳免费音乐搜索与试听/条件记录、弱段落定向复查未用素材。未引入其整套工具链、付费/登录依赖、无人值守承诺和大量重复审计层。

三个参考都不能证明本地工具已具备音频感知或特定编辑接口能力；本入口明确区分意图、实现、小试和真实人审。未实施新的自动编排器或音乐检索 API；搜索使用会话已有工具，执行复用当前项目清单及 Editroom 实际能力。

按[本地 Skill 说明](https://learn.chatgpt.com/docs/build-skills)在 `.agents/skills/vlog-editor/` 保留[一个实体入口](../SKILL.md)。运行时验证记录另见 [VALIDATION.md](../VALIDATION.md)。

## 原创配乐

[配乐研究与 Skill 取舍](scoring-research.md)记录影视配乐、叙事广播和游戏音乐中适合旅行片的做法。剪辑时直接用[按画面写配乐](scoring.md)。

## 旅行片后期制作

本地只引入以下三个静态参考文件，按原仓库版本保留内容和许可。按[后期制作](finishing.md)转译为旅行片操作，不执行第三方安装脚本或使用其默认工程配置。

- [HeyGen HyperFrames](https://github.com/heygen-com/hyperframes/blob/0637709ee4c732022679be1b4e98582221dac3db/skills/hyperframes/references/overlays.md) 的 [overlays.md](upstream/hyperframes/overlays.md)，[Apache-2.0](upstream/hyperframes/LICENSE)。采用独立透明层、入出动画、背景对比度检查，渲染使用自有模板和离线浏览器。
- [Video Shotcraft](https://github.com/Vincentwei1021/video-shotcraft/tree/94b137823f3ecc727b72b15bab47877f99f4d2b2/references/shots/transition) 的 [transition-hidden-cut](upstream/video-shotcraft/transition-hidden-cut.md) 和 [circle-match-iris](upstream/video-shotcraft/circle-match-iris.md)，[Apache-2.0](upstream/video-shotcraft/LICENSE)。仅使用两张转场设计卡，不依赖 Remotion 或产品演示源码。

其余参考采用方法，脚本在本项目实现。

- [HyperFrames 的变量与合成](https://github.com/heygen-com/hyperframes/blob/a407c084a6075ca87f1cbca4b59f9b30b5b8f303/skills/hyperframes/references/format.md)和[画面复查](https://github.com/heygen-com/hyperframes/blob/a407c084a6075ca87f1cbca4b59f9b30b5b8f303/skills/hyperframes/references/review.md)用于设计[可修改图层](hyperframes.md)、关键状态、小屏和剪口检查。分层动画的实测范围见[验证记录](../VALIDATION.md#分层动画)。沿用本地渲染、实拍与声音判断和完整 Demo 确认流程。

- [乘风剪辑字幕](https://github.com/Agentchengfeng/chengfeng-videocut-skills/blob/a33b43e08c34fa8beeb5e78498e852f4e80975a5/plugins/chengfeng-videocut/skills/chengfeng-subtitle/SKILL.md) 提供源稿随剪辑重排思路，按本片实际音频片段与源时间排列。
- [Color Grading Skill](https://github.com/kajisho5/color-grading-skill/blob/07e40a42ea7ae62d25174fd83cbd732a4f40ff5a/SKILL.md) 用于对照显式调色参数和预检方式。颜色处理依本机 Editroom 接口，不加载外部 LUT 或服务。

## 主题花字与图形转场

- [Remotion 转场](https://github.com/remotion-dev/skills/blob/main/skills/remotion-best-practices/remotion-markup/transitions.md)提供叠层与重叠剪辑的区分。[GiveMotion](https://github.com/givemotion/givemotion/blob/main/skills/givemotion/references/techniques/scene-transitions.md)提供边缘装饰与形状揭示思路。图形脚本在本地独立实现，不依赖外部运行时。
- [Google Fonts 站酷快乐体](https://github.com/google/fonts/tree/ba5b6e57f9ba58c967fbe54dafb5eaa12fcc77c9/ofl/zcoolkuaile)与[志莽行书](https://github.com/google/fonts/tree/ba5b6e57f9ba58c967fbe54dafb5eaa12fcc77c9/ofl/zhimangxing)保留该版本的原始 TTF 和各自 OFL 1.1 许可，位于 assets/fonts。

## 归藏产品视频的动效

参考本机 `guizang-product-video-skill` 的视觉词汇、音画对位、验收方法和 `assets/fx-lab` 六个示例。将切片、汇聚和环绕层次改为[按实拍设计](scene-motion.md)的字稿、转场和 Live 窗口控制。逆光、边缘拖线和局部排印只在现场有依据时定制。独立实现，不依赖上游工程、组件、音效库或商业片叙事结构。

## 旅行邮册版的换景设计

从一版旅行邮册的修改清单、实际效果逻辑、分轨方案和成片采样中提炼[场景换景](scene-bridges.md)。上层 27 个剪点按共用手法归类，开场越岭与跨城明信片单列。保留逐处找实拍依据、两侧非对称取段、独立图层和相邻帧验收的方法。原项目的坐标、图像、排除意见、帧率、轨号和音效不作为其他项目的默认值。通用脚本不读取该工程。

## 转场和实拍如何接上

[让画面落进实景](scene-bridges.md#让画面落进实景)和[转场诊断](diagnostics.md#转场为什么出戏)从以下资料提炼检查方法。具体动作、色彩和时机要用当前两镜试剪。

- 先核对切点两侧观众在看什么，形状或动作能否承接视线。[Smith 的电影连续性注意理论](https://www.researchgate.net/publication/269795590_The_Attentional_Theory_of_Cinematic_Continuity)和[Adobe 的匹配剪辑示例](https://www.adobe.com/creativecloud/video/post-production/cuts-in-film/match-cut.html)
- 画片靠四角匹配透视，模糊投影前给图层留足边缘。独立实现几何和边界处理，不依赖 After Effects。[Corner Pin](https://helpx.adobe.com/after-effects/using/distort-effects.html) 和 [Grow Bounds](https://helpx.adobe.com/after-effects/using/utility-effects.html)
- 检查前后景是否共享光向，连续帧内颜色是否稳定。人像换背景与视频协调研究只用于提出检查问题，未接入模型。[Relightful Harmonization](https://arxiv.org/abs/2312.06886) 和 [Deep Video Harmonization](https://arxiv.org/abs/2205.00687)

## 观看意愿与叙事节奏

下列证据分别回答互动、理解、记忆、主观投入和创作取舍。它们没有验证一套通用的旅行片时长公式。[镜头时长的判断](editorial.md#镜头多长由任务决定)和[两版时间表](pacing-examples.md)由本项目按使用场景设计。

### 观众行为

- Xu 等从 25 条哔哩哔哩旅行 Vlog 中筛选 132 个高参与片段，分析了画面美感、剪辑、粉丝互动、幽默和旅行体验等内容。选材时同时找当地体验和人物趣味。弹幕活跃只能说明这批片段的互动情况，无法推断完播率。[Tourism Management 原研究](https://www.sciencedirect.com/science/article/pii/S0261517721000455)
- YouTube 的开场指标观察播到第 30 秒时还有多少观众。曲线尖峰可能是重看或分享，也可能是片段难懂。用于已发布版本的诊断，不规定片头应做满 30 秒。[YouTube 留存说明](https://support.google.com/youtube/answer/9314415?hl=en)
- 电视片段和有声故事实验记录到，参与者自报的投入程度随叙事情绪变化。剪辑时保留观众能体会到变化的现场反应。实验没有直接测量平台退出行为。[Song 等的叙事投入研究](https://pmc.ncbi.nlm.nih.gov/articles/PMC8379980/)

### 理解、记忆和速度感

- 观看和回忆视听故事时，与其他事件语义或因果联系更强的事件更容易被记住。用于筛选能连接前后文的核心事件。记忆表现不能预测某条片的完播率。[自然叙事事件记忆研究](https://pmc.ncbi.nlm.nih.gov/articles/PMC9307577/)
- 在叙事电影的事件划分实验中，动作中断比单纯时空改变更影响观众如何划分事件。跨机位先保动作，进入新段再给明确变化。[Magliano 与 Zacks 的连续性剪辑研究](https://pubmed.ncbi.nlm.nih.gov/21972849/)
- 画面中人脸较小且背景杂乱时，判断表情更慢。小窗和远景里要读表情时，先减少干扰或换近景，再调整停留时间。[Cutting 与 Armstrong 的表情辨识研究](https://pmc.ncbi.nlm.nih.gov/articles/PMC4819543/)
- 流行电影统计中，高潮前段常见镜头变短和运动增强，末段则有反向变化。剪辑时把切换频率和画面运动一起考虑，不照搬长片的分幕比例。[Cutting 的电影节奏研究](https://pmc.ncbi.nlm.nih.gov/articles/PMC5256470/)
- 在同一电影的 2 至 3 秒实验片段中，剪法影响主观时长，连续性剪辑片段甚至被感知为更长。只据此提醒复看实际时间感，不推出快切一定把影片拖慢。[时间知觉实验](https://pubmed.ncbi.nlm.nih.gov/36418366/)

### 创作者的实践

- Ira Glass 用一连串行动和回看经历的时刻组织故事。旅行片可以用一声笑、对视或停顿表达体会。开场提问可由具体画面引出，避免硬塞旁白。[Ira Glass 本人讲述](https://transom.org/2004/ira-glass/) 和 [Transom 开头案例](https://transom.org/2018/question-start-story/)
- Vlog 创作者 Lucy Moon 希望观众感到平静和亲近，同时主动删去重复表达。适合慢旅行的取舍是留住感受，压缩重复。[YouTube 创作者访谈](https://blog.youtube/creator-and-artist-stories/discover-the-cinematic-vlogs-of-lucy-moon/)
- Walter Murch 描述了复杂声音场景中撤掉音乐、让特定话语被听见的取舍。可把现场声接过音乐的瞬间作为节奏变化，不规定固定层数。[Walter Murch 的混音实践](https://transom.org/2005/walter-murch/)

### 影视飓风课程选段

以下为抽看的示范和本工作流的取舍。剪辑时可直接用本地参考，无需打开课程。示例中的渡船、湿鞋和时间线是独立的假设素材。

- [第 3 课](https://www.bilibili.com/cheese/play/ep2561238) 05:10–05:38。动作切到眼部细节，相似的景色因前后镜头发生不同联想。用于检查[相邻镜头产生的含义](shot-sequences.md)，尤其留意无意安排的反应。
- [第 4 课](https://www.bilibili.com/cheese/play/ep2561239) 04:00–04:53 实听海浪先于画面进入。07:02–07:22 和 09:44–10:21 参考低频与物件拟音演示，后者未核实处理后的听感。把[声音先行、听觉距离和拟音](sound-design.md#声音的进出)作为选择，提前多久、声音多重由本片决定。
- [第 13 课](https://www.bilibili.com/cheese/play/ep2561354) 11:58–14:27。借表盘回顾整片进展，引出[时钟复查](editorial.md#时钟复查)。它帮助定位重复，也允许沉浸段跨过刻度。没有据此设定注意力周期。
- [第 14 课](https://www.bilibili.com/cheese/play/ep2561355) 04:32–07:04、08:42–09:06、12:01–12:17。参考事件与支线的整理、讲述下穿插动作细节、亮度与单通道曲线的对照。分别落在[选主线](editorial.md#先找最值得等的那一刻)、[组接](shot-sequences.md)和[调色](finishing.md#调色)里。没有预设解说结构或统一滤镜。

补充参考见[哥伦比亚大学的蒙太奇词条](https://filmglossary.ccnmtl.columbia.edu/term/montage/)、[语境影响面部表情判断的实验](https://pmc.ncbi.nlm.nih.gov/articles/PMC1810228/)、[景别与画面信息](https://learnaboutfilm.com/film-language/picture/shotsize/)和 [Adobe 的剪辑类型说明](https://www.adobe.com/creativecloud/video/post-production/cuts-in-film)。[组接示例](shot-sequences.md)按旅行片的实际问题组织，便于比较处理效果。

## 守拙的动画工程

[四个工程的源码入口与实拍应用](shouzhuo-motion.md)。前三项从本地源码取无声样帧，第四项研究卡片、灯光与光学处理的代码。

## OpenMontage

按[固定提交 cdf36a0](https://github.com/OpenMontageInc/OpenMontage/tree/cdf36a075870201b164c1d865c00dbf7243c9ac0)的 Git 文件树核对。团队分批全文研读 1,106 份 Markdown（逐字节去重后 762 份）、13 份 `pipeline_defs/*.yaml` 和两份宿主规则 `.windsurfrules`、`.cursor/rules/openmontage.mdc`。170 批按字符偏移还原后与原文逐份比对，所有路径含副本均核对 Git blob。范围是文档和流程定义，未运行上游程序。

| 上游材料 | 旅行工作流中的落点 |
| --- | --- |
| `skills/INDEX.md`、`meta`、宿主入口与流程定义 | 同一入口按交付目标选择起点，只加载本轮需要的说明。共用[剪辑计划](edit-handoff.md)，区分任务进度、技术通过和用户确认。 |
| `documentary-montage`、`cinematic`、`hybrid` | 从实拍找情绪变化和记忆点，[分组找素材](retrieval.md)，试邻镜关系、声音进出和有意义的停留。用已有预览比色块，不依赖模型权重或外部素材库。 |
| 参考分析、创意指南、动画和解说流程 | [拆解镜头](reference-cut.md)，由实物决定[包装](graphics.md)的材质、光色、层级和运动。 |
| 多版本、口述、字幕、录屏与本地化流程 | [短版独立表达](editorial.md#短版与改画幅)，按实剪重排字幕，核查语义、遮挡、声画同步与各版本差异。 |
| 两套宿主内的音视频、动效、HyperFrames 等技术资料及 QA 文档 | [声音设计](sound-design.md)、[定位与合成](compositing.md)、[输出校验](delivery.md#实片校验)及[按依赖续做](delivery.md#中断后续做)。本地用合成输入验证脚本，听感与创作判断仍靠实片。 |

### 纪实蒙太奇的镜头数和配乐

`documentary-montage` 用[情绪与平均停留时间](https://github.com/OpenMontageInc/OpenMontage/blob/cdf36a075870201b164c1d865c00dbf7243c9ac0/skills/pipelines/documentary-montage/scene-director.md#L39-L50)估算一分钟要安排多少个画面位置，随后[核对数量与总长](https://github.com/OpenMontageInc/OpenMontage/blob/cdf36a075870201b164c1d865c00dbf7243c9ac0/skills/pipelines/documentary-montage/scene-director.md#L283-L290)。旅行片常有一句话或一个完整动作撑起一段，实拍长度差异很大。仅在[限时试排](editorial.md#片长已定时怎么取舍)时用本片的速度估算检索量。

上游[默认必须配乐，用户可明确取消](https://github.com/OpenMontageInc/OpenMontage/blob/cdf36a075870201b164c1d865c00dbf7243c9ac0/skills/pipelines/documentary-montage/idea-director.md#L80-L95)，同时[安排音乐退场的窗口](https://github.com/OpenMontageInc/OpenMontage/blob/cdf36a075870201b164c1d865c00dbf7243c9ac0/skills/pipelines/documentary-montage/edit-director.md#L326-L327)。旅行片在试排时[主动决定哪里用音乐](music.md#先决定哪里用音乐)。实听人声、动作和空间能否独立成立，再决定是否配乐、何时留白。

保留原生音画理解和完整 Demo 确认流程，粗剪与精剪均在 Editroom 进行。上游的运行时、供应商接入、自动上传或发布、强制尾卡、评分阈值和逐阶段审批不随方法引入。没有复制其代码、素材或音乐。
