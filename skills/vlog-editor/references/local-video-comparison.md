# 本地多图与视频对照

仅在获准离线实验时使用，环境见[本地索引](local-content.md)。先核查指纹、授权与历史排除，原片只读。按[音画窗口](video-review.md)复核结果，禁止 GUI 播放审片。

`prepare_video_comparison.py`只处理显式最多五条来源：各约2秒窗，项目内FFV1无损RGB8/CFR30/768x432片，实际解码61帧中取0、12、24、36、48、60六帧，生成同像素PNG。CFR只是实验标准化，原片不改；原片VFR的时间映射按seek偏移+CFR秒近似，不能当精确原片剪点。

`compare_local_video.py`限五窗、六帧、700 tokens、temperature=0、非思考、7GiB MLX/128MiB cache；输出必须在analysis/local-video-compare/。串行加载官方本地模型、trust_remote_code=False、离线，不写生产索引或用户决定。multi使用PNG；native通过真实video processor读取本地视频，核对与PNG完全一致的像素、解码索引/fps、视频视觉张量、时间标记与实际vision forward。native并非把多图改名。

同空间输入最终448x768。multi六个image时间组/2016视觉tokens；native三组双帧时间patch/1008视觉tokens，含0.2、1.0、1.8秒标记。差异是架构路径，不能强行当同token预算比较。生成时间包含vision/prefill/decode，预处理包含本地解码；没有音频输入或逐帧全片覆盖。

实验version2缓存绑定源指纹、clip/PNG SHA256与时间、模型配置/权重/分词器/图片及独立视频处理器配置、提示/schema/脚本摘要、模式、运行库和生成设置。绑定变更后重跑。保留 low/unverified，complete 仅证明结构与绑定成功。

4B 对照仅用魔搭 Qwen/Qwen3.5-4B 官方安全权重，逐项校验后本地转换。语言层 4-bit，部分视觉参数保留高精度。历史小样仍有虚构装备和推断身份的问题，仅用于疑难窗口比较，不扩展为全库生产流程。
