/* Decorative snowfall and capped edge accumulation. Never intercepts interaction. */
(() => {
  'use strict';
  const root = document.documentElement, reduced = matchMedia('(prefers-reduced-motion: reduce)');
  let canvas, ctx, width = 0, height = 0, frame = 0, last = 0, elapsed = 0;
  let dirty = true, measuredAt = 0, flakes = [], ledges = [], deposits = new WeakMap();
  const active = () => root.dataset.atlasTheme === 'snow';
  const moving = () => root.dataset.snowMotion !== 'false' && !reduced.matches;
  const settling = () => root.dataset.snowSettle !== 'false';
  function spawn(randomY = false) {
    const depth = Math.random();
    return { x: Math.random() * width, y: randomY ? Math.random() * height : -12 - Math.random() * 60,
      r: .65 + depth * 1.85, speed: 17 + depth * 38, phase: Math.random() * Math.PI * 2, alpha: .25 + depth * .5 };
  }
  function init() {
    if (canvas) return;
    canvas = document.createElement('canvas'); canvas.className = 'atlas-snow';
    canvas.setAttribute('aria-hidden', 'true'); document.body.append(canvas); ctx = canvas.getContext('2d');
  }
  function measure() {
    const nextWidth = innerWidth, nextHeight = innerHeight, ratio = Math.min(devicePixelRatio || 1, 2);
    if (width !== nextWidth || height !== nextHeight || canvas.width !== Math.round(nextWidth * ratio)) {
      width = nextWidth; height = nextHeight;
      canvas.width = Math.round(width * ratio); canvas.height = Math.round(height * ratio);
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      flakes = Array.from({ length: Math.min(140, Math.round(width * height / 8500)) }, () => spawn(true));
    }
    const headerBottom = document.querySelector('body>header').getBoundingClientRect().bottom;
    ledges = [];
    for (const element of document.querySelectorAll('main .surface, main .summary, .atlas-home .head')) {
      const r = element.getBoundingClientRect();
      if (r.width < 80 || r.height < 30 || r.top < Math.max(12, headerBottom + 4) || r.top > height || r.right < 0 || r.left > width) continue;
      let pile = deposits.get(element);
      if (!pile) { pile = new Float32Array(72); deposits.set(element, pile); }
      ledges.push({ x: r.left + 20, y: r.top, width: r.width - 40, pile });
    }
    dirty = false;
  }
  function paint(dt) {
    if (!ctx) return;
    if (dirty || elapsed - measuredAt > 1) { measure(); measuredAt = elapsed; }
    ctx.clearRect(0, 0, width, height);
    const light = root.dataset.theme !== 'dark';
    if (settling()) {
      for (const ledge of ledges) {
        const { x, y, width: span, pile } = ledge;
        ctx.beginPath(); ctx.moveTo(x, y + 1);
        for (let i = 0; i < pile.length; i++) {
          const edge = Math.min(1, i / 5, (pile.length - 1 - i) / 5);
          const base = Math.min(3, elapsed * .025) + pile[i];
          ctx.lineTo(x + i / (pile.length - 1) * span, y - Math.min(7, base) * edge);
        }
        ctx.lineTo(x + span, y + 1); ctx.closePath();
        ctx.fillStyle = light ? '#fdfefe' : '#e7f3ff'; ctx.fill();
        ctx.strokeStyle = light ? '#91a9bf6b' : '#b6d6ef80'; ctx.lineWidth = .6; ctx.stroke();
      }
    }
    if (!moving()) return;
    for (const flake of flakes) {
      const oldY = flake.y;
      flake.y += flake.speed * dt;
      flake.x += (8 + Math.sin(elapsed * .6 + flake.phase) * 11) * dt;
      let landed = false;
      if (settling()) for (const ledge of ledges) {
        if (oldY <= ledge.y && flake.y >= ledge.y && flake.x >= ledge.x && flake.x <= ledge.x + ledge.width) {
          const bin = Math.round((flake.x - ledge.x) / ledge.width * (ledge.pile.length - 1));
          for (let j = Math.max(0, bin - 3); j <= Math.min(ledge.pile.length - 1, bin + 3); j++) {
            ledge.pile[j] = Math.min(5, ledge.pile[j] + .32 * (1 - Math.abs(j - bin) / 4));
          }
          landed = true; break;
        }
      }
      if (landed || flake.y > height + 8 || flake.x > width + 8) Object.assign(flake, spawn());
      ctx.beginPath(); ctx.arc(flake.x, flake.y, flake.r, 0, Math.PI * 2);
      ctx.fillStyle = `rgba(${light ? '168,190,212' : '239,248,255'},${flake.alpha})`; ctx.fill();
    }
  }
  function tick(now) {
    frame = 0;
    if (!active() || document.hidden || !moving()) return;
    const dt = last ? Math.min(.05, (now - last) / 1000) : 0;
    last = now; elapsed += dt; paint(dt); frame = requestAnimationFrame(tick);
  }
  function refresh() {
    cancelAnimationFrame(frame); frame = 0; last = 0;
    if (!active()) { if (canvas) canvas.hidden = true; return; }
    init(); canvas.hidden = false;
    if (document.hidden || !ctx) return;
    dirty = true; paint(0);
    if (moving()) frame = requestAnimationFrame(tick);
  }
  addEventListener('atlas-appearance-change', refresh);
  addEventListener('atlas-snow-clear', () => { deposits = new WeakMap(); elapsed = 0; refresh(); });
  addEventListener('resize', refresh);
  addEventListener('scroll', () => { dirty = true; if (active() && !moving()) refresh(); }, { passive: true });
  document.addEventListener('visibilitychange', refresh);
  reduced.addEventListener('change', refresh);
  new MutationObserver(() => { dirty = true; if (active() && !moving()) refresh(); }).observe(document.querySelector('main'), { childList: true, subtree: true });
  new MutationObserver(refresh).observe(root, { attributes: true, attributeFilter: ['data-theme'] });
  refresh();
})();
