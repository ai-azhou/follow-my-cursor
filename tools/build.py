"""把转头视频做成「帧图」，给网页用。

用法（在仓库根目录运行）：
    python tools/build.py              # 读 input/video/ 里的视频 → web/frames/ + web/frames/report.json + check/
    python tools/build.py --tier 2     # 覆盖 kit.json 里的档位
    python tools/build.py --quick      # 每段少挑点帧，先看效果（per_unit 12）

input/video/ 里按文件名认段（方向名：L 左 R 右 U 上 D 下 UL 左上 UR 右上 DL 左下 DR 右下，都是「观众看过去」的方向）：
    C_L.mp4          从正面转到左边（辐条，首帧 = input/first_frame.jpg）
    ring_L_UL.mp4    从「看左」转到「看左上」（外圈，首尾帧 = 两条辐条的末帧）
    bridge_L_UL.mp4  本机补帧补出来的外圈（只路过、不停留）
报告列出档位需要的缺段，过关的段仍然可以构建部分预览。构建失败时保留上一版帧图。

每一段都要过三项自动检查（结果写进 report.json，不过关的段会被跳过并说明原因）：
    1. 底色是不是纯绿（抠像要用）；
    2. 对比前景，核对 first_frame.jpg（辐条）或两条辐条的末帧（外圈）；
    3. 头转的方向对不对（头部区域的光流平均方向和文件名的方向一致）——防止左右传反、模型没转。

做法：
- 进度：相邻帧在头部区域的光流平均位移累加（DIS 光流），减掉片尾静止段的噪声底，归一化到 0–1；
  按进度等距挑帧，所以不管模型先快后慢还是中途停顿，挑出来的帧在角度上都是等距的。
- 抠绿：按这一帧实际的底色反推半透明边缘的前景颜色（不会留绿边、暗边）。
- 清晰度拉平：视频模型的帧一清一糊交替（按 4 帧一组生成），第 0 帧（原图）特别清楚；量每帧细节量、沿帧图平滑后逐帧轻微柔化 / 锐化。
- 帧打包成 frames_N.bin（每个 ≤ 12 MB），graph.json 记每帧的朝向坐标和相邻关系。
"""
import argparse
from contextlib import ExitStack
import json
import math
import pathlib
import re
import sys
import tempfile

import numpy as np
import cv2
from PIL import Image
import sys as _sys, pathlib as _pl
_TOOLS_DIR = str(_pl.Path(__file__).resolve().parent)
if _TOOLS_DIR not in _sys.path: _sys.path.insert(0, _TOOLS_DIR)   # 用 python -I 跑也能找到同目录的 video_spec
from video_spec import MIN_VIDEO_FRAMES, RING, SPOKES_BY_TIER

ROOT = pathlib.Path(__file__).resolve().parents[1]
KIT = json.loads((ROOT / "kit.json").read_text(encoding="utf-8")) if (ROOT / "kit.json").exists() else {}
ap = argparse.ArgumentParser()
ap.add_argument("--quick", action="store_true", help="少挑帧，先看效果")
ap.add_argument("--tier", choices=SPOKES_BY_TIER, default=str(KIT.get("tier", "8")), help="要验收的档位，默认读 kit.json")
ap.add_argument("--video-dir", default=str(ROOT / "input" / "video"))
ap.add_argument("--out", default=str(ROOT / "web" / "frames"))
ap.add_argument("--check", default=str(ROOT / "check"))
ap.add_argument("--first", default=str(ROOT / "input" / "first_frame.jpg"), help="视频首帧（辐条要和它一致）")
args = ap.parse_args()
if args.tier not in SPOKES_BY_TIER:
    ap.error("kit.json 的 tier 应为 2、4、8 或 16")
