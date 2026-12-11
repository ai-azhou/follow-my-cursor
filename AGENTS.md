# 给 Agent：帮用户做一个「会看着鼠标的角色」网页

代码已经写好了。你**不用写代码**，只要帮用户把素材做出来、放进 `input/` 的指定位置、跑几条命令，就能在浏览器里看到效果。
每一步都有能自己判的验收数字，不过关就只重做那一步。

## 0. 先问用户三件事（一次问完）

1. **主体**：一张宠物 / 角色的照片（侧着、躺着、背景乱都行），或者一句话描述。
2. **选哪一档**（把这张表给用户看）：

| 档位 | 效果 | 要准备 | 视频花费（按 Seedance 2.5 720p 4 秒约 80 积分/段估，各平台计价不同，以实际为准） |
|---|---|---|---|
| 2 段 | 真 3D 转头约 45°，**只会看左右** | 正面图 + 2 段视频 | 约 160 积分 |
| 4 段 | 会看左右和上下 | 正面图 + 4 段视频 | 约 320 积分 |
| 8 段 | 八个方向都能真转；鼠标绕圈时头会先回正再转出去 | 正面图 + 8 段视频 | 约 640 积分 |
| 8 段 + 本机补外圈 | 接近 16 段的手感（绕圈也顺），但停在两个方向正中间时会落到最近的方向 | 8 段视频 + 本机 RIFE 补帧（要装 torch 和 RIFE 权重） | 同 8 段 |
| 16 段 | 任意方向，绕圈也顺 | 正面图 + 8 段 + 8 段外圈（外圈要等前 8 段做完） | 约 1,280 积分 |

   拿不准就推荐：先做 **2 段**（2 段视频约 160 积分，以所选平台的实际计价为准，先看效果），喜欢再升 **8 段**；用户电脑能装 torch 就加本机补外圈。
3. **用什么出图 / 出视频**：有 Gemini 订阅 → 图在 Google Flow 里用 Nano Banana 3；有 API key → 你可以替用户调用（key 只从环境变量读，**不要写进任何文件**）；在国内 → 用能调 Seedream（出图）、Seedance 2.5（出视频）的平台。

**花钱的生成每次先报次数和积分，用户同意再跑；每段视频只生成 1 次**，看过检查结果再决定要不要重抽。

## 1. 环境（一次）

```bash
python3 -m venv .venv && source .venv/bin/activate      # Windows：py -3 -m venv .venv; .venv\Scripts\activate
python -m pip install -r requirements.txt
# 也可以不建环境，直接：uv run --with opencv-python-headless --with numpy --with pillow python tools/…
```
看效果要用本地服务（浏览器不让直接双击打开的页面读帧数据）：`python3 tools/serve.py` → 打开它打印的地址；停止：`kill $(cat web/.serve.pid)`。

Windows PowerShell 中把 `python3 …` 换成 `py -3 …`。停止服务用 `Stop-Process -Id (Get-Content web/.serve.pid)`。Windows 尚未实测。

## 2. 目录约定（只往这几个位置放东西）

```
kit.json                 选好档位后改 tier，主体描述填 subject（提示词会自动填进去）
input/front.png          正面主图：透明底 PNG 或纯绿底
input/first_frame.jpg    视频首帧（tools/first_frame.py 生成）
input/ends/<方向>.jpg     可选：每个方向的尾帧（GPT Image 改图，见 tools/prompts.py ends）
input/video/C_L.mp4 …    辐条视频：从正面转到某方向（方向名 L R U D UL UR DL DR，都是观众看过去的方向）
input/video/ring_L_UL.mp4 外圈视频：从一个方向转到相邻方向（16 段才要）
input/video/bridge_L_UL.mp4 本机补帧补的外圈（tools/bridge.py 生成）
web/                     网页（index.html），构建结果写在 web/frames/
check/                   检查图
```

## 3. 视频版

| 步 | 做什么 | 命令 / 提示词 | 验收 |
|---|---|---|---|
| 1 | 出正面主图，存 `input/front.png` | `python3 tools/prompts.py front`（NB3 / GPT Image / Seedream 三种写法） | 正对镜头、眼睛睁开、背景透明或纯绿均匀、头顶上方和左右有空 |
| 2 | 做视频首帧 | `python3 tools/first_frame.py` | 输出的 `subject_height` 在 0.55–0.85、`top_margin` ≥ 0.06，没有 ⚠ |
| 3 | 生成辐条视频 | 运行 `python3 tools/prompts.py video --tier <2\|4\|8\|16>`，把参数替换成选好的数字。本机补外圈用 `--tier 8`。16 段先做输出中的 1–8 段 | 按输出的文件名保存 MP4 |
| 4 | （16 段才要）生成 8 段真外圈 | 先 `python3 tools/end_frames.py` 得到 `input/video/end_*.jpg`，再用 `python3 tools/prompts.py video --tier 16` 输出的第 9–16 段提示词、首帧和尾帧 | 8 段外圈的文件名照抄 |
| 4′ | （8 段 + 本机补外圈）本机补帧 | `pip install torch`，RIFE v4.26 权重放 `tools/rife/flownet.pkl`，再 `python3 tools/bridge.py`。产出 `input/video/bridge_*.mp4` 或 `.avi`，构建都能读 | 打印「补了 8 段」。补帧只用于过渡（`build.py` 自动标记） |
| 5 | 构建 | `python3 tools/build.py` 默认使用 `kit.json` 的 `tier`，可用 `--tier` 覆盖。先看效果可加 `--quick` | `web/frames/report.json` 的 `ok` 应为 `true`。`missing` 列出欠缺的必需段，`segments` 中的 `why` 写出不过关的原因 |
| 6 | 看效果 | `python3 tools/serve.py`，打开地址；`?debug=1` 看朝向面板 | 头跟着鼠标连续转、不闪、不重影；停下时画面清楚 |

