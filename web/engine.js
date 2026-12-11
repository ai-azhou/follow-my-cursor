// 跟鼠标转头引擎（视频帧版）。不依赖任何库：Canvas 2D 画一整帧，不叠帧。
//
// 数据：frames/graph.json（tools/build.py 生成）——每帧在「朝向平面」上的坐标（x 右、y 上，半径 1 = 转到头）、
// 相邻关系、打包位置。鼠标 → 想看的朝向 → 帧图上的目标点 → 沿帧图最短路一帧一帧走过去（按剩余距离成比例跟、有加速度上限），
// 每刻只显示离当前位置最近的一整帧（像播视频）；鼠标停下时目标落到整帧上，不停在两帧之间。
//
// 用法：<canvas id="stage"></canvas> + <script type="module">import { start } from './engine.js'; start({ canvas, ...选项 })</script>
// 选项都可以不给，见 DEFAULTS。外部控制：window.__setPointer(x, y)；读当前朝向：window.__pose。

const DEFAULTS = {
  base: 'frames/',        // graph.json 和 frames_N.bin 所在目录
  height: 0.86,           // 横屏时主体占画布高度
  heightPortrait: 0.62,   // 竖屏时
  reach: 0.32,            // 鼠标离头多远（× 主体高度）算转到头
  deadZone: 0.1,          // 鼠标在头附近这个半径内 = 看正前方
  vmax: 8, acc: 60, follow: 16,   // 转头速度（朝向平面单位/秒）、加速度、按剩余距离跟的系数
  settleMs: 150,          // 鼠标停多久算停下（停下后落到整帧上）
  idleMs: 9000,           // 没人动多久开始自己东张西望（触屏 1.5 秒）
  cacheFrames: 0,         // 解码后常驻的帧数，0 = 自动（桌面 128，手机 48）
};

async function fetchAsset(url) {
  let response;
  try {
    response = await fetch(url);
  } catch (e) {
    throw new Error(`无法下载 ${url}（${e.message}）`);
  }
  if (!response.ok) throw new Error(`无法读取 ${url}（HTTP ${response.status}）`);
  return response;
}