B = KIT.get("build", {})
PER_UNIT = 12 if args.quick else B.get("per_unit", 32)   # 朝向平面上每走 1 个单位挑几帧（32 ≈ 相邻 1.4°）
OUT_H = B.get("out_height", 800)
HEAD_FRAC = B.get("head_fraction", 0.6)                  # 主体上面多少当「头部」（算光流用）
S2 = math.sqrt(0.5)
NODES = {"C": (0, 0), "L": (-1, 0), "R": (1, 0), "U": (0, 1), "D": (0, -1),
         "UL": (-S2, S2), "UR": (S2, S2), "DL": (-S2, -S2), "DR": (S2, -S2)}
NODES = {k: np.array(v, float) for k, v in NODES.items()}
OUTER_EDGES = {frozenset(pair): f"{pair[0]}_{pair[1]}" for pair in RING}
REQUIRED = [f"C_{d}" for d in SPOKES_BY_TIER[args.tier]]
if args.tier == "16":
    REQUIRED += [f"ring_{a}_{b}" for a, b in RING]
VIDEO_EXTENSIONS = (".mp4", ".mov", ".avi")
THRESHOLDS = dict(aspect_ratio=3 / 4, aspect_ratio_tolerance=0.02, min_video_frames=MIN_VIDEO_FRAMES,
                  green_border_min=0.85, first_frame_diff_max=18, outer_endpoint_diff_max=22,
                  reverse_diff_ratio_max=0.8, direction_cos_min=0.35, head_shift_width_min=0.02)

# ---------- 认段 ----------
def find_segments(vdir, report, conflicts):
    candidates = []
    for ext in VIDEO_EXTENSIONS:
        for p in sorted(vdir.glob(f"*{ext}")):
            m = re.fullmatch(r"C_(L|R|U|D|UL|UR|DL|DR)", p.stem)
            if m:
                candidates.append(dict(id=p.stem, edge=p.stem, kind="spoke", **{"from": "C", "to": m[1]},
                                       file=p, path="line", rest=True))
                continue
            m = re.fullmatch(r"(ring|bridge)_(L|R|U|D|UL|UR|DL|DR)_(L|R|U|D|UL|UR|DL|DR)", p.stem)
            if m:
                kind, a, b = m.groups()
                edge = OUTER_EDGES.get(frozenset((a, b)))
                if edge is None:
                    report.append(dict(id=p.stem, file=p.name, kind=kind, ok=False,
                                       why="非法外圈：两个方向必须相邻"))
                    continue
                candidates.append(dict(id=p.stem, edge=edge, kind=kind, **{"from": a, "to": b},
                                       file=p, path="arc", rest=kind == "ring"))
                continue
            print(f"[跳过] 文件名认不出：{p.name}（辐条叫 C_L.mp4，外圈叫 ring_L_UL.mp4，本机补的叫 bridge_L_UL.mp4）")

    chosen = {}
    for s in sorted(candidates, key=lambda s: s["kind"] == "bridge"):
        kept = chosen.setdefault(s["edge"], s)
        if kept is not s:
            why = "真外圈优先" if kept["kind"] != s["kind"] else "同一方向或外圈边有多个文件"
            conflicts.append(dict(edge=s["edge"], kept=kept["file"].name, skipped=s["file"].name, why=why))
    # 辐条先处理，外圈两头用辐条的末帧。
    return sorted(chosen.values(), key=lambda s: (s["kind"] != "spoke", s["id"]))


def read_frames(path):
    cap = cv2.VideoCapture(str(path))
    fr = []
    try:
        while True:
            ok, f = cap.read()
            if not ok:
                break
            fr.append(f[..., ::-1].copy())   # RGB
    finally:
        cap.release()
    return fr


def green_ratio(rgb):
    """画面四周一圈像素里「绿色占优」的比例。"""
    f = rgb.astype(np.int16); b = np.concatenate([f[:8].reshape(-1, 3), f[-8:].reshape(-1, 3), f[:, :8].reshape(-1, 3), f[:, -8:].reshape(-1, 3)])
    return float(((b[:, 1] - np.maximum(b[:, 0], b[:, 2])) > 40).mean())