辐条用首尾帧模式，只给首帧。平台若分「首帧」「首尾帧」两种任务，只给首帧时选「首帧」。没有照片时，`prompts.py front` 也会打印三家的文生图写法。

可选：给每条辐条一张尾帧。`python3 tools/prompts.py ends` 会打印每个方向的改图提示词、带尾帧时的视频提示词和实测结论。视频会停在这张图上，身体更稳、帧更清楚。尾帧用 GPT Image 出；NB3 的转头图只转约 10°，视频也只会转这么多。要在把首尾帧锁住的首尾帧模式下用，只把图当参考的模式不行。实测只有往左、往左上两个方向，先拿一个方向试，用户看过再决定要不要全做。

### 构建报告

- `coverage` 列出实际通过的辐条、真外圈和本机补帧。`missing` 列出未找到或未通过的必需段。16 段档需要真外圈。`conflicts` 列出同一方向或同一外圈边重复的文件及保留项，真外圈优先，其次按 MP4、MOV、AVI 取一份。
- `input_size` 是素材的宽和高。宽高比须在 3:4 的相对误差 2% 以内。尺寸不同的素材统一到第一条合格辐条的 `working_size`。
- `thresholds` 记录验收门槛。`green_border` 须 ≥ 0.85，辐条 `direction_cos` 须 ≥ 0.35。真视频的头部位移须达到画宽的 2%。
- `first_frame_diff` 和每个外圈端点的 `<方向>_diff` 是 0–255 的平均色差，只比较两帧任一透明度 > 0.5 的区域。辐条首帧须 ≤ 18，外圈每端须 ≤ 22。`forward_diff` 与 `reverse_diff` 是两端色差的均值，反向比正向低至少 20% 时，报「首尾帧传反了」。

缺段时，若仍有段通过，`preview_published: true` 表示已写出部分预览。若本次无法生成预览，`preview_published: false`，已有帧图会保留，`web/frames/report.json` 和 `web/frames.failed.json` 记录这次失败。

## 4. 可选：录一段预览并量手感

```bash
npm i -D playwright && npx playwright install chromium
node tools/record.cjs "http://127.0.0.1:8730/?debug=1" check/预览.mp4
```
`check/预览.mp4.metrics.json` 里：`display_err_frames` 应为 0–2（显示的帧和该显示的位置差太多 = 跳一下）、`stalls` 应为 0（鼠标在动头却停住）、`lag_deg` 绕圈落后的角度（实测：16 段 4.0°、8 段 + 本机补外圈 4.8°、8 段 11.5°、4 段 29.7°）。

## 5. 进一步应用

- **放进自己的网页**：把 `web/engine.js` 和 `web/frames/` 拷过去，页面里放一个铺满的画布，`frames/` 和页面在同一层：
  ```html
  <canvas id="stage" style="position:fixed;inset:0;width:100vw;height:100vh"></canvas>
  <script type="module">
    import { start } from './engine.js';
    start({ canvas: document.querySelector('#stage') });
  </script>
  ```
  （画布按固定铺满写；放进会滚动的区域时，要自己同步画布在视口里的位置。）选项见 `engine.js` 顶部 `DEFAULTS`（大小、跟随速度、多远算转到头、多久没人动开始自己东张西望）。外部控制：`window.__setPointer(x, y)`。
- **换主体**：改 `kit.json` 的 subject，换掉 `input/` 里的东西，重新跑构建。
- **不要改** `engine.js` 的跟随逻辑来「修」素材问题：素材不过关就重出素材。

## 6. 已知限制（照实告诉用户）

- 视频版的帧是视频模型画的，比原图稍软；`build.py` 已经把相邻帧的清晰度拉平，停下时不会一清一糊。
- 8 段没有外圈：鼠标绕圈时，头在两个方向之间会先往正面收一点再转出去。本机补的外圈只能路过（补帧只会挪像素、不会转立体，停住能看出耳朵有一点重影），所以停下时头会落到最近的真视频帧。
- 补帧不要用普通光流（OpenCV 之类）代替 RIFE：实测 45° 转头的中间帧脸会化开、出两套眼睛。
- 一般帧包 10–25 MB，手机上第一次打开要等几秒。
