"""可选：本机「补帧」补外圈 —— 8 段辐条做完以后，不再生成 8 段外圈视频，用补帧算法在相邻两个方向的末帧之间补出过渡。
用法：python tools/bridge.py [--frames 24]
  → input/video/bridge_L_UL.mp4 … 共 8 段（build.py 会自动认，标成「只路过」：鼠标在动时可以经过，停下时头会落到干净的视频帧上）

补帧用 RIFE v4.26：要装 torch（pip install torch），并把权重 flownet.pkl 放到 tools/rife/（见 rife_model.py 开头）。
不提供「普通光流」的后备：12-11 实测普通光流（OpenCV DIS 双向 + 混合）补 45° 转头，中间帧脸是化开的、两套眼睛，不能用；RIFE 中间帧基本干净。
为什么只能路过：两个方向相差约 45°，补帧算法只会「挪像素」不会「转立体」，中间帧耳朵、鼻子会有半透明重影；快速经过时看不出，停住就看得出。
要停在外圈任意角度也干净，就照 prompts.py video --tier 16 生成真的外圈视频（ring_*.mp4），有 ring 的方向会优先用 ring。
"""
import sys, pathlib, argparse, subprocess, tempfile
import numpy as np
import cv2
import sys as _sys, pathlib as _pl
_TOOLS_DIR = str(_pl.Path(__file__).resolve().parent)
if _TOOLS_DIR not in _sys.path: _sys.path.insert(0, _TOOLS_DIR)   # 用 python -I 跑也能找到同目录的 video_spec
from video_spec import MIN_VIDEO_FRAMES, RING

ROOT = pathlib.Path(__file__).resolve().parents[1]
V = ROOT / "input" / "video"
ap = argparse.ArgumentParser(); ap.add_argument("--frames", type=int, default=24)
args = ap.parse_args()
if args.frames < MIN_VIDEO_FRAMES:
    ap.error(f"--frames 至少为 {MIN_VIDEO_FRAMES}")

def last_frame(p):
    cap = cv2.VideoCapture(str(p)); last = None
    try:
        while True:
            ok, f = cap.read()
            if not ok: break
            last = f
    finally:
        cap.release()
    return last


def can_decode(path, count):
    cap = cv2.VideoCapture(str(path))
    try:
        for _ in range(count):
            if not cap.read()[0]:
                return False
        return True
    finally:
        cap.release()


def write_bridge(out, frames):
    h, w = frames[0].shape[:2]
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".bridge-") as work:
        mp4 = pathlib.Path(work) / out.name
        avi = mp4.with_suffix(".avi")
        writer = cv2.VideoWriter(str(avi), cv2.VideoWriter_fourcc(*"MJPG"), 24, (w, h))
        try:
            if not writer.isOpened():
                raise OSError("无法打开 AVI 视频写入器")
            for frame in frames:
                writer.write(np.clip(frame, 0, 255).astype(np.uint8))
        finally:
            writer.release()

        fallback = None
        try:
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(avi), "-c:v", "libx264",
                            "-crf", "12", "-pix_fmt", "yuv444p", str(mp4)], check=True)
        except FileNotFoundError:
            fallback = "没有 FFmpeg"
        except subprocess.CalledProcessError:
            fallback = "FFmpeg 转码失败"
        else:
            if not can_decode(mp4, len(frames)):
                fallback = "MP4 无法完整解码"

        if fallback is None:
            mp4.replace(out)
            return out
        if not can_decode(avi, len(frames)):
            raise OSError("AVI 无法完整解码")
        out = out.with_suffix(".avi")
        avi.replace(out)
        print(f"  （{fallback}，已存为 .avi，build.py 能直接读）")
        return out


try:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    from rife_model import Interp
    I = Interp()
except Exception as e:
    sys.exit(f"RIFE 用不了（{type(e).__name__}: {e}）。要么装 torch 并放好 tools/rife/flownet.pkl，要么不补外圈（8 段直接 build），要么生成真的外圈（prompts.py video --tier 16）。")
interp = lambda a, b, t: I(a, b, t)

n = 0
failures = 0
for a, b in RING:
    pa, pb = V / f"C_{a}.mp4", V / f"C_{b}.mp4"
    if not (pa.exists() and pb.exists()): continue
    if (V / f"ring_{a}_{b}.mp4").exists(): print(f"跳过 {a}→{b}：已有生成的外圈"); continue
    A, Bf = last_frame(pa), last_frame(pb)
    if A is None or Bf is None or A.shape != Bf.shape: print(f"跳过 {a}→{b}：末帧读不出或尺寸不一样"); continue
    ts = np.linspace(0, 1, args.frames)
    frames = [A.astype(np.float32)] + [interp(A, Bf, float(t)) for t in ts[1:-1]] + [Bf.astype(np.float32)]
    try:
        out = write_bridge(V / f"bridge_{a}_{b}.mp4", frames)
    except (OSError, cv2.error) as e:
        failures += 1
        print(f"补帧失败 {a}→{b}：{e}")
        continue
    n += 1
    print("→", out.name)
print(f"补了 {n} 段。接着跑 python tools/build.py")
if failures:
    sys.exit(1)