def key_green(rgb):
    f = rgb.astype(np.float32) / 255.0
    r, g, b = f[..., 0], f[..., 1], f[..., 2]
    spill = g - np.maximum(r, b)
    a = 1.0 - np.clip((spill - 0.05) / (0.30 - 0.05), 0, 1)
    a = cv2.GaussianBlur(a, (0, 0), 0.8)          # 视频分辨率下抠出的边一格一格的，轻轻糊一下
    a = np.clip((a - 0.16) / 0.84, 0, 1)           # 边缘往里收一点：最外一圈绿底最多，铺浅色底上会成灰绿细线
    m = (a > 0.5).astype(np.uint8)                 # 只留最大的连通块（主体）和贴着它的部分
    n, lab, stats, _ = cv2.connectedComponentsWithStats(m, 8)
    if n > 1:
        big = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        keep = cv2.dilate((lab == big).astype(np.uint8), np.ones((9, 9), np.uint8))
        a = a * keep
    bgm = a < 0.02                                  # 去绿边：按这一帧实际的底色反推半透明边缘的前景颜色
    K = np.median(f[bgm], axis=0) if bgm.sum() > 100 else np.array([0.0, 0.69, 0.25], np.float32)
    aa = np.maximum(a, 0.08)[..., None]
    fg = np.clip((f - (1 - aa) * K) / aa, 0, 1)
    w = np.clip((0.98 - a) / 0.5, 0, 1)[..., None]
    f2 = f * (1 - w) + fg * w
    r2, g2, b2 = f2[..., 0], f2[..., 1], f2[..., 2]
    g2 = np.minimum(g2, np.maximum(r2, b2) + 0.02)
    return (np.clip(np.stack([r2, g2, b2], -1), 0, 1) * 255).astype(np.uint8), (np.clip(a, 0, 1) * 255).astype(np.uint8)


