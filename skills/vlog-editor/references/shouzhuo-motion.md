# 从守拙的动画工程学旅行剪辑

先找到观众要跟随的东西，再安排动作。给每次尝试留一个直接切的对照。在正常速度下，如果看包装时漏掉了人的表情、浪花或方向变化，先收掉次要动作。

以下方法来自 [@守拙Shouzhuo 的四个视频工程](https://github.com/Shouzhuo03/Shouzhuo-Video-Projects/tree/58fc84169a6c73c42595c04503ed3fc91b90a4ab)。源码链接固定在阅读版本，仓库标明 [CC BY 4.0](https://github.com/Shouzhuo03/Shouzhuo-Video-Projects/blob/58fc84169a6c73c42595c04503ed3fc91b90a4ab/LICENSE)，[第三方素材另列](https://github.com/Shouzhuo03/Shouzhuo-Video-Projects/blob/58fc84169a6c73c42595c04503ed3fc91b90a4ab/THIRD_PARTY_NOTICES.md)。本技能根据实拍需求独立实现，未引入上游代码、字体、图像或音轨。

## 跟拍和预判 · 分身乏术

读 [shots.js 的 chase](https://github.com/Shouzhuo03/Shouzhuo-Video-Projects/blob/58fc84169a6c73c42595c04503ed3fc91b90a4ab/01-split-desktop/shots.js#L15-L48)。同一次拖动，可以让镜头先交代起点、延迟跟随，也可以预先移向下一个落点。看 [main.js](https://github.com/Shouzhuo03/Shouzhuo-Video-Projects/blob/58fc84169a6c73c42595c04503ed3fc91b90a4ab/01-split-desktop/main.js) 如何把运动模糊的采样限制在当前镜头内。

- 跟着人物看风景时，先让转头或手指出现在画面里，再顺方向把景色让出来。小窗跟随可先试迟 3–5 帧，按 60 fps 计。原机位已经跟得好时，保留原运动。
- 快速骑行后接宽阔海岸，可让视线先落在道路的消失点，下一镜在附近打开海平线。看不清前方时选另一条清楚的原片。
- 在[主体匹配与轮廓换景](scene-motion.md)中逐处核对起点、落点和前后余量。禁止为了动画的模糊拖尾跨越实际剪点或人工排除范围取帧。

## 有重量的移动 · 复刻

读 [motion.js](https://github.com/Shouzhuo03/Shouzhuo-Video-Projects/blob/58fc84169a6c73c42595c04503ed3fc91b90a4ab/02-recreation-film/motion.js#L36-L123) 和 [rig.js](https://github.com/Shouzhuo03/Shouzhuo-Video-Projects/blob/58fc84169a6c73c42595c04503ed3fc91b90a4ab/02-recreation-film/rig.js#L127-L163)。位置、倾角、缩放各有自己的时序，横向速度带动倾斜，停止后姿态才稳定。

- 让前一镜缩成相纸时，先缩小，再转动纸边，最后落在下一镜的空角。现有 `nest` 把旋转峰值放在纸边显现途中，落定后只留静态倾角。
- 拖出车票、相册、唱片时辨认受力点。票根可以短促回弹，硬封套只需一次轻微跟随。若题字和人脸也跟着晃，减掉旋转或拉长落定后的时间。
- 用[多画面](live-photo.md)时只允许当前主角抢先运动。其余窗口留在原位，让观众知道下一个动作从哪里来。

## 让文字借景 · 没有 AI 的世界线

读 [break.js 的 climbPath 和 paintClimb](https://github.com/Shouzhuo03/Shouzhuo-Video-Projects/blob/58fc84169a6c73c42595c04503ed3fc91b90a4ab/03-world-without-ai/screens/break.js#L114-L150)。它沿曲线累计距离，按弧长排字，用切线决定朝向，再把出现时间落在预设事件上。另看 [shots.js](https://github.com/Shouzhuo03/Shouzhuo-Video-Projects/blob/58fc84169a6c73c42595c04503ed3fc91b90a4ab/03-world-without-ai/shots.js#L46-L56) 如何给同一动作安排不同景别。

- 山脊、公路、波峰适合带出短片名。[弧线花字 arc](graphics.md#可执行的透明层)按字稿的透明间隙错时入场，最后落成水平原稿。连笔字用柔边展开。需要全程贴合真实轮廓时，按该镜单独画路径和遮挡，arc 不做自动跟踪。
- 读字期间优先稳定。需要换景时，等完整标题读清再穿过笔画。初次出现的地点说明继续放在干净的角落。

## 光、材质和收势 · 音效视频

看 [seg03 的卡片落位](https://github.com/Shouzhuo03/Shouzhuo-Video-Projects/blob/58fc84169a6c73c42595c04503ed3fc91b90a4ab/04-sfx-video/video/segments/seg03/index.js#L724-L756)、[光学后期](https://github.com/Shouzhuo03/Shouzhuo-Video-Projects/blob/58fc84169a6c73c42595c04503ed3fc91b90a4ab/04-sfx-video/video/shared/optical-post.js#L89-L127) 和 [霓虹时间轴](https://github.com/Shouzhuo03/Shouzhuo-Video-Projects/blob/58fc84169a6c73c42595c04503ed3fc91b90a4ab/04-sfx-video/video/shared/neon/timeline.js)。

- 夜市招牌、渡轮窗灯可以顺着实拍灯光短亮一次。光晕限于灯和附近反射，别让黑位发白。日光下优先用真实反光和接触阴影。光盘保留银色。
- 包装虚化只放在相册和封套后方。纸纹固定在物体表面，检查边缘阴影有没有被画布切出方框。主体清楚时省去全局色散、暗角与模拟屏幕网纹。
- 一段只强调一个落点。现场有翻页、关门、踏水或笑声时，先听清实际发生的时刻再安排动画。无需借用示例音轨。

## 在剪点上验证

挑同一组素材分别看无包装、带包装的版本。先看动作起点到落点是否自然，再检查停留帧的字形与主体，最后连看前后两镜。用实际工程帧率换算时间。若包装停止后视线还在找人物、整屏忽然变灰或夜景被闪白，缩短遮盖，恢复原画或重新选色。
