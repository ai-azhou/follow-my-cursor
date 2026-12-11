# 会看你的角色 · follow-my-cursor

<p align="center"><img src="docs/demo.gif" width="320" alt="鼠标移到哪，小猫就转头看向哪"></p>

## 能做什么

一张正面图，加几段「转头」视频，做成一个网页里的角色：鼠标移到哪，它就转头看向哪。

转头是视频模型真拍出来的 3D 转头，能转到侧脸、抬头、低头，连续、不闪、不重影。你家的猫、自己的角色、手办照片都可以，侧躺着、背景乱的照片也行，第一步会先改成一张正面图。

代码已经写好了，你不用写代码。素材怎么出、放在哪、出了问题怎么查，都写在 [`AGENTS.md`](AGENTS.md) 里，交给你的 AI 助手（Agent）照着做就行。

## 把这段话发给你的 Agent

```text
帮我用 follow-my-cursor 做一个会跟着鼠标转头的角色网页：https://github.com/ai-azhou/follow-my-cursor
先把仓库下载到本地，读里面的 AGENTS.md，照着它一步一步来：先问我要角色照片、帮我选档位，再告诉我每个素材用什么提示词出、放到哪个文件夹；素材放好后帮我构建，打开预览给我看。凡是要花积分的生成，先告诉我花多少，我同意了再做。
```

要用能在你电脑上读写文件、跑命令的 Agent（Claude Code、Codex、Antigravity 这类）；网页里的对话模式做不了。

做好以后，想把它放进自己的网页、换个角色、改大小和跟随速度，也直接跟它说。

## 先看效果

仓库里自带一只做好的猫（16 段，任意方向都能转）：

```bash
python3 tools/serve.py
```

打开它打印的地址，移动鼠标。地址后面加 `?debug=1` 能看到它在「朝向平面」上怎么走。

## 怎么做出来的

1. **出一张正面图**：Nano Banana 3、GPT Image、Seedream 都行，让它坐直、正对镜头、换成纯色背景。提示词：`python3 tools/prompts.py front`。
2. **做视频首帧**：`python3 tools/first_frame.py`，把正面图放到绿幕上、留好转头的空间。
3. **补转头视频**：用 Seedance 2.5，首帧给正面图，告诉它「身体不动、只转头、转完停住」，往几个方向各拍 4 秒。每一段的提示词和保存的文件名：`python3 tools/prompts.py video --tier 2`（换成你选的档位：2 / 4 / 8 / 16）。
4. **构建**：`python3 tools/build.py`。它按转头的角度从视频里等距挑帧，把几百帧连成一张「帧图」；网页里鼠标移到哪，角色就沿着帧图里最短的路转过去。

可选：第 3 步之前，先用 GPT Image 给每个方向出一张转了头的图，补视频时当尾帧。视频会停在这张图上，身体更稳、帧更清楚。提示词和实测：`python3 tools/prompts.py ends`。

构建时会自动检查：背景是不是纯绿、首帧对不对、头转的方向和文件名对不对得上、外圈的首尾帧是不是传反了。不过关的那段会写明原因，只重做那一段。

## 选哪一档

| 档位 | 效果 | 要生成的视频 | 视频花费（按 Seedance 2.5 720p 4 秒约 80 积分/段估，以平台实际为准） |
|---|---|---|---|
| 2 段 | 只会看左右 | 2 段 | 约 160 积分 |
| 4 段 | 会看左右和上下 | 4 段 | 约 320 积分 |
| 8 段 | 八个方向都能转；鼠标绕圈时，头会先往正面收一点再转出去 | 8 段 | 约 640 积分 |
| 8 段 + 本机补外圈 | 接近 16 段的手感；方向之间用 AI 补帧过渡（要装 torch 和 RIFE 权重） | 8 段 | 约 640 积分 |
| 16 段 | 任意方向，绕圈也顺 | 8 段 + 8 段外圈 | 约 1,280 积分 |

拿不准就先做 2 段看效果，喜欢再升 8 段。

## 需要什么

- Python 3.10+ 和一个浏览器；依赖是 opencv-python-headless、numpy、pillow：`python3 -m venv .venv && source .venv/bin/activate && python -m pip install -r requirements.txt`（或用 `uv run --with …` 免装）
- 出图：Nano Banana 3、GPT Image、Seedream 任一
- 出视频：能用 Seedance 2.5 首尾帧模式的平台
- 可选：`torch` 和 RIFE v4.26 权重（本机补外圈，见 `tools/rife_model.py` 开头）；`playwright`（录预览、量手感，见 `AGENTS.md` 第 4 节）

## 已知限制

- 帧是视频模型画的，比原图稍软；构建时已经把相邻帧的清晰度拉平，停下时不会一清一糊。
- 给了尾帧的段，最后几帧会比中间清楚一些，转到尽头那一帧身体纹理会变一下。
- 本机补的外圈只能「路过」：补帧只会挪像素、不会真的转，停住时头会落回最近的真视频帧。补帧要用 RIFE，普通光流补出来脸会化开。
- 帧包一般 10–25 MB，手机上第一次打开要等几秒。
- Windows 还没实测。

## 协议

代码 MIT（见 [LICENSE](LICENSE)）。`tools/rife_model.py` 的网络结构来自 Practical-RIFE（MIT），见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。`web/frames/` 里的示例小猫由阿舟用 Nano Banana 3 和 Seedance 2.5 生成，只作演示。