def flow_stats(frames, alphas, has_hold=True):
    """头部区域：每帧光流的平均位移（累加成 0–1 进度）和整段平均方向。"""
    H, W = frames[0].shape[:2]
    s = 360 / W
    small = [cv2.cvtColor(cv2.resize(f, None, fx=s, fy=s, interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2GRAY) for f in frames]
    a0 = cv2.resize(alphas[0], None, fx=s, fy=s) > 128
    ys, xs = np.where(a0)
    top, bot = ys.min(), ys.max()
    head = np.zeros_like(a0); head[top: top + int((bot - top) * HEAD_FRAC)] = True
    dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    mags, vec = [0.0], np.zeros(2)
    for i in range(1, len(small)):
        fl = dis.calc(small[i - 1], small[i], None)
        a = (cv2.resize(alphas[i], None, fx=s, fy=s) > 128) & head
        if a.any():
            mags.append(float(np.linalg.norm(fl, axis=2)[a].mean())); vec += fl[a].mean(axis=0)
        else:
            mags.append(0.0)
    mags = np.array(mags)
    mags = np.convolve(np.pad(mags, (2, 1), mode="edge"), np.ones(4) / 4, mode="valid")[:len(mags)]   # 4 帧一组的细小跳动
    tail = mags[-max(4, len(mags) // 8):]
    floor = float(np.median(tail)) * 0.9 if has_hold else 0.0
    cum = np.cumsum(np.clip(mags - floor, 0, None))
    p = cum / max(cum[-1], 1e-6)
    return p, mags, vec / max(len(small) - 1, 1) * (W / 360)


def pose_at(seg, p):
    a, b = NODES[seg["from"]], NODES[seg["to"]]
    if seg["path"] == "arc":
        ta, tb = math.atan2(a[1], a[0]), math.atan2(b[1], b[0])
        d = (tb - ta + math.pi) % (2 * math.pi) - math.pi
        return [math.cos(ta + d * p), math.sin(ta + d * p)]
    return list(a + (b - a) * p)


def seg_len(seg):
    a, b = NODES[seg["from"]], NODES[seg["to"]]
    if seg["path"] == "arc":
        ta, tb = math.atan2(a[1], a[0]), math.atan2(b[1], b[0])
        return abs((tb - ta + math.pi) % (2 * math.pi) - math.pi)
    return float(np.linalg.norm(b - a))


def comparison_frame(rgb, alpha):
    size = (96, 128)
    small = cv2.resize(rgb, size, interpolation=cv2.INTER_AREA).astype(np.float32)
    mask = cv2.resize(alpha, size, interpolation=cv2.INTER_AREA) > 127.5
    return small, mask


def foreground_diff(x, y):
    """两帧前景并集内的平均色差，0–255。"""
    mask = x[1] | y[1]
    return float(np.abs(x[0][mask] - y[0][mask]).mean()) if mask.any() else 255.0


class RejectedSegment(Exception):
    pass


def check_endpoints(seg, rec, first, last, first_ref, end_frames):
    if seg["kind"] == "spoke":
        diff = foreground_diff(first, first_ref)
        rec["first_frame_diff"] = round(diff, 1)
        if diff > THRESHOLDS["first_frame_diff_max"]:
            raise RejectedSegment(f"第一帧和 input/first_frame.jpg 差太多（{diff:.0f}/255），可能传错了首帧")
        return

    a, b = seg["from"], seg["to"]
    for end in (a, b):
        if end not in end_frames:
            raise RejectedSegment(f"缺少合格的 C_{end}，外圈两头的辐条要先通过检查")
    start_diff = foreground_diff(first, end_frames[a])
    end_diff = foreground_diff(last, end_frames[b])
    forward = (start_diff + end_diff) / 2
    reverse = (foreground_diff(first, end_frames[b]) + foreground_diff(last, end_frames[a])) / 2
    rec.update({f"{a}_diff": round(start_diff, 1), f"{b}_diff": round(end_diff, 1),
                "forward_diff": round(forward, 1), "reverse_diff": round(reverse, 1)})
    if forward > 0 and reverse <= forward * THRESHOLDS["reverse_diff_ratio_max"]:
        raise RejectedSegment("首尾帧传反了（反向配对的色差明显更小）")
    for position, end, diff in (("第一", a, start_diff), ("最后一", b, end_diff)):
        if diff > THRESHOLDS["outer_endpoint_diff_max"]:
            raise RejectedSegment(f"{position}帧和 C_{end} 的末帧对不上（{diff:.0f}/255）")


# ---------- 读入、检查、抠绿、算进度、挑帧 ----------
def pick_segment(seg, rec, base_size, first_ref, end_frames):
    if seg["kind"] == "spoke" and first_ref is None:
        raise RejectedSegment("缺 input/first_frame.jpg，先跑 first_frame.py")
    fr = read_frames(seg["file"])
    rec["frames"] = len(fr)
    if len(fr) < MIN_VIDEO_FRAMES:
        raise RejectedSegment("视频读不出来或太短")

    h, w = fr[0].shape[:2]
    rec["input_size"] = [w, h]
    expected, tolerance = THRESHOLDS["aspect_ratio"], THRESHOLDS["aspect_ratio_tolerance"]
    if not expected * (1 - tolerance) <= w / h <= expected * (1 + tolerance):
        raise RejectedSegment(f"画幅 {w}×{h} 不符合 3:4（容差 2%）")
    work_size = base_size or (w, h)
    rec["working_size"] = list(work_size)
    if work_size != (w, h):
        method = cv2.INTER_AREA if w * h > math.prod(work_size) else cv2.INTER_LINEAR
        fr = [cv2.resize(frame, work_size, interpolation=method) for frame in fr]

    g = green_ratio(fr[0])
    rec["green_border"] = round(g, 3)
    if g < THRESHOLDS["green_border_min"]:
        raise RejectedSegment(f"首帧四周只有 {g:.0%} 是绿底，抠不了（要纯绿底首帧）")
    first_key, last_key = key_green(fr[0]), key_green(fr[-1])
    first = comparison_frame(fr[0], first_key[1])
    last = comparison_frame(fr[-1], last_key[1])
    check_endpoints(seg, rec, first, last, first_ref, end_frames)
    keyed = [first_key, *(key_green(f) for f in fr[1:-1]), last_key]
    rgbs = [k[0] for k in keyed]; alps = [k[1] for k in keyed]
    p, mags, vec = flow_stats(fr, alps, has_hold=seg["rest"])
    # 方向核对：头部光流的平均方向（图像坐标 y 向下，换成朝向平面 y 向上）和文件名的方向比
    want = NODES[seg["to"]] - NODES[seg["from"]]
    got = np.array([vec[0], -vec[1]])
    cos = float(got @ want / (np.linalg.norm(got) * np.linalg.norm(want) + 1e-9))
    move_px = float(np.linalg.norm(vec) * (len(fr) - 1))
    rec.update(direction_cos=round(cos, 2), head_shift_px=round(move_px, 1), motion_peak=round(float(mags.max()), 3))
    if seg["kind"] != "bridge" and move_px < THRESHOLDS["head_shift_width_min"] * work_size[0]:
        raise RejectedSegment(f"头几乎没动（累计约 {move_px:.0f} 像素），模型可能没转头，重新生成这段")
    if seg["kind"] == "spoke" and cos < THRESHOLDS["direction_cos_min"]:
        raise RejectedSegment(f"头转的方向和文件名不一致（一致度 {cos:.2f}），检查是不是左右 / 上下传反了")
    still_from = int(np.argmax(p > 0.98)); rec["motion_ends_at"] = round(still_from / max(len(fr) - 1, 1), 2)
    if seg["kind"] == "spoke" and rec["motion_ends_at"] > 0.95:
        rec["warn"] = "转到最后一帧还在动（没停住），末帧可能是动态模糊的；外圈拿它当首尾帧会差一点"
    n = max(3, int(round(seg_len(seg) * PER_UNIT)) + 1)
    idx = [int(np.argmin(np.abs(p - k / (n - 1)))) for k in range(n)]
    idx[0] = 0; idx[-1] = len(fr) - 1
    clean = [idx[0]]
    for i in idx[1:]:
        if i > clean[-1]: clean.append(i)
    if clean[-1] != len(fr) - 1: clean.append(len(fr) - 1)
    return [(rgbs[i], alps[i], pose_at(seg, float(p[i])), i) for i in clean], work_size, last


def inspect_segments(summary):
    report = summary["segments"]
    segs = find_segments(pathlib.Path(args.video_dir), report, summary["conflicts"])
    if not any(s["kind"] == "spoke" for s in segs):
        raise RuntimeError("input/video/ 里没有辐条视频（C_L.mp4 这种）。先按 AGENTS.md 第 3 步生成。")

    first_ref = None
    ff = pathlib.Path(args.first)
    if ff.is_file():
        with Image.open(ff) as im:
            rgb = np.asarray(im.convert("RGB"))
        first_ref = comparison_frame(rgb, key_green(rgb)[1])

    picked, used = [], []
    end_frames = {}
    base_size = None
    for seg in segs:
        rec = dict(id=seg["id"], file=seg["file"].name, kind=seg["kind"])
        report.append(rec)
        try:
            selected, work_size, last = pick_segment(seg, rec, base_size, first_ref, end_frames)
        except RejectedSegment as e:
            rec.update(ok=False, why=str(e))
        else:
            picked.append(selected)
            used.append(seg)
            if seg["kind"] == "spoke":
                base_size = work_size
                end_frames[seg["to"]] = last
            rec.update(ok=True, picked=len(selected))
        print(rec, flush=True)

    coverage = summary["coverage"]
    coverage["spokes"] = [s["to"] for s in used if s["kind"] == "spoke"]
    coverage["rings"] = [s["id"] for s in used if s["kind"] == "ring"]
    coverage["bridges"] = [s["id"] for s in used if s["kind"] == "bridge"]
    available = {s["id"] if s["kind"] == "spoke" else f"{s['kind']}_{s['edge']}" for s in used}
    summary["missing"] = [name for name in REQUIRED if name not in available]
    if not used:
        raise RuntimeError("没有一段过检查")
    return used, picked

def build_preview(out, ck, summary):
    used, picked = inspect_segments(summary)

    # ---------- 统一裁切 ----------
    H0, W0 = picked[0][0][1].shape
    union = None
    for seg in picked:
        for _, a, _, _ in seg:
            ys, xs = np.where(a > 30)
            if not len(xs): continue
            bb = np.array([xs.min(), ys.min(), xs.max(), ys.max()])
            union = bb if union is None else np.array([min(union[0], bb[0]), min(union[1], bb[1]), max(union[2], bb[2]), max(union[3], bb[3])])
    mx = int((union[2] - union[0]) * 0.04); my = int((union[3] - union[1]) * 0.03)
    x0, y0 = max(0, union[0] - mx), max(0, union[1] - my)
    x1, y1 = min(W0, union[2] + mx), min(H0, union[3] + my)
    scale = min(1.0, OUT_H / (y1 - y0)) if OUT_H else 1.0
    ow, oh = int(round((x1 - x0) * scale)), int(round((y1 - y0) * scale))

    frames, poses, adj, node_idx, rest, imgs = [], [], [], {}, [], []
    def add_frame(rgb, a, pose, can_rest=True):
        im = Image.fromarray(np.dstack([rgb, a])[y0:y1, x0:x1], "RGBA")
        if (ow, oh) != im.size: im = im.resize((ow, oh), Image.Resampling.LANCZOS)
        imgs.append(im); frames.append(f"f{len(frames):03d}.webp")
        poses.append([round(pose[0], 4), round(pose[1], 4)]); adj.append([]); rest.append(1 if can_rest else 0)
        return len(frames) - 1

    def link(i, j):
        if j not in adj[i]: adj[i].append(j)
        if i not in adj[j]: adj[j].append(i)

    seg_frames = []
    for seg, pk in zip(used, picked):
        ids = []
        for k, (rgb, a, pose, src_i) in enumerate(pk):
            if k == 0 and seg["from"] in node_idx: ids.append(node_idx[seg["from"]]); continue
            if k == len(pk) - 1 and seg["to"] in node_idx: ids.append(node_idx[seg["to"]]); continue
            fid = add_frame(rgb, a, pose, can_rest=seg["rest"] or k in (0, len(pk) - 1))
            if k == 0: node_idx[seg["from"]] = fid
            if k == len(pk) - 1: node_idx[seg["to"]] = fid
            ids.append(fid)
        for i, j in zip(ids, ids[1:]): link(i, j)
        seg_frames.append(dict(id=seg["id"], frames=ids))

    # ---------- 清晰度拉平 ----------
    def detail(arr, m):
        L = arr[..., :3].astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)
        return float(np.abs(L - cv2.GaussianBlur(L, (0, 0), 1.2))[m].mean())
    def adjust(arr, amt):   # amt>0 锐化，amt<0 柔化
        rgb = arr[..., :3].astype(np.float32)
        if amt > 0: o = rgb + amt * (rgb - cv2.GaussianBlur(rgb, (0, 0), 1.2))
        elif amt < 0:
            w = -amt; b1 = cv2.GaussianBlur(rgb, (0, 0), 1.0)
            o = (1 - w) * rgb + w * b1 if w <= 1 else cv2.GaussianBlur(rgb, (0, 0), 1.0 + (w - 1) * 1.5)
        else: return arr
        return np.dstack([np.clip(np.rint(o), 0, 255).astype(np.uint8), arr[..., 3]])
    eq = {}
    if B.get("equalize", True) and len(imgs) > 3:
        arrs = [np.asarray(im) for im in imgs]
        masks = [cv2.erode((a[..., 3] > 230).astype(np.uint8), np.ones((9, 9), np.uint8)) > 0 for a in arrs]
        D = np.array([detail(a, m) if m.any() else 0 for a, m in zip(arrs, masks)]); raw = D.copy()
        c = node_idx.get("C")
        if c is not None and adj[c]: D[c] = np.mean([D[j] for j in adj[c]])
        T = D.copy()
        for _ in range(12):
            T = np.array([(T[i] * 2 + sum(T[j] for j in adj[i])) / (2 + len(adj[i])) for i in range(len(T))])
        for i, (a, m) in enumerate(zip(arrs, masks)):
            if not m.any(): continue
            lo, hi = (-1.6, 0.0) if raw[i] > T[i] else (0.0, 2.0)
            for _ in range(14):
                mid = (lo + hi) / 2
                if detail(adjust(a, mid), m) > T[i]: hi = mid
                else: lo = mid
            imgs[i] = Image.fromarray(adjust(a, (lo + hi) / 2), "RGBA")
        after = np.array([detail(np.asarray(im), m) if m.any() else 0 for im, m in zip(imgs, masks)])
        def wiggle(v):
            r = []
            for sf in seg_frames:
                f = sf["frames"]; r += [abs(v[a] - v[b]) / max(v[a], v[b], 1e-6) for a, b in zip(f, f[1:])]
            return round(float(np.mean(r)), 3), round(float(np.max(r)), 3)
        eq = dict(before=wiggle(raw), after=wiggle(after))
        print("清晰度拉平：相邻帧跳动 平均/最大", eq["before"], "→", eq["after"])

    # ---------- 存帧、打包 ----------
    pack, off, part, bins = [], 0, 0, ["frames_0.bin"]
    fb = open(out / bins[0], "wb")
    try:
        for name, im in zip(frames, imgs):
            tmp = out / name; im.save(tmp, quality=B.get("quality", 78), method=5)
            data = tmp.read_bytes(); tmp.unlink()
            if off and off + len(data) > 12 * 1024 * 1024:
                fb.close(); part += 1; off = 0; bins.append(f"frames_{part}.bin"); fb = open(out / bins[-1], "wb")
            fb.write(data); pack.append([part, off, len(data)]); off += len(data)
    finally:
        fb.close()

    # 头在帧里的大概位置（正面那帧的主体上部），网页拿它当「看过来」的中心
    c_img = np.asarray(imgs[node_idx.get("C", 0)])[..., 3]
    ys, xs = np.where(c_img > 128)
    top, bot = ys.min(), ys.max()
    band = c_img[top: top + int((bot - top) * 0.35)] > 128
    hx = float(np.where(band)[1].mean()) / ow if band.any() else 0.5
    head = KIT.get("head") or {"u": round(hx, 3), "v": round((top + (bot - top) * 0.22) / oh, 3)}
    ext = np.array([p for p in poses])
    tier = ("16" if sum(s["kind"] == "ring" for s in used) >= 8 else
            "8+" if sum(s["kind"] == "spoke" for s in used) >= 8 else
            "yaw" if {s["to"] for s in used if s["kind"] == "spoke"} <= {"L", "R"} else "partial")
    g = dict(size=[ow, oh], pack=pack, bins=bins, rest=rest, frames=frames, pose=poses, adj=adj, nodes=node_idx,
             segments=seg_frames, head=head, tier=tier, yaw_only=bool(np.abs(ext[:, 1]).max() < 0.05))
    write_json(out / "graph.json", g, indent=None)
    total_mb = sum((out / b).stat().st_size for b in bins) / 1e6

    # ---------- 检查图：每段挑出的帧排成一行（绿底） ----------
    th = 200
    for sf in seg_frames:
        ims = [imgs[i] for i in sf["frames"]]
        step = max(1, len(ims) // 16); ims = ims[::step] + ([ims[-1]] if (len(ims) - 1) % step else [])
        tw = int(th * ow / oh)
        row = Image.new("RGB", (tw * len(ims), th), (0, 140, 60))
        for k, im in enumerate(ims):
            t = im.resize((tw, th)); bg = Image.new("RGBA", t.size, (0, 140, 60, 255)); bg.alpha_composite(t)
            row.paste(bg.convert("RGB"), (k * tw, 0))
        row.save(ck / f"段_{sf['id']}.jpg", quality=85)

    summary.update(ok=not summary["missing"] and all(r["ok"] for r in summary["segments"]),
                   preview_published=True, tier=tier, frames=len(frames), size=[ow, oh],
                   megabytes=round(total_mb, 1), head=head, sharpness_wiggle=eq)
    write_json(out / "report.json", summary)


def write_json(path, payload, indent=1):
    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=indent)


def replace_outputs(replacements):
    """用同盘临时文件替换产物。任一步失败，按相反顺序恢复旧文件。"""
    touched = []
    try:
        for staged, target in replacements:
            backup = staged.with_name(f".{staged.name}.previous")
            if target.exists() or target.is_symlink():
                if target.is_dir() != staged.is_dir():
                    raise OSError(f"无法替换 {target}：文件和目录类型不同")
                target.replace(backup)
            touched.append((staged, target, backup))
            staged.replace(target)
    except BaseException:
        for staged, target, backup in reversed(touched):
            if not staged.exists():
                target.replace(staged)
            if backup.exists() or backup.is_symlink():
                backup.replace(target)
        raise


def save_failure(target, workspace, summary, error):
    summary.update(ok=False, preview_published=False,
                   previous_preview_preserved=(target / "graph.json").is_file(),
                   error=str(error) or type(error).__name__)
    failed = target.with_name(f"{target.name}.failed.json")
    draft = workspace / "failed-report.json"
    write_json(draft, summary)
    draft.replace(failed)
    target.mkdir(parents=True, exist_ok=True)
    write_json(draft, summary)
    draft.replace(target / "report.json")
    print(f"构建失败：{summary['error']}。见 {target / 'report.json'} 和 {failed}", file=sys.stderr)


def main():
    target, check_target = pathlib.Path(args.out).resolve(), pathlib.Path(args.check).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    summary = dict(ok=False, preview_published=False, requested_tier=args.tier, missing=list(REQUIRED),
                   coverage=dict(spokes=[], rings=[], bridges=[]), conflicts=[], segments=[],
                   thresholds=THRESHOLDS)
    with ExitStack() as temp:
        workspace = pathlib.Path(temp.enter_context(tempfile.TemporaryDirectory(dir=target.parent, prefix=f".{target.name}-")))
        out = workspace / "preview"
        out.mkdir()
        try:
            checks_inside = check_target.is_relative_to(target)
            if checks_inside:
                ck = out / check_target.relative_to(target)
                ck.mkdir(parents=True, exist_ok=True)
            else:
                check_target.parent.mkdir(parents=True, exist_ok=True)
                ck = pathlib.Path(temp.enter_context(tempfile.TemporaryDirectory(dir=check_target.parent, prefix=f".{check_target.name}-")))
            build_preview(out, ck, summary)
            replacements = []
            if not checks_inside:
                check_target.mkdir(parents=True, exist_ok=True)
                replacements.extend((p, check_target / p.name) for p in sorted(ck.glob("段_*.jpg")))
            replacements.append((out, target))
            replace_outputs(replacements)
        except (Exception, KeyboardInterrupt) as e:
            save_failure(target, workspace, summary, e)
            return 1

    w, h = summary["size"]
    print(f"\n帧 {summary['frames']} 张 {w}×{h}，{summary['megabytes']:.1f} MB，档位 {summary['tier']}")
    if summary["missing"]:
        print("未齐的必需段：", "、".join(summary["missing"]))
    if summary["conflicts"]:
        print(f"跳过了 {len(summary['conflicts'])} 个冲突文件，见 report.json")
    bad = [r for r in summary["segments"] if not r["ok"]]
    if bad:
        print("没过检查的段（已跳过）：")
        for r in bad:
            print(" -", r["id"], r["why"])
    print(f"检查图在 {check_target}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
