/* ============================================================
   小洋破甲 v9.0 · 三维 UI 交互增强
   - 给卡片加鼠标跟随的 3D 倾斜 + 光泽高光
   - 用 requestAnimationFrame 节流，切页/卸载自动跳过
   - 尊重 prefers-reduced-motion
   ============================================================ */
(function () {
  'use strict';
  if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;

  const MAX = 7;            // 最大倾斜角度（度）
  let raf = null;
  let pending = null;       // {el, rx, ry, mx, my}

  function isCard(el) {
    return el && el.classList && el.classList.contains('card') && !el.classList.contains('tilt-off');
  }

  function paint() {
    raf = null;
    if (!pending) return;
    const { el, rx, ry, mx, my } = pending;
    el.style.transform =
      'rotateX(' + rx.toFixed(2) + 'deg) rotateY(' + ry.toFixed(2) + 'deg) translateZ(0)';
    el.style.setProperty('--mx', mx + '%');
    el.style.setProperty('--my', my + '%');
  }

  function schedule(el, rx, ry, mx, my) {
    pending = { el, rx, ry, mx, my };
    if (!raf) raf = requestAnimationFrame(paint);
  }

  document.addEventListener('mousemove', function (e) {
    // 只处理真实鼠标（触屏忽略）
    if (e.pointerType === 'touch') return;

    const el = e.target.closest ? e.target.closest('.card') : null;
    if (!isCard(el)) {
      // 鼠标离开卡片 → 复位上一张
      if (pending && pending.el) {
        const prev = pending.el;
        prev.style.transform = '';
        prev.style.removeProperty('--mx');
        prev.style.removeProperty('--my');
        pending = null;
      }
      return;
    }

    const r = el.getBoundingClientRect();
    if (!r.width || !r.height) return;
    const px = (e.clientX - r.left) / r.width;   // 0..1
    const py = (e.clientY - r.top) / r.height;
    const ry = (px - 0.5) * 2 * MAX;             // 左右
    const rx = -(py - 0.5) * 2 * MAX;            // 上下（反向更自然）
    schedule(el, rx, ry, (px * 100).toFixed(1), (py * 100).toFixed(1));
  }, { passive: true });

  // 鼠标离开窗口时整体复位
  document.addEventListener('mouseleave', function () {
    document.querySelectorAll('.card').forEach(function (c) {
      c.style.transform = '';
      c.style.removeProperty('--mx');
      c.style.removeProperty('--my');
    });
    pending = null;
  });

  // 全局给卡片补 tilt 类 + 加透视容器（只处理新卡片，避免重复遍历）
  function markCards() {
    document.querySelectorAll('.card:not(.tilt):not(.tilt-off)').forEach(function (c) {
      c.classList.add('tilt');
      if (c.parentElement) c.parentElement.classList.add('tilt-scene');
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', markCards);
  } else {
    markCards();
  }
  // 动态渲染的卡片（目标卡每次扫描重建）用 MutationObserver 补标，
  // 用 rAF 合并高频变更，避免日志刷屏时反复全量查询。
  let moRaf = null;
  const mo = new MutationObserver(function () {
    if (moRaf) return;
    moRaf = requestAnimationFrame(function () { moRaf = null; markCards(); });
  });
  mo.observe(document.body, { childList: true, subtree: true });

  // 切页时清掉残留 transform，避免串页
  document.addEventListener('click', function (e) {
    const nav = e.target.closest ? e.target.closest('.nav-item') : null;
    if (nav) {
      document.querySelectorAll('.card').forEach(function (c) { c.style.transform = ''; });
    }
  }, { passive: true });
})();