export async function start(opts = {}) {
  const C = { ...DEFAULTS, ...opts };
  const canvas = C.canvas || document.querySelector('canvas');
  const ctx = canvas.getContext('2d');
  const G = await (await fetchAsset(C.base + 'graph.json')).json();
  const N = G.frames.length, POSE = G.pose;
  const HEAD = C.head || G.head || { u: 0.5, v: 0.3 };
  const touch = matchMedia('(hover: none)').matches;

  // ---------- 帧：压缩字节全部常驻，解码后的位图只留最近用过的若干张 ----------
  // 用 fetch + createImageBitmap，不用 <img>：在沙盒 iframe / file:// 下更稳。
  const BINS = G.bins.map(n => fetchAsset(C.base + n).then(r => r.arrayBuffer()));
  const allBins = Promise.all(BINS).catch(() => null);
  const blobs = new Array(N).fill(null);
  async function frameBlob(i) {
    const [part, offset, length] = G.pack[i];
    const buf = await BINS[part];
    return new Blob([new Uint8Array(buf, offset, length)], { type: 'image/webp' });
  }
  async function decode(i) {
    const blob = await (blobs[i] ||= frameBlob(i));
    return createImageBitmap(blob);
  }
  const LRU = new Map(), pending = new Set();
  const LRU_MAX = C.cacheFrames || (touch ? 48 : Math.min(N, 128));
  let shown = -1;
  function ensure(i) {
    if (i < 0 || LRU.has(i) || pending.has(i)) return;
    pending.add(i);
    decode(i).then(bmp => {
      pending.delete(i); LRU.set(i, bmp);
      while (LRU.size > LRU_MAX) {
        const [k, old] = LRU.entries().next().value;
        if (k === shown) { LRU.delete(k); LRU.set(k, old); continue; }
        LRU.delete(k); old.close?.();
      }
    }).catch(() => pending.delete(i));
  }
  const C0 = G.nodes.C ?? 0;
  try {
    LRU.set(C0, await decode(C0));
  } catch (e) {
    throw new Error(`正面帧无法加载或解码：${e.message}`);
  }
  // 字节到齐后，按离正面由近到远依次解码（每次 6 张，不堵主线程）
  allBins.then(async bins => {
    if (!bins) return;
    const order = [...Array(N).keys()].sort((a, b) => Math.hypot(...POSE[a]) - Math.hypot(...POSE[b])).slice(0, LRU_MAX);
    for (let k = 0; k < order.length; k += 6) { order.slice(k, k + 6).forEach(ensure); await new Promise(r => setTimeout(r, 16)); }
  });
  function nearReady(f0) {   // 从 f0 往外 3 步以内找已解码的帧
    let fr = [f0]; const seen = new Set(fr);
    for (let d = 0; d < 3; d++) {
      const nx = [];
      for (const f of fr) for (const g of G.adj[f]) if (!seen.has(g)) { if (LRU.has(g)) return g; seen.add(g); nx.push(g); }
      fr = nx;
    }
    return null;
  }

  // ---------- 布局：主体贴底居中 ----------
  const ASPECT = G.size[0] / G.size[1];
  let rect = { x: 0, y: 0, w: 1, h: 1 }, dpr = 1;
  function layout() {
    dpr = Math.min(devicePixelRatio || 1, 2);
    const w = canvas.clientWidth, h = canvas.clientHeight;
    canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
    let dh = h * (w < h ? C.heightPortrait : C.height);
    if (dh * ASPECT > w * 0.96) dh = w * 0.96 / ASPECT;
    const dw = dh * ASPECT, cr = canvas.getBoundingClientRect();
    rect = { x: cr.left + (w - dw) / 2, y: cr.top + h - dh, w: dw, h: dh, lx: (w - dw) / 2, ly: h - dh };
  }
  addEventListener('resize', layout); layout();

  // ---------- 帧图：目标是一条边上的一个点 {i, j, t}（帧 i 到相邻帧 j 之间、离 i 占 t） ----------
  const W = (i, j) => Math.hypot(POSE[i][0] - POSE[j][0], POSE[i][1] - POSE[j][1]) + 1e-4;
  const ON_TG = (x, y, tg) => (x === tg.i && y === tg.j) || (x === tg.j && y === tg.i);
  function toward(tg) {   // 多源最短路：next[u] = 从 u 往目标走的下一帧；-2 = 已在目标边的一头
    const dist = new Float64Array(N).fill(Infinity), next = new Int32Array(N).fill(-1), done = new Uint8Array(N);
    const w = tg.i === tg.j ? 0 : W(tg.i, tg.j);
    dist[tg.i] = tg.t * w; next[tg.i] = -2;
    if (tg.j !== tg.i) { dist[tg.j] = (1 - tg.t) * w; next[tg.j] = -2; }
    for (;;) {
      let u = -1, best = Infinity;
      for (let i = 0; i < N; i++) if (!done[i] && dist[i] < best) { best = dist[i]; u = i; }
      if (u < 0) break;
      done[u] = 1;
      for (const v of G.adj[u]) { const d = best + W(u, v); if (d < dist[v]) { dist[v] = d; next[v] = u; } }
    }
    return { dist, next };
  }
  // 选目标：先按鼠标的角度挑方向、再按离头多远定转多少（只找最近一帧的话，鼠标刚离开脸时会在两条辐条间跳）；
  // 当前所在那段给一点优惠 = 换方向的滞回。然后投影到它和相邻帧之间的线段上。
  const POL = POSE.map(([x, y]) => [Math.hypot(x, y), Math.atan2(y, x)]);
  const BR = new Array(N).fill(null);
  (G.segments || []).forEach(sg => sg.frames.forEach((f, k) => { if ((k > 0 && k < sg.frames.length - 1) || BR[f] === null) BR[f] = sg.id; }));
  const mv = { a: C0, b: C0, f: 0, v: 0, tg: { i: C0, j: C0, t: 0 }, plan: null };
  function pickTarget(px, py, passOK) {
    const r = Math.min(1, Math.hypot(px, py)), th = Math.atan2(py, px);
    if (r < C.deadZone) return { i: C0, j: C0, t: 0 };
    let bi = C0, bs = Infinity;
    const cur = BR[mv.tg.i] || BR[mv.tg.j];
    for (let i = 0; i < N; i++) {
      if (G.rest && !G.rest[i] && !passOK) continue;
      const [ri, ti] = POL[i];
      if (ri < 0.02) continue;
      const dth = Math.abs(((ti - th) % (2 * Math.PI) + 3 * Math.PI) % (2 * Math.PI) - Math.PI);
      let sc = dth * Math.max(r, 0.35) + Math.abs(ri - r);
      if (BR[i] && BR[i] === cur && r < 0.85) sc -= r < 0.6 ? 0.14 : 0.07;
      if (sc < bs) { bs = sc; bi = i; }
    }
    const q = [r * Math.cos(th), r * Math.sin(th)];
    let best = { i: bi, j: bi, t: 0 }, bd = Math.hypot(q[0] - POSE[bi][0], q[1] - POSE[bi][1]);
    for (const j of G.adj[bi]) {
      if (G.rest && !G.rest[j] && !passOK) continue;
      const ex = POSE[j][0] - POSE[bi][0], ey = POSE[j][1] - POSE[bi][1], L2 = ex * ex + ey * ey;
      const u = ((q[0] - POSE[bi][0]) * ex + (q[1] - POSE[bi][1]) * ey) / L2;
      if (u <= 0) continue;
      const uu = Math.min(u, 1), d = Math.hypot(q[0] - POSE[bi][0] - ex * uu, q[1] - POSE[bi][1] - ey * uu);
      if (d < bd - 1e-6) { bd = d; best = { i: bi, j, t: uu }; }
    }
    return best;
  }
  const PER_UNIT = 1 / (G.adj.reduce((s, a, i) => s + a.reduce((t, j) => t + W(i, j), 0), 0) / Math.max(1, G.adj.reduce((s, a) => s + a.length, 0)));
  function prefetch(maxSteps) {
    if (!mv.plan) return;
    let n = mv.b;
    for (let k = 0; k < maxSteps && n >= 0; k++) { ensure(n); n = mv.plan.next[n]; }
    ensure(mv.tg.i); ensure(mv.tg.j);
  }
  const sameTg = (x, y) => x.i === y.i && x.j === y.j && Math.abs(x.t - y.t) < 1e-4;
  function replan(tg) {
    const changed = !mv.plan || mv.tg.i !== tg.i || mv.tg.j !== tg.j;
    mv.tg = tg; mv.plan = toward(tg);
    if (changed) prefetch(64);
  }
  function step(dt) {
    const { dist, next } = mv.plan, tg = mv.tg;
    let { a, b, f } = mv, remain;
    if (a !== b && ON_TG(a, b, tg)) {
      const w = W(a, b), sCur = a === tg.i ? f : 1 - f;
      remain = Math.abs(tg.t - sCur) * w;
      const wantB = tg.t > sCur ? tg.j : tg.i;
      if (b !== wantB) { [a, b] = [b, a]; f = 1 - f; }
    } else if (a === b) {
      remain = dist[a];
    } else {
      const w = W(a, b), viaB = (1 - f) * w + dist[b], viaA = f * w + dist[a];
      if (viaA < viaB - 1e-6) { [a, b] = [b, a]; f = 1 - f; mv.v *= 0.35; }
      remain = Math.min(viaA, viaB);
    }
    const vWant = Math.min(C.vmax, Math.max(remain, 0) * C.follow);
    mv.v += Math.max(-C.acc * dt, Math.min(C.acc * dt, vWant - mv.v));
    const snap = remain < 0.1 / PER_UNIT;
    let go = snap ? remain + 1e-6 : Math.min(mv.v * dt, remain);
    if (snap) mv.v = 0;
    while (go > 1e-7) {
      if (a === b) {
        let n = next[a];
        if (n === -2) { if (tg.i === tg.j) { mv.v = 0; break; } n = a === tg.i ? tg.j : tg.i; }
        if (n < 0) { mv.v = 0; break; }
        b = n; f = 0;
      }
      const ew = W(a, b);
      if (ON_TG(a, b, tg)) {
        const tA = a === tg.i ? tg.t : 1 - tg.t, left = (tA - f) * ew;
        if (left <= 0) break;
        f += Math.min(go, left) / ew; go = 0; break;
      }
      const left = (1 - f) * ew;
      if (go < left) { f += go / ew; go = 0; } else { go -= left; a = b; f = 0; }
    }
    if (f >= 1 - 1e-6 && a !== b) { a = b; f = 0; }
    mv.a = a; mv.b = b; mv.f = f;
  }

  // ---------- 输入 ----------
  const st = { mx: innerWidth * 0.72, my: innerHeight * 0.3, last: performance.now() - 99999 };
  addEventListener('pointermove', e => {   // 位置真的变了才算在动（有的浏览器鼠标不动也发 pointermove）
    if (Math.abs(e.clientX - st.mx) + Math.abs(e.clientY - st.my) < 0.5) return;
    st.mx = e.clientX; st.my = e.clientY; st.last = performance.now();
  });
  addEventListener('pointerdown', e => { st.mx = e.clientX; st.my = e.clientY; st.last = performance.now(); });
  window.__setPointer = (x, y) => { st.mx = x; st.my = y; st.last = performance.now(); };

  let lastT = performance.now();
  const listeners = [];
  function frame(now) {
    const dt = Math.min(0.05, (now - lastT) / 1000); lastT = now;
    let mx = st.mx, my = st.my;
    const idleFor = now - st.last, idleMs = touch ? 1500 : C.idleMs, idle = idleFor > idleMs;
    const hx = rect.x + HEAD.u * rect.w, hy = rect.y + HEAD.v * rect.h;
    if (idle) {   // 没人动：自己慢慢东张西望（走的是同一张帧图，所以也连续）
      const k = (idleFor - idleMs) / 1000;
      mx = hx + Math.cos(k * 0.42) * rect.h * 0.55; my = hy + Math.sin(k * 0.71) * rect.h * 0.35;
    }
    const R = rect.h * C.reach;
    let px = (mx - hx) / R, py = (hy - my) / R;
    if (G.yaw_only) py = 0;   // 只有左右两段：上下不管
    const r = Math.hypot(px, py); if (r > 1) { px /= r; py /= r; }
    const moving = !idle && (now - st.last) < C.settleMs;
    let cand = pickTarget(px, py, moving || idle);
    if (!moving && cand.j !== cand.i) cand = cand.t < 0.5 ? { i: cand.i, j: cand.i, t: 0 } : { i: cand.j, j: cand.j, t: 0 };
    if (!mv.plan || !sameTg(cand, mv.tg)) replan(cand);
    step(dt);
    if (mv.v > 0.05) prefetch(40);

    // 显示最近的一整帧；没解码好就找附近已解码的，都没有就保持上一帧
    let want = mv.f < 0.5 ? mv.a : mv.b;
    if (!LRU.has(want)) { ensure(want); const alt = [mv.a, mv.b].find(k => LRU.has(k)) ?? nearReady(want); if (alt != null) want = alt; }
    if (LRU.has(want)) shown = want;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    if (shown >= 0) ctx.drawImage(LRU.get(shown), rect.lx, rect.ly, rect.w, rect.h);

    const pa = POSE[mv.a], pb = POSE[mv.b];
    const pose = [pa[0] + (pb[0] - pa[0]) * mv.f, pa[1] + (pb[1] - pa[1]) * mv.f];
    window.__pose = { pose, want: [px, py], shown, shownPose: shown >= 0 ? POSE[shown] : null, idle, moving };
    for (const fn of listeners) fn(window.__pose);
    window.__ready = true;
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);
  return { graph: G, onPose: fn => listeners.push(fn), rect: () => rect };
}
