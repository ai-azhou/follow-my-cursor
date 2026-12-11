"""打印每一步要用的提示词（按 kit.json 里的主体描述填好），Agent 照着交给用户或直接调接口。

用法：
    python tools/prompts.py front              # 第 1 步：正面主图（NB3 / GPT Image / Seedream 三种写法）
    python tools/prompts.py video --tier 8     # 第 3 步：转头视频，每段的模式、首尾帧、提示词、保存文件名、花费
                                               #   --tier 2（只看左右）| 4 | 8 | 16（任意方向，外圈要先做完辐条）
    python tools/prompts.py ends               # 可选：用改图模型出每个方向的「尾帧」（视频停在这张图上，身体更稳）

提示词出处：12-09 实跑（Seedance 2.5 首尾帧 720p 4 秒，橘猫 / 兵马俑各 16 段，方向全对）+ 12-11 改图实测（NB3 / GPT Image 2.6 / Seedream 5.5）
+ 12-11 尾帧实测（往左、往左上各 1 段）
+ 各家官方提示词指南（「只改 X，其余不变」要把不变的东西列出来；透明底要用参数，提示词里也写；首尾帧两张图画幅要一致）。
"""
import json, sys, pathlib, argparse
import sys as _sys, pathlib as _pl
_TOOLS_DIR = str(_pl.Path(__file__).resolve().parent)
if _TOOLS_DIR not in _sys.path: _sys.path.insert(0, _TOOLS_DIR)   # 用 python -I 跑也能找到同目录的 video_spec
from video_spec import RING, SPOKES_BY_TIER

ROOT = pathlib.Path(__file__).resolve().parents[1]
KIT = json.loads((ROOT / "kit.json").read_text(encoding="utf-8")) if (ROOT / "kit.json").exists() else {}
S = {"who_zh": "一只橘猫，胸像", "who_en": "an orange tabby cat, bust portrait",
     "body_zh": "身体和两只前爪", "body_en": "the body and the two front paws",
     "head_extra_zh": "耳朵", "head_extra_en": "the ears", **KIT.get("subject", {})}

ap = argparse.ArgumentParser(); ap.add_argument("what", choices=["front", "video", "ends"])
ap.add_argument("--tier", default=str(KIT.get("tier", "8")), choices=SPOKES_BY_TIER)
args = ap.parse_args()

GREEN_EN = ("Background: one flat, perfectly uniform pure chroma green (#00B140) filling the whole canvas, no gradient, no vignette, "
            "no shadow on the background, no green reflected onto the subject. No furniture, no props, no text.")
TRANSP_EN = ("Output: a PNG with a completely transparent background and a true alpha channel. Everything outside the requested part must be "
             "fully transparent. No checkerboard pattern, no solid white, black, grey or green background, no shadow, no border.")
LOCK_EN = ("Canvas lock: keep the exact full 3:4 framing of the reference image, with the same pixel coordinates, scale and empty margins. "
           "Do not crop, zoom, resize, rotate or recenter; the part must sit exactly where it sits in the reference so it can be stacked back onto it.")

