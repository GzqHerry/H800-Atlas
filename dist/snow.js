/* Loose powder compacts into irregular deposits inside surfaces. Navigation and
   controls remain in front of the decorative snow, including glass menus. */
(() => {
  'use strict';
  const root = document.documentElement, reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const BINS = 96, MAX_DEPTH = 30;
  let canvas, ctx, width = 0, height = 0, ratio = 1, frame = 0, last = 0, elapsed = 0;
  let dirty = true, measuredAt = -1, flakes = [], surfaces = [], protectedAreas = [], headerBottom = 0;
  const fields = new Map(), sprites = [];
  const active = () => root.dataset.atlasTheme === 'snow';
  const moving = () => root.dataset.snowMotion !== 'false' && !reduced.matches;
  const settling = () => root.dataset.snowSettle !== 'false';
  const noise = (x, seed) => { const v = Math.sin(x * 127.1 + seed * 311.7) * 43758.5453; return v - Math.floor(v); };
  const smoothNoise = (x, seed) => { const i = Math.floor(x), f = x - i, t = f * f * (3 - 2 * f); return noise(i, seed) * (1 - t) + noise(i + 1, seed) * t; };
  function spawn(randomY = false) {
    const depth = Math.random();
    return { x: Math.random() * width, y: randomY ? headerBottom + Math.random() * height : headerBottom - 12 - Math.random() * 70,
      r: .4 + depth ** 3 * 1.65, speed: 19 + depth * 39, phase: Math.random() * Math.PI * 2,
      alpha: .22 + depth * .36, front: depth > .82 };
  }
  function init() {
    if (canvas) return;
    canvas = document.createElement('canvas'); canvas.className = 'atlas-snow';
    canvas.setAttribute('aria-hidden', 'true'); document.body.append(canvas); ctx = canvas.getContext('2d');
    for (const color of ['226,237,248', '140,164,188']) {
      const sprite = document.createElement('canvas'); sprite.width = sprite.height = 24;
      const c = sprite.getContext('2d'); if (!c) continue;
      const glow = c.createRadialGradient(12, 12, 0, 12, 12, 12);
      glow.addColorStop(0, `rgba(${color},.9)`); glow.addColorStop(.25, `rgba(${color},.7)`);
      glow.addColorStop(.6, `rgba(${color},.16)`); glow.addColorStop(1, `rgba(${color},0)`);
      c.fillStyle = glow; c.fillRect(0, 0, 24, 24); sprites.push(sprite);
    }
  }
  function fieldFor(element, index) {
    const key = `${location.hash.split('/')[0]}/${element.id || element.querySelector('h2,h3')?.textContent || element.className}/${index}`;
    if (!fields.has(key)) {
      if (fields.size >= 96) fields.delete(fields.keys().next().value);
      fields.set(key, { loose: new Float32Array(BINS), packed: new Float32Array(BINS), seed: 1 + Math.random() * 100,
        tile: document.createElement('canvas'), grain: Float32Array.from({ length: 16384 }, () => Math.random()), version: -1, light: null });
    }
    return fields.get(key);
  }
  function measure() {
    const nextRatio = Math.min(devicePixelRatio || 1, 1.5);
    if (width !== innerWidth || height !== innerHeight || ratio !== nextRatio) {
      width = innerWidth; height = innerHeight; ratio = nextRatio;
      canvas.width = Math.round(width * ratio); canvas.height = Math.round(height * ratio);
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      flakes = Array.from({ length: Math.min(150, Math.round(width * height / 9000)) }, () => spawn(true));
    }
    headerBottom = Math.max(0, document.querySelector('body>header').getBoundingClientRect().bottom);
    surfaces = [];
    document.querySelectorAll('main .surface, main .summary, .atlas-home .head').forEach((element, index) => {
      const r = element.getBoundingClientRect();
      if (r.width < 80 || r.height < 30 || r.bottom < headerBottom || r.top > height || r.right < 0 || r.left > width) return;
      surfaces.push({ x: r.left, y: r.top, width: r.width, height: r.height,
        radius: Math.min(24, parseFloat(getComputedStyle(element).borderTopLeftRadius) || 0), field: fieldFor(element, index) });
    });
    protectedAreas = [];
    for (const el of document.querySelectorAll('#accountMenu:not([hidden]), [role=menu]:not([hidden]), [role=listbox]:not([hidden]), main button, main select, main input, main textarea, main h1, main h2, main h3, main .metric-label, main .stat strong, main .stat small, main #cover-meta, main .head .right')) {
      if (!el.getClientRects().length) continue;
      const r = el.getBoundingClientRect();
      if (r.bottom < 0 || r.top > height || r.width <= 0 || r.height <= 0) continue;
      if (el.tagName === 'BUTTON' && r.height > 60) continue;
      protectedAreas.push({ x: r.left - 3, y: r.top - 3, width: r.width + 6, height: r.height + 6 });
    }
    dirty = false; measuredAt = elapsed;
  }
  function evolve(field, dt) {
    const { loose, packed, seed } = field;
    for (let i = 0; i < BINS; i++) {
      const pockets = Math.max(0, smoothNoise(i / 8, seed) - .38);
      loose[i] = Math.min(3.5, loose[i] + dt * pockets * .23);
      const transfer = loose[i] * (1 - Math.exp(-dt * .065));
      loose[i] -= transfer; packed[i] = Math.min(15, packed[i] + transfer * .92);
    }
    for (let i = 1; i < BINS - 1; i++) {
      const spread = (loose[i - 1] + loose[i + 1] - 2 * loose[i]) * dt * .22;
      loose[i] = Math.max(0, loose[i] + spread);
    }
  }
  function depositTile(surface, light) {
    const { field: f, width: span, radius } = surface;
    const w = Math.ceil(span), h = MAX_DEPTH + 7, version = Math.floor(elapsed * 2);
    if (f.version === version && f.tile.width === w && f.light === light) return f.tile;
    const tile = f.tile; tile.width = w; tile.height = h;
    const c = tile.getContext('2d'); if (!c) return tile;
    const image = c.createImageData(w, h), pixels = image.data;
    const smooth = value => { const v = Math.min(1, Math.max(0, value)); return v * v * (3 - 2 * v); };
    // A stable fine grain field keeps the snow from sparkling or flickering.
    const grain = (x, y) => f.grain[((y & 63) * 256 + (x & 255))];
    const cloud = (x, y) => {
      const ix = Math.floor(x), iy = Math.floor(y), fx = smooth(x - ix), fy = smooth(y - iy);
      return (grain(ix, iy) * (1 - fx) + grain(ix + 1, iy) * fx) * (1 - fy)
        + (grain(ix, iy + 1) * (1 - fx) + grain(ix + 1, iy + 1) * fx) * fy;
    };
    for (let x = 0; x < w; x++) {
      const position = x / Math.max(1, w - 1) * (BINS - 1), i = Math.floor(position), j = Math.min(BINS - 1, i + 1), t = position - i;
      const loose = f.loose[i] * (1 - t) + f.loose[j] * t, packed = f.packed[i] * (1 - t) + f.packed[j] * t;
      const taper = smooth(Math.min(x, w - 1 - x) / Math.max(12, radius));
      const mass = (loose + packed) * taper;
      if (mass < .02) continue;
      const depth = Math.min(MAX_DEPTH, (packed * 1.8 + loose * 3) * taper);
      const edge = 2 + smoothNoise(x / 8, f.seed + 2) * Math.min(2.5, mass);
      const opacity = Math.min(.86, mass * .35);
      for (let y = 0; y < h; y++) {
        const texture = cloud(x / 9, y / 5), crystals = grain(x, y);
        const bottom = 4 + depth + (texture - .5) * Math.min(5, depth);
        const softEdge = smooth((bottom - y) / Math.max(2.5, depth * .5));
        const top = smooth((y - edge + 2) / 3);
        let alpha = opacity * top * softEdge * (.78 + texture * .22);
        // Tiny pores and powder outside the denser lobes soften the sediment.
        if (crystals < .08) alpha *= .91;
        if (alpha < .005) continue;
        const shading = Math.max(0, Math.min(1, (y - 3) / Math.max(1, depth)));
        const tone = crystals * 4 + texture * 9 - shading * 22;
        const offset = (y * w + x) * 4;
        pixels[offset] = 222 + tone; pixels[offset + 1] = 232 + tone * .8; pixels[offset + 2] = 239 + tone * .55;
        pixels[offset + 3] = Math.round(alpha * 255);
      }
    }
    c.putImageData(image, 0, 0);
    f.version = version; f.light = light; return tile;
  }
  function paint(dt) {
    if (!ctx) return;
    if (dirty || elapsed - measuredAt > .5) measure();
    ctx.clearRect(0, 0, width, height);
    ctx.save(); ctx.beginPath(); ctx.rect(0, headerBottom, width, height - headerBottom); ctx.clip();
    const light = root.dataset.theme !== 'dark';
    if (settling()) for (const surface of surfaces) {
      if (dt) evolve(surface.field, dt);
      ctx.save(); ctx.beginPath(); ctx.roundRect(surface.x, surface.y, surface.width, surface.height, surface.radius); ctx.clip();
      ctx.drawImage(depositTile(surface, light), surface.x, surface.y - 3); ctx.restore();
    }
    if (moving()) for (const flake of flakes) {
      const oldY = flake.y;
      flake.y += flake.speed * dt; flake.x += (10 + Math.sin(elapsed * .45 + flake.phase) * 15) * dt;
      let landed = false;
      if (settling() && !flake.front) for (const surface of surfaces) {
        if (oldY <= surface.y + 2 && flake.y >= surface.y + 2 && flake.x > surface.x + 10 && flake.x < surface.x + surface.width - 10 && Math.random() < .42) {
          const bin = Math.round((flake.x - surface.x) / surface.width * (BINS - 1));
          for (let j = Math.max(0, bin - 3); j <= Math.min(BINS - 1, bin + 3); j++) surface.field.loose[j] = Math.min(3.5, surface.field.loose[j] + .12 * (1 - Math.abs(j - bin) / 4));
          landed = true; break;
        }
      }
      if (landed || flake.y > height + 8 || flake.x > width + 8) Object.assign(flake, spawn());
      const r = flake.r * 2.3; ctx.globalAlpha = flake.alpha;
      if (sprites.length === 2) ctx.drawImage(sprites[light ? 1 : 0], flake.x - r, flake.y - r, r * 2, r * 2.35);
    }
    ctx.globalAlpha = 1; ctx.restore();
    ctx.save(); ctx.globalCompositeOperation = 'destination-out';
    ctx.fillStyle = '#000'; ctx.shadowColor = '#000'; ctx.shadowBlur = 10 * ratio;
    for (const r of protectedAreas) ctx.fillRect(r.x, r.y, r.width, r.height);
    ctx.restore();
    for (const r of protectedAreas) ctx.clearRect(r.x, r.y, r.width, r.height);
  }
  function tick(now) {
    frame = 0;
    if (!active() || document.hidden || !moving()) return;
    if (last && now - last < 32) { frame = requestAnimationFrame(tick); return; }
    const dt = last ? Math.min(.08, (now - last) / 1000) : 0;
    last = now; elapsed += dt; paint(dt); frame = requestAnimationFrame(tick);
  }
  function refresh() {
    cancelAnimationFrame(frame); frame = 0; last = 0;
    if (!active()) { if (canvas) canvas.hidden = true; return; }
    init(); canvas.hidden = false;
    if (document.hidden || !ctx) return;
    dirty = true; paint(0); if (moving()) frame = requestAnimationFrame(tick);
  }
  function invalidate() { dirty = true; if (active() && !moving()) refresh(); }
  addEventListener('atlas-appearance-change', refresh);
  addEventListener('atlas-snow-clear', () => { fields.clear(); elapsed = 0; refresh(); });
  addEventListener('resize', refresh);
  addEventListener('scroll', invalidate, { passive: true, capture: true });
  document.addEventListener('visibilitychange', refresh); reduced.addEventListener('change', refresh);
  new MutationObserver(invalidate).observe(document.querySelector('main'), { childList: true, subtree: true });
  new MutationObserver(refresh).observe(document.getElementById('accountMenu'), { attributes: true, attributeFilter: ['hidden', 'class', 'style'] });
  document.addEventListener('focusin', invalidate);
  new MutationObserver(refresh).observe(root, { attributes: true, attributeFilter: ['data-theme'] });
  refresh();
})();
