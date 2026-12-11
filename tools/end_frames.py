"""第 4 步（只有要做外圈时才用）：把每条辐条视频的最后一帧存成图，当外圈视频的首尾帧。
用法：python tools/end_frames.py        → input/video/end_L.jpg、end_UL.jpg ……
存成去元数据的 JPG（有的平台读不到 PNG / 带元数据图片的尺寸，会报「拿不到图片尺寸」）。
"""
import pathlib, re, sys
import cv2
ROOT = pathlib.Path(__file__).resolve().parents[1]
V = ROOT / "input" / "video"
n, missing = 0, []
for p in sorted(V.glob("C_*.mp4")):
    m = re.fullmatch(r"C_(L|R|U|D|UL|UR|DL|DR)", p.stem)
    if not m: continue
    cap = cv2.VideoCapture(str(p)); last = None
    while True:
        ok, f = cap.read()
        if not ok: break
        last = f
    out = V / f"end_{m[1]}.jpg"
    if last is None: print("读不出", p.name); missing.append(m[1]); continue
    ok, buf = cv2.imencode(".jpg", last, [cv2.IMWRITE_JPEG_QUALITY, 95])
    try:
        if not ok or out.is_dir(): raise OSError("写不进去" + ("（同名的是个文件夹）" if out.is_dir() else ""))
        out.write_bytes(buf.tobytes())
    except OSError as e:
        print("✗", out.name, e); missing.append(m[1]); continue
    n += 1; print("→", out.name)
print(f"共 {n} 张")
if missing:
    print("没导出的方向：", " ".join(missing)); sys.exit(1)