if args.what == "front":
    en = (f"Using the subject in the attached photo as the only reference, create a clean front-facing portrait of this exact same subject ({S['who_en']}): "
          "upright, chest and head facing the camera, eyes open and looking straight into the lens, calm neutral expression. "
          "Keep the identity exactly: the same colors, markings, pattern, eye color, body shape and accessories. "
          "Framing: head and upper body, centered horizontally, the top of the head about 12% below the top edge, wide empty space on the left and right "
          "so the head can turn later. Soft even frontal studio light. " + GREEN_EN + " Photorealistic, sharp detail. Vertical 3:4 image.")
    zh = (f"以图1里的这只{S['who_zh'].split('，')[0]}为唯一参考，生成它的正面胸像：坐直，胸口和脸正对镜头，眼睛睁开直视镜头，表情平静。"
          "保持它的长相完全一致：毛色、花纹、脸上的斑纹、眼睛颜色、体型、配饰都不变。构图：头和上半身，水平居中，头顶离上边约 12%，左右留出大片空白（之后要转头）。"
          "柔和均匀的正面棚拍光。背景是一整块纯色、均匀的绿幕色（#00B140），没有渐变、没有暗角、背景上没有阴影，主体身上不反绿。不要家具、道具和文字。照片级真实，细节清晰。竖版 3:4。")
    print("# 第 1 步：正面主图（任选一家；存成 input/front.png，透明底或纯绿底都行）\n")
    print("## NB3 · Gemini API（response_format 里 aspect_ratio=3:4、image_size=2K；要透明底就加 background=transparent，并把提示词里的绿底那句换成透明那句）\n" + en + "\n")
    print("## NB3 · Google Flow（Agent 对话框，选 Nano Banana 3；上传照片后粘贴下面这段，末尾加一句「只出 1 张，比例 3:4」）\n" + en + " Generate only 1 image, aspect ratio 3:4.\n")
    print("## GPT Image 2.6（edits，带照片；quality=high；透明底用 background=transparent 并把绿底那句换成透明那句）\n" + en + "\n")
    print("## Seedream 5.5（图生图；实测绿底会带渐变暗角，建议用 background=transparent 出透明底；中文更顺）\n" + zh + "\n")
    print("## 没有照片、只有描述（文生图）")
    print(f"- NB3（Gemini API 或 Google Flow）：Create a sharp front-facing bust portrait of {S['who_en']}, "
          f"eyes open toward the camera, wide side margins, vertical 3:4. {GREEN_EN}")
    print(f"- GPT Image 2.6（generations）：Create a centered, front-facing bust portrait of {S['who_en']}, "
          "eyes open toward the camera, wide side margins, vertical 3:4, on a transparent background (background=transparent, output_format=png).")
    print(f"- Seedream 5.5（文生图）：生成{S['who_zh']}的正面胸像，睁眼看镜头，左右留空，竖版 3:4，透明底（background=transparent，output_format=png）。\n")
    print("实测（12-11，两张真实照片）：三家都能把侧躺、眯眼的猫改成正面绿底胸像；NB3、GPT 绿底均匀，Seedream 5.5 绿底有渐变。")
    print("拿到以后：python tools/first_frame.py  → input/first_frame.jpg（视频首帧）")

