// 录一段固定鼠标剧本的预览，并算验收数字（可选步骤，要先装 playwright：npm i -D playwright && npx playwright install chromium）。
// 用法：node tools/record.cjs <页面地址> <输出.mp4> [宽=1280] [高=800] [剧本=tour]
// 页面里的 performance.now / requestAnimationFrame 由脚本一帧一帧推进（虚拟时钟），所以机器卡不卡都录得一样。
// 输出：<输出.mp4>（30 帧）、<输出.mp4>.metrics.json：
//   display_err  画面上显示的那一帧和该显示的位置差多少（朝向平面单位，1 ≈ 转到头）：max、> 0.1 的帧数。
//                帧没解码好时会临时显示附近一帧，差得大就是「跳一下」
//   stalls     鼠标在动、头却连续 ≥ 4 帧不动的次数（运动中停顿）
//   lag_deg    绕大圈时头的方向比鼠标平均落后多少度
const fs = require('fs'), path = require('path'), { execFileSync } = require('child_process');
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright');
const [url, out, W = 1280, H = 800, plan = 'tour'] = process.argv.slice(2);
const circle = (t0, n, dt, r, cx = .5, cy = .42) => Array.from({ length: n + 1 }, (_, i) => { const a = Math.PI - i / n * Math.PI * 2; return [t0 + i * dt, cx + Math.cos(a) * r, cy - Math.sin(a) * r * (+W / +H)]; });
const PLANS = {
  // 正面 → 左 → 右 → 上 → 下 → 四个斜角 → 大圈 → 小圈 → 左右快甩 → 停住
  tour: [[0, .5, .42], [1, .5, .42], [2, .1, .42], [3, .1, .42], [4, .9, .42], [5, .9, .42], [6, .5, .04], [7, .5, .04], [8, .5, .96], [9, .5, .96],
         [10, .15, .08], [11, .15, .08], [12, .85, .08], [13, .85, .08], [14, .85, .92], [15, .85, .92], [16, .15, .92], [17, .15, .92], [18, .5, .42], [18.6, .5, .42],
         ...circle(18.8, 40, 0.15, .36), ...circle(25.2, 30, 0.15, .12),
         [30.2, .5, .42], [30.8, .5, .42], [31, .03, .42], [32, .03, .42], [32.2, .97, .42], [33.2, .97, .42], [33.4, .03, .42], [34.6, .03, .42]],
};
(async () => {
  const b = await chromium.launch({ executablePath: process.env.CHROME || undefined, args: ['--use-angle=metal', '--enable-gpu', '--ignore-gpu-blocklist'] });
  const p = await b.newPage({ viewport: { width: +W, height: +H } });
  p.on('pageerror', e => console.log('pageerror', e.message));
  await p.addInitScript(() => {
    let now = 0; const q = [];
    performance.now = () => now;
    window.requestAnimationFrame = cb => { q.push(cb); return q.length; };
    window.__advance = ms => { now += ms; const cbs = q.splice(0); for (const cb of cbs) cb(now); };
  });
  await p.goto(url);
  for (let i = 0; i < 900; i++) { await p.evaluate(() => window.__advance(33)); if (await p.evaluate(() => window.__ready === true)) break; await p.waitForTimeout(30); }
  await p.waitForTimeout(1500);   // 等帧解码
  const pts = PLANS[plan], FPS = 30, T = pts[pts.length - 1][0], n = Math.round(T * FPS);
  const ease = x => x < .5 ? 2 * x * x : 1 - (-2 * x + 2) ** 2 / 2;
  const dir = out + '.frames'; fs.mkdirSync(dir, { recursive: true });
  for (const f of fs.readdirSync(dir)) fs.unlinkSync(path.join(dir, f));
  const trace = [];
  for (let fi = 0; fi < n; fi++) {
    const t = fi / FPS;
    let k = 0; while (k < pts.length - 2 && pts[k + 1][0] < t) k++;
    const [ta, xa, ya] = pts[k], [tb, xb, yb] = pts[k + 1];
    const lin = Math.min(1, Math.max(0, (t - ta) / Math.max(tb - ta, 1e-3)));
    const u = tb - ta < 0.4 ? lin : ease(lin);
    const mx = (xa + (xb - xa) * u) * W, my = (ya + (yb - ya) * u) * H;
    await p.mouse.move(mx, my);
    await p.evaluate(ms => window.__advance(ms), 1000 / FPS);
    await p.screenshot({ path: path.join(dir, `${String(fi).padStart(5, '0')}.jpg`), type: 'jpeg', quality: 80 });
    trace.push({ t, mx, my, ...(await p.evaluate(() => window.__pose)) });
  }
  await b.close();
  // 验收数字
  let maxErr = 0, errN = 0, stalls = 0, still = 0, lagSum = 0, lagN = 0;
  for (let i = 1; i < trace.length; i++) {
    const a = trace[i - 1], c = trace[i];
    const d = Math.hypot(c.pose[0] - a.pose[0], c.pose[1] - a.pose[1]);
    if (c.shownPose) { const e = Math.hypot(c.shownPose[0] - c.pose[0], c.shownPose[1] - c.pose[1]); maxErr = Math.max(maxErr, e); if (e > 0.1) errN++; }
    const mouseMoved = Math.hypot(c.mx - a.mx, c.my - a.my) > 2;
    const far = Math.hypot(c.want[0] - c.pose[0], c.want[1] - c.pose[1]) > 0.08;
    if (mouseMoved && far && d < 1e-4) { still++; if (still === 4) stalls++; } else still = 0;
    if (c.t > 19.5 && c.t < 24.8 && Math.hypot(...c.pose) > 0.5) {   // 大圈那段
      let dd = Math.atan2(c.want[1], c.want[0]) - Math.atan2(c.pose[1], c.pose[0]);
      dd = Math.abs(((dd + Math.PI) % (2 * Math.PI) + 2 * Math.PI) % (2 * Math.PI) - Math.PI);
      lagSum += dd * 180 / Math.PI; lagN++;
    }
  }
  const metrics = { frames: n, display_err_max: +maxErr.toFixed(3), display_err_frames: errN, stalls, lag_deg: lagN ? +(lagSum / lagN).toFixed(1) : null };
  fs.writeFileSync(out + '.metrics.json', JSON.stringify({ metrics, trace }, null, 0));
  execFileSync('ffmpeg', ['-v', 'error', '-y', '-framerate', String(FPS), '-i', path.join(dir, '%05d.jpg'), '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '22', '-movflags', '+faststart', out]);
  for (const f of fs.readdirSync(dir)) fs.unlinkSync(path.join(dir, f)); fs.rmdirSync(dir);
  console.log(out, JSON.stringify(metrics));
})();
