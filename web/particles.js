/* ============================================================
   小洋破甲 · 粒子闪烁 3D 鼠标交互背景
   - 全屏 canvas，登录后常驻（login gate 覆盖其上方，登录后显现）
   - 3D 透视投影粒子（depth 决定大小/亮度/视差）
   - 鼠标移动：粒子被排斥 + 轻微视差；点击：粒子爆散 + 火花
   - 性能：预渲染辉光精灵 + 加性混合 + DPR 限制 + 离屏暂停
   ============================================================ */
(function () {
  'use strict';
  const canvas = document.getElementById('fxParticle');
  if (!canvas) return;
  const ctx = canvas.getContext('2d', { alpha: true });

  // 主题色（与 style.css 对齐：teal / purple / blue）
  const PALETTE = [
    [0, 229, 168],   // --accent
    [124, 92, 255],  // --accent-2
    [62, 166, 255],  // --accent-3
    [0, 200, 255]
  ];

  let W = 0, H = 0, DPR = 1;
  let particles = [];
  let sparks = [];
  let rings = [];   // 点击涟漪环
  const mouse = { x: -9999, y: -9999, active: false };
  let running = true;
  let lastT = 0;

  function resize() {
    DPR = Math.min(window.devicePixelRatio || 1, 1.5); // 限制 DPR，保证性能
    W = window.innerWidth;
    H = window.innerHeight;
    canvas.width = Math.floor(W * DPR);
    canvas.height = Math.floor(H * DPR);
    canvas.style.width = W + 'px';
    canvas.style.height = H + 'px';
    ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
    seed();
  }

  // 预渲染辉光精灵（避免逐粒子 shadowBlur，性能关键）
  const sprite = document.createElement('canvas');
  const SP = 64;
  sprite.width = sprite.height = SP;
  (function buildSprite() {
    const sc = sprite.getContext('2d');
    const g = sc.createRadialGradient(SP / 2, SP / 2, 0, SP / 2, SP / 2, SP / 2);
    g.addColorStop(0, 'rgba(255,255,255,1)');
    g.addColorStop(0.25, 'rgba(255,255,255,0.85)');
    g.addColorStop(0.55, 'rgba(255,255,255,0.25)');
    g.addColorStop(1, 'rgba(255,255,255,0)');
    sc.fillStyle = g;
    sc.fillRect(0, 0, SP, SP);
  })();

  function rand(a, b) { return a + Math.random() * (b - a); }

  function makeParticle() {
    const z = rand(0.15, 1);               // 深度
    const col = PALETTE[(Math.random() * PALETTE.length) | 0];
    return {
      // 逻辑空间（以屏幕比例存储，resize 后重映射）
      bx: Math.random(),                   // 0..1
      by: Math.random(),
      z: z,
      // 当前偏移（被鼠标推开）
      ox: 0, oy: 0,
      vx: 0, vy: 0,
      size: rand(1.1, 3.4) * (0.4 + z),
      phase: rand(0, Math.PI * 2),         // 闪烁相位
      tw: rand(0.6, 1.8),                  // 闪烁频率
      col: col,
      drift: rand(0.00006, 0.00018)        // 缓慢漂移速度
    };
  }

  function seed() {
    const area = W * H;
    const count = Math.max(70, Math.min(190, Math.round(area / 11000)));
    particles = [];
    for (let i = 0; i < count; i++) particles.push(makeParticle());
  }

  function proj(p) {
    // 透视投影：z 越小越远（小、暗、视差弱），z 越大越近
    const px = p.bx * W + p.ox;
    const py = p.by * H + p.oy;
    return { x: px, y: py, scale: 0.35 + p.z * 1.15, depth: p.z };
  }

  function spawnBurst(x, y) {
    const n = 26;
    for (let i = 0; i < n; i++) {
      const a = (i / n) * Math.PI * 2 + rand(-0.2, 0.2);
      const sp = rand(2.2, 6.5);
      sparks.push({
        x: x, y: y,
        vx: Math.cos(a) * sp,
        vy: Math.sin(a) * sp,
        life: 1, decay: rand(0.012, 0.03),
        size: rand(1.5, 3.2),
        col: PALETTE[(Math.random() * PALETTE.length) | 0]
      });
    }
    // 点击涟漪环：从点击点向外扩散的青色光环
    rings.push({ x: x, y: y, r: 4, life: 1, max: rand(70, 130) });
  }

  function frame(t) {
    if (!running) { lastT = t; return; }
    const dt = Math.min(40, t - lastT || 16);
    lastT = t;
    const time = t * 0.001;

    ctx.clearRect(0, 0, W, H);
    ctx.globalCompositeOperation = 'lighter'; // 加性混合 → 辉光叠加

    const R = 150;            // 鼠标影响半径
    const R2 = R * R;

    for (let i = 0; i < particles.length; i++) {
      const p = particles[i];
      // 缓慢漂移
      p.bx += p.drift; p.by += p.drift * 0.6;
      if (p.bx > 1.02) p.bx -= 1.04;
      if (p.by > 1.02) p.by -= 1.04;
      if (p.bx < -0.02) p.bx += 1.04;
      if (p.by < -0.02) p.by += 1.04;

      const pr = proj(p);

      // 鼠标排斥力（3D 深度影响强度：近处更敏感）
      if (mouse.active) {
        const dx = pr.x - mouse.x;
        const dy = pr.y - mouse.y;
        const d2 = dx * dx + dy * dy;
        if (d2 < R2 && d2 > 0.01) {
          const d = Math.sqrt(d2);
          const f = (1 - d / R) * (0.6 + p.z * 1.4) * 2.4;
          p.vx += (dx / d) * f;
          p.vy += (dy / d) * f;
        }
      }
      // 弹性回位
      p.ox += p.vx; p.oy += p.vy;
      p.vx *= 0.86; p.vy *= 0.86;
      p.ox *= 0.92; p.oy *= 0.92;
      if (p.ox > 120) p.ox = 120; if (p.ox < -120) p.ox = -120;
      if (p.oy > 120) p.oy = 120; if (p.oy < -120) p.oy = -120;

      const x = pr.x, y = pr.y;
      // 闪烁
      const tw = 0.55 + 0.45 * Math.sin(time * p.tw * 3 + p.phase);
      const alpha = (0.18 + p.z * 0.55) * tw;
      const s = p.size * pr.scale * (2.2 + tw);
      ctx.globalAlpha = alpha;
      // 视差：近处粒子随鼠标微移
      const par = (p.z - 0.5) * 12;
      ctx.drawImage(sprite, x - s / 2 + par, y - s / 2, s, s);
    }

    // 火花（点击爆散）
    for (let i = sparks.length - 1; i >= 0; i--) {
      const s = sparks[i];
      s.x += s.vx; s.y += s.vy;
      s.vx *= 0.95; s.vy *= 0.95; s.vy += 0.04;
      s.life -= s.decay;
      if (s.life <= 0) { sparks.splice(i, 1); continue; }
      const sz = s.size * (0.6 + s.life) * 3;
      ctx.globalAlpha = s.life;
      ctx.drawImage(sprite, s.x - sz / 2, s.y - sz / 2, sz, sz);
    }

    // 星座连线：每个粒子只向后看 K 个邻居，距离够近才连线 —— 强化 3D 景深网感。
    // O(n·K) 而非 O(n²)，配合低透明度，性能可控。
    const LINK_R = 130, K = 5;
    ctx.globalCompositeOperation = 'lighter';
    ctx.lineWidth = 1;
    for (let i = 0; i < particles.length; i++) {
      const a = particles[i];
      const ax = a.bx * W + a.ox, ay = a.by * H + a.oy;
      for (let k = 1; k <= K; k++) {
        const b = particles[(i + k) % particles.length];
        const bx = b.bx * W + b.ox, by = b.by * H + b.oy;
        const dx = ax - bx, dy = ay - by;
        const d2 = dx * dx + dy * dy;
        if (d2 < LINK_R * LINK_R) {
          const t = 1 - Math.sqrt(d2) / LINK_R;
          ctx.globalAlpha = t * 0.10 * (0.4 + (a.z + b.z) * 0.3);
          ctx.strokeStyle = 'rgba(0,210,255,1)';
          ctx.beginPath();
          ctx.moveTo(ax, ay); ctx.lineTo(bx, by); ctx.stroke();
        }
      }
    }

    // 点击涟漪环：半径扩张 + 渐隐
    for (let i = rings.length - 1; i >= 0; i--) {
      const r = rings[i];
      r.r += (r.max - r.r) * 0.08 + 1.5;
      r.life -= 0.028;
      if (r.life <= 0) { rings.splice(i, 1); continue; }
      ctx.globalAlpha = r.life * 0.5;
      ctx.strokeStyle = 'rgba(0,229,200,1)';
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(r.x, r.y, r.r, 0, Math.PI * 2);
      ctx.stroke();
    }
    ctx.lineWidth = 1;

    ctx.globalAlpha = 1;
    ctx.globalCompositeOperation = 'source-over';
    raf = requestAnimationFrame(frame);
  }

  let raf = 0;

  // 事件
  window.addEventListener('mousemove', function (e) {
    mouse.x = e.clientX; mouse.y = e.clientY; mouse.active = true;
  }, { passive: true });
  window.addEventListener('mouseleave', function () { mouse.active = false; mouse.x = mouse.y = -9999; });
  window.addEventListener('click', function (e) {
    // 避免吞掉 UI 点击：背景 canvas pointer-events:none，但 window 监听仍收到
    spawnBurst(e.clientX, e.clientY);
  }, { passive: true });
  // 触摸支持
  window.addEventListener('touchmove', function (e) {
    if (e.touches[0]) { mouse.x = e.touches[0].clientX; mouse.y = e.touches[0].clientY; mouse.active = true; }
  }, { passive: true });
  window.addEventListener('touchend', function () { mouse.active = false; });
  window.addEventListener('resize', resize);

  // 离屏暂停，省 CPU
  document.addEventListener('visibilitychange', function () {
    if (document.hidden) { running = false; cancelAnimationFrame(raf); }
    else if (!running) { running = true; lastT = performance.now(); raf = requestAnimationFrame(frame); }
  });

  window.PoJiaFX = {
    burst: spawnBurst,
    reseed: seed,
    setEnabled: function (on) {
      running = on;
      if (on && !document.hidden) { lastT = performance.now(); raf = requestAnimationFrame(frame); }
      else cancelAnimationFrame(raf);
      canvas.style.opacity = on ? '1' : '0';
    }
  };

  resize();
  raf = requestAnimationFrame(frame);
})();