elif args.what == "video":
    DIR = {
        "L": "向画面左边（观众看过去的左边）转动，从正脸一直转到明显的四分之三侧脸，转过约 50 度，眼睛也跟着看向画面左边，像在看左边的什么东西。",
        "R": "向画面右边（观众看过去的右边）转动，从正脸一直转到明显的四分之三侧脸，转过约 50 度，眼睛也跟着看向画面右边，像在看右边的什么东西。",
        "U": "抬起来：下巴往上抬，仰头约 30 度，脸朝向画面正上方，眼睛也往上看，像在看头顶上的什么东西。",
        "D": "低下去：下巴往下收，低头约 30 度，脸朝向画面正下方的地面，眼睛也往下看，像在看脚边的什么东西。",
        "UL": "朝画面左上方转动：一边向画面左边（观众看过去的左边）转约 40 度，一边抬头约 25 度，脸和眼睛都看向画面的左上角，像在看左上方的什么东西。",
        "UR": "朝画面右上方转动：一边向画面右边（观众看过去的右边）转约 40 度，一边抬头约 25 度，脸和眼睛都看向画面的右上角，像在看右上方的什么东西。",
        "DL": "朝画面左下方转动：一边向画面左边（观众看过去的左边）转约 40 度，一边低头约 25 度，脸和眼睛都看向画面的左下角，像在看左下方地上的什么东西。",
        "DR": "朝画面右下方转动：一边向画面右边（观众看过去的右边）转约 40 度，一边低头约 25 度，脸和眼睛都看向画面的右下角，像在看右下方地上的什么东西。",
    }
    PLACE = {"L": "画面左边", "UL": "画面左上方", "U": "画面正上方", "UR": "画面右上方", "R": "画面右边", "DR": "画面右下方", "D": "画面正下方的地面", "DL": "画面左下方"}
    spokes = SPOKES_BY_TIER[args.tier]
    ring = RING if args.tier == "16" else ()
    head = (f"纯绿幕前，{S['who_zh']}。固定机位，镜头完全不动，不推不拉不摇。{S['body_zh']}完全保持不动；只有头部（连同{S['head_extra_zh']}）缓慢、匀速地")
    tail = "转到位以后保持这个姿势一动不动。动作连贯平滑，不眨眼，不张嘴，不晃身体。绿色背景纯色、均匀、没有阴影和光斑，不出现其他物体，不要出现文字。"
    n = len(spokes) + len(ring)
    print(f"# 第 3 步：转头视频（档位 {args.tier}：{len(spokes)} 条辐条" + (f" + {len(ring)} 段外圈" if ring else "") + f"，共 {n} 段）\n")
    print("通用设置：Seedance 2.5 · 4 秒 · 720p · 画幅 3:4（首尾帧两张图要同一画幅）· 每段只生成 1 次，看过检查再决定要不要重抽。")
    print("辐条用首尾帧模式，只给首帧（平台若分「首帧」「首尾帧」两种任务，就选首帧任务）。给可选尾图时用首尾帧任务，提示词换成 `prompts.py ends` 末尾那段。")
    print("声音不用管（只用画面）。下载后按「保存为」的文件名放进 input/video/。\n")
    print(f"花费参考：按 Seedance 2.5 720p 4 秒约 80 积分/段估，共约 {80 * n} 积分（各平台计价不同，以实际为准）。\n")
    k = 0
    for d in spokes:
        k += 1
        print(f"## {k}. 正面 → {PLACE[d]}　保存为 input/video/C_{d}.mp4")
        print(f"- 首帧：input/first_frame.jpg　尾帧：不给（可选：给 input/ends/{d}.jpg，见 `prompts.py ends`）")
        print(f"- 提示词：{head}{DIR[d]}{tail}\n")
    if ring:
        print("## 外圈：先把上面 8 段都生成完、放好，跑 `python tools/end_frames.py` 得到 input/video/end_*.jpg，再用首尾帧模式生成下面这些\n")
        for a, b in ring:
            k += 1
            p = (f"纯绿幕前，{S['who_zh']}。固定机位，镜头完全不动，不推不拉不摇。{S['body_zh']}保持不动；只有头部（连同{S['head_extra_zh']}）在整整 4 秒里缓慢、匀速、连续地转动："
                 f"从第一帧看向{PLACE[a]}，沿着一条弧线平滑地转到最后一帧看向{PLACE[b]}，中途不回到正脸、不停顿、不来回晃，眼睛一直看着转动的方向。"
                 "动作连贯平滑，不眨眼，不张嘴。绿色背景纯色、均匀、没有阴影和光斑，不出现其他物体，不要出现文字。")
            print(f"## {k}. {PLACE[a]} → {PLACE[b]}　保存为 input/video/ring_{a}_{b}.mp4")
            print(f"- 首帧：input/video/end_{a}.jpg　尾帧：input/video/end_{b}.jpg")
            print(f"- 提示词：{p}\n")
    print("全部放好后：python tools/build.py  → 看 web/frames/report.json，没过检查的段会写明原因（方向反了 / 首帧不对 / 头没转 / 底不是绿）。")

