"""RIFE v4.26 推理（网络结构照 Practical-RIFE，MIT 许可；只留推理部分）。tools/bridge.py 会用到，不用直接跑。
权重：Practical-RIFE 发布的 v4.26 的 flownet.pkl，放到 tools/rife/flownet.pkl（或用环境变量 RIFE_WEIGHTS 指定路径）。
用法：from rife_model import Interp; I = Interp(); mid = I(a, b, 0.4)   # a、b：BGR，同尺寸 → BGR float32"""
import os, pathlib
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

WEIGHTS = pathlib.Path(os.environ.get("RIFE_WEIGHTS") or pathlib.Path(__file__).resolve().parent / "rife" / "flownet.pkl")
DEV = torch.device("mps" if torch.backends.mps.is_available() else "cpu")

_grid = {}


def warp(x, flow):
    k = (str(flow.device), str(flow.size()))
    if k not in _grid:
        h = torch.linspace(-1.0, 1.0, flow.shape[3], device=flow.device).view(1, 1, 1, flow.shape[3]).expand(flow.shape[0], -1, flow.shape[2], -1)
        v = torch.linspace(-1.0, 1.0, flow.shape[2], device=flow.device).view(1, 1, flow.shape[2], 1).expand(flow.shape[0], -1, -1, flow.shape[3])
        _grid[k] = torch.cat([h, v], 1)
    flow = torch.cat([flow[:, 0:1] / ((x.shape[3] - 1.0) / 2.0), flow[:, 1:2] / ((x.shape[2] - 1.0) / 2.0)], 1)
    g = (_grid[k] + flow).permute(0, 2, 3, 1)
    return F.grid_sample(input=x, grid=g, mode="bilinear", padding_mode="border", align_corners=True)


def conv(i, o, k=3, s=1, p=1, d=1):
    return nn.Sequential(nn.Conv2d(i, o, kernel_size=k, stride=s, padding=p, dilation=d, bias=True), nn.LeakyReLU(0.2, True))


class Head(nn.Module):
    def __init__(self):
        super().__init__()
        self.cnn0 = nn.Conv2d(3, 16, 3, 2, 1); self.cnn1 = nn.Conv2d(16, 16, 3, 1, 1); self.cnn2 = nn.Conv2d(16, 16, 3, 1, 1)
        self.cnn3 = nn.ConvTranspose2d(16, 4, 4, 2, 1); self.relu = nn.LeakyReLU(0.2, True)

    def forward(self, x):
        x = self.relu(self.cnn0(x)); x = self.relu(self.cnn1(x)); x = self.relu(self.cnn2(x)); return self.cnn3(x)


class ResConv(nn.Module):
    def __init__(self, c, dilation=1):
        super().__init__()
        self.conv = nn.Conv2d(c, c, 3, 1, dilation, dilation=dilation, groups=1)
        self.beta = nn.Parameter(torch.ones((1, c, 1, 1)), requires_grad=True); self.relu = nn.LeakyReLU(0.2, True)

    def forward(self, x):
        return self.relu(self.conv(x) * self.beta + x)


class IFBlock(nn.Module):
    def __init__(self, in_planes, c=64):
        super().__init__()
        self.conv0 = nn.Sequential(conv(in_planes, c // 2, 3, 2, 1), conv(c // 2, c, 3, 2, 1))
        self.convblock = nn.Sequential(*[ResConv(c) for _ in range(8)])
        self.lastconv = nn.Sequential(nn.ConvTranspose2d(c, 4 * 13, 4, 2, 1), nn.PixelShuffle(2))

    def forward(self, x, flow=None, scale=1):
        x = F.interpolate(x, scale_factor=1. / scale, mode="bilinear", align_corners=False)
        if flow is not None:
            flow = F.interpolate(flow, scale_factor=1. / scale, mode="bilinear", align_corners=False) * 1. / scale
            x = torch.cat((x, flow), 1)
        feat = self.convblock(self.conv0(x))
        tmp = F.interpolate(self.lastconv(feat), scale_factor=scale, mode="bilinear", align_corners=False)
        return tmp[:, :4] * scale, tmp[:, 4:5], tmp[:, 5:]


class IFNet(nn.Module):
    def __init__(self):
        super().__init__()
        self.block0 = IFBlock(7 + 8, c=192); self.block1 = IFBlock(8 + 4 + 8 + 8, c=128); self.block2 = IFBlock(8 + 4 + 8 + 8, c=96)
        self.block3 = IFBlock(8 + 4 + 8 + 8, c=64); self.block4 = IFBlock(8 + 4 + 8 + 8, c=32); self.encode = Head()

    def forward(self, img0, img1, timestep, scale_list):
        timestep = (img0[:, :1].clone() * 0 + 1) * timestep
        f0 = self.encode(img0); f1 = self.encode(img1)
        w0, w1 = img0, img1; flow = mask = feat = None
        for i, blk in enumerate((self.block0, self.block1, self.block2, self.block3, self.block4)):
            if flow is None:
                flow, mask, feat = blk(torch.cat((img0, img1, f0, f1, timestep), 1), None, scale=scale_list[i])
            else:
                wf0 = warp(f0, flow[:, :2]); wf1 = warp(f1, flow[:, 2:4])
                fd, mask, feat = blk(torch.cat((w0, w1, wf0, wf1, timestep, mask, feat), 1), flow, scale=scale_list[i])
                flow = flow + fd
            w0 = warp(img0, flow[:, :2]); w1 = warp(img1, flow[:, 2:4])
        m = torch.sigmoid(mask)
        return w0 * m + w1 * (1 - m)


class Interp:
    def __init__(self, scale=None):
        net = IFNet()
        sd = torch.load(str(WEIGHTS), map_location="cpu", weights_only=True)
        sd = {k.replace("module.", ""): v for k, v in sd.items()}
        missing, unexpected = net.load_state_dict(sd, strict=False)
        bad = [k for k in missing if not k.startswith(("teacher", "caltime"))]
        if bad: raise RuntimeError(f"RIFE 权重缺键：{bad[:5]}")
        self.net = net.to(DEV).eval(); self.scale = scale
        self.n = 0

    @torch.no_grad()
    def __call__(self, a, b, t):
        """a、b：BGR（uint8 或 0–255 float），t：0–1 → BGR float32 0–255"""
        H, W = a.shape[:2]; sc = self.scale or (1.0 if W <= 1920 else 0.5)
        tmp = max(128, int(128 / sc)); ph = ((H - 1) // tmp + 1) * tmp; pw = ((W - 1) // tmp + 1) * tmp

        def ten(x):
            x = torch.from_numpy(np.ascontiguousarray(np.asarray(x, np.float32)[..., ::-1])).to(DEV).permute(2, 0, 1)[None] / 255.0
            return F.pad(x, (0, pw - W, 0, ph - H))
        out = self.net(ten(a), ten(b), float(t), [16 / sc, 8 / sc, 4 / sc, 2 / sc, 1 / sc])
        self.n += 1
        return (out[0, :, :H, :W].permute(1, 2, 0).float().cpu().numpy()[..., ::-1] * 255.0).astype(np.float32)
