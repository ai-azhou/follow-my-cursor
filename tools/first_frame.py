"""第 2 步：把正面主图做成视频首帧。
用法：python tools/first_frame.py [input/front.png]
- 输入可以是透明底 PNG，也可以是纯绿底的图（会先抠掉绿）。
- 输出 input/first_frame.jpg：纯绿底（#00B140）、3:4、1080×1440，左右留足转头的空间，去掉元数据（有的平台读不到带元数据 PNG 的尺寸）。
- 检查：主体占画面高度 55–85%、头顶离上边 ≥ 6%，不满足会提示；左右留白只记录（side_margin），不拦。
"""
import sys, json, pathlib
import numpy as np
from PIL import Image
ROOT = pathlib.Path(__file__).resolve().parents[1]
GREEN = (0, 177, 64)
src = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "input" / "front.png"
if not src.exists(): sys.exit(f"没有 {src}：先按 AGENTS.md 第 1 步出正面主图")
im = Image.open(src).convert("RGBA")
a = np.asarray(im)[..., 3]
if a.min() > 250:   # 不透明：按绿幕抠
    f = np.asarray(im.convert("RGB")).astype(np.float32) / 255
    spill = f[..., 1] - np.maximum(f[..., 0], f[..., 2])
    if (spill[:8] > 0.15).mean() < 0.8: sys.exit("正面主图既不是透明底也不是纯绿底，重出一张（提示词：python3 tools/prompts.py front）")
    a = ((1 - np.clip((spill - 0.05) / 0.25, 0, 1)) * 255).astype(np.uint8)
    rgb = f.copy(); rgb[..., 1] = np.minimum(rgb[..., 1], np.maximum(rgb[..., 0], rgb[..., 2]) + 0.02)
    im = Image.fromarray(np.dstack([(rgb * 255).astype(np.uint8), a]), "RGBA")
ys, xs = np.where(a > 20)
x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
w, h = x1 - x0, y1 - y0
cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
H = h * 1.22; W = max(w * 1.5, H * 3 / 4); H = W * 4 / 3          # 左右留足转头的空间
box = [int(round(cx - W / 2)), int(round(cy - H / 2 - h * 0.02))]; box += [box[0] + int(round(W)), box[1] + int(round(H))]
bg = Image.new("RGBA", im.size, GREEN + (255,)); bg.alpha_composite(im)
canvas = Image.new("RGB", (box[2] - box[0], box[3] - box[1]), GREEN)
canvas.paste(bg.convert("RGB").crop((max(box[0], 0), max(box[1], 0), min(box[2], im.width), min(box[3], im.height))), (max(-box[0], 0), max(-box[1], 0)))
out = canvas.resize((1080, 1440), Image.Resampling.LANCZOS)
dst = ROOT / "input" / "first_frame.jpg"; out.save(dst, quality=95)
s = 1440 / (box[3] - box[1])
info = dict(out=str(dst), subject_height=round(h * s / 1440, 2), top_margin=round((y0 - box[1]) * s / 1440, 3), side_margin=round(min(x0 - box[0], box[2] - x1) * s / 1080, 3))
print(json.dumps(info, ensure_ascii=False))
if not (0.55 <= info["subject_height"] <= 0.85): print("⚠ 主体太小或太大")
if info["top_margin"] < 0.06: print("⚠ 头顶太贴上边：抬头时会出画")