elif args.what == "ends":
    TURN = {"L": "turns its head about 45 degrees toward the LEFT edge of the image, into a clear three-quarter view, eyes looking toward the left edge",
            "R": "turns its head about 45 degrees toward the RIGHT edge of the image, into a clear three-quarter view, eyes looking toward the right edge",
            "U": "tilts its head back about 30 degrees so the face looks UP toward the top of the image (we see a little under the chin), eyes looking up",
            "D": "tilts its head down about 30 degrees so the face looks DOWN toward the floor, eyes looking down",
            "UL": "turns its head about 40 degrees toward the LEFT edge and tilts it back about 25 degrees, so the face looks toward the UPPER-LEFT corner, eyes looking upper-left",
            "UR": "turns its head about 40 degrees toward the RIGHT edge and tilts it back about 25 degrees, so the face looks toward the UPPER-RIGHT corner, eyes looking upper-right",
            "DL": "turns its head about 40 degrees toward the LEFT edge and tilts it down about 25 degrees, so the face looks toward the LOWER-LEFT corner, eyes looking lower-left",
            "DR": "turns its head about 40 degrees toward the RIGHT edge and tilts it down about 25 degrees, so the face looks toward the LOWER-RIGHT corner, eyes looking lower-right"}
    print("# 可选：每个方向的尾帧（改图）。输入 input/first_frame.jpg，存 input/ends/<方向>.jpg（去元数据的 JPG、3:4）\n")
    print("实测（12-11）：只有 GPT Image 2.6 能在身体不动的前提下转出约 35° 的头（身体轮廓重合 99.8%）；NB3 只转约 10°（不能当尾帧）；"
          "Seedream 5.5 转得大但整个身体跟着转、挪位（重合 93%），不能当尾帧。所以这一步用 GPT Image 2.6。")
    print("带尾帧补视频的实测（12-11，Seedance 2.5 首尾帧模式 720p 4 秒，往左、往左上各 1 段，对照是只给首帧的同方向两段）：")
    print("- 两头都锁住：视频第 0 帧、最后一帧和给的两张图，轮廓重合都在 99.8% 以上。尾帧转多少，视频就转多少。")
    print("- GPT Image 2.6 的尾帧：身体基本不动（外套和爪子最后一帧对第 0 帧的平均色差，只给首帧 23–26，给尾帧 6–8），转到一半的帧也更清楚。")
    print("- NB3 的尾帧只转约 10°，视频就只转这么多，幅度不到只给首帧时的一半。所以尾帧别用 NB3 出。")
    print("- 要用把首尾帧锁住的首尾帧模式。有的平台只把这两张图当参考（相近但不完全匹配），尾帧会被越过去；主体大小和首帧不一样的尾帧还会把整段带偏。")
    print("- 小代价：最后几帧会比中间清楚；转到尽头那一帧，身体纹理会变一下（尾帧是改图模型整张重画的）。")
    print("- 没测：其余六个方向；外圈直接拿相邻两张尾帧当首尾帧、和辐条同时生成。先拿一个方向试。\n")
    for d, t in TURN.items():
        print(f"## {d}\nEdit this image. Keep everything identical: the same subject ({S['who_en']}), the same accessories, colors, texture, lighting, scale, camera framing "
              f"and the same flat green background. {S['body_en'].capitalize()} and everything below the neck stay exactly in place, pixel-aligned. "
              f"Only the head (with {S['head_extra_en']} attached) rotates: the subject {t}. It must be a real, clearly visible 3D head turn, not a tiny tilt. "
              "No new objects, no text, no extra shadows.\n")
    PLACE_V = {"L": "画面左边（观众看过去的左边）", "R": "画面右边（观众看过去的右边）", "U": "画面正上方", "D": "画面正下方的地面",
               "UL": "画面左上方（观众看过去的左上角）", "UR": "画面右上方（观众看过去的右上角）",
               "DL": "画面左下方（观众看过去的左下角）", "DR": "画面右下方（观众看过去的右下角）"}
    print("# 带尾帧补视频时的提示词（首帧 input/first_frame.jpg，尾帧 input/ends/<方向>.jpg；往左、往左上是 12-11 实跑原文，其余方向只换了方位词）\n")
    for d, where in PLACE_V.items():
        print(f"## {d}　保存为 input/video/C_{d}.mp4\n纯绿幕前，{S['who_zh']}。固定机位，镜头完全不动，不推不拉不摇。{S['body_zh']}保持不动；只有头部（连同{S['head_extra_zh']}）"
              f"在整整 4 秒里缓慢、匀速、连续地转动：从第一帧的正脸，平滑地转到最后一帧看向{where}的姿势，中途不停顿、不来回晃，眼睛一直看着转动的方向。"
              "动作连贯平滑，不眨眼，不张嘴。绿色背景纯色、均匀、没有阴影和光斑，不出现其他物体，不要出现文字。\n")
