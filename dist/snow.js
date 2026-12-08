/* Solid, lit snow follows each exposed surface's actual CSS corner geometry.
   Powder compacts inward; joined panels and navigation never receive a snow seam. */
(() => {
  'use strict';
  const root = document.documentElement, reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const BINS = 96, MAX_DEPTH = 30;
  let canvas, ctx, width = 0, height = 0, ratio = 1, frame = 0, last = 0, elapsed = 0;
  let canvasBounds;
  let dirty = true, measuredAt = -1, flakes = [], surfaces = [], protectedAreas = [], headerBottom = 0;
  const fields = new Map(), sprites = [];
  const active = () => root.dataset.weather === 'snow';
  const moving = () => root.dataset.snowMotion !== 'false' && !reduced.matches;
  const settling = () => root.dataset.snowSettle !== 'false';
  const noise = (x, seed) => { const v = Math.sin(x * 127.1 + seed * 311.7) * 43758.5453; return v - Math.floor(v); };
  const smoothNoise = (x, seed) => { const i = Math.floor(x), f = x - i, t = f * f * (3 - 2 * f); return noise(i, seed) * (1 - t) + noise(i + 1, seed) * t; };
  const clamp = (v, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, v));
  const smooth = v => { const t = clamp(v); return t * t * (3 - 2 * t); };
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
    // Scrollbar gutters can resize the fixed overlay without a window resize.
    new ResizeObserver(refresh).observe(canvas);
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
    const nextRatio = Math.max(2, Math.min(devicePixelRatio || 1, 3));
    const bounds = canvas.getBoundingClientRect();
    if (!bounds.width || !bounds.height) return;
    const viewportChanged = width !== innerWidth || height !== innerHeight;
    if (viewportChanged || ratio !== nextRatio || !canvasBounds
      || bounds.width !== canvasBounds.width || bounds.height !== canvasBounds.height
      || bounds.left !== canvasBounds.left || bounds.top !== canvasBounds.top) {
      width = innerWidth; height = innerHeight; ratio = nextRatio;
      canvasBounds = bounds;
      canvas.width = Math.round(bounds.width * ratio); canvas.height = Math.round(bounds.height * ratio);
      const scaleX = canvas.width / bounds.width, scaleY = canvas.height / bounds.height;
      // DOM rectangles use viewport coordinates. Map those to the actual canvas
      // box, which can be narrower or offset by a native scrollbar/gutter.
      ctx.setTransform(scaleX, 0, 0, scaleY, -bounds.left * scaleX, -bounds.top * scaleY);
      if (viewportChanged || !flakes.length) flakes = Array.from({ length: Math.min(150, Math.round(width * height / 9000)) }, () => spawn(true));
    }
    headerBottom = Math.max(0, document.querySelector('body>header').getBoundingClientRect().bottom);
    surfaces = [];
    document.querySelectorAll('main .surface, main .summary, .atlas-home .head, .atlas-liquid-card').forEach((element, index) => {
      // The cover and home statistics form one component, not two exposed ledges.
      if (element.matches('.atlas-home .summary')) return;
      const r = element.getBoundingClientRect();
      if (r.width < 80 || r.height < 30 || r.bottom < headerBottom || r.top > height || r.right < 0 || r.left > width) return;
      const style = getComputedStyle(element);
      const radii = ['TopLeft', 'TopRight', 'BottomRight', 'BottomLeft'].map(corner => {
        const values = style['border' + corner + 'Radius'].split(' ');
        const length = (v, span) => parseFloat(v) * (v.endsWith('%') ? span / 100 : 1) || 0;
        return { x: length(values[0], r.width), y: length(values[1] || values[0], r.height) };
      });
      const scale = Math.min(1, r.width / (radii[0].x + radii[1].x || 1), r.width / (radii[3].x + radii[2].x || 1),
        r.height / (radii[0].y + radii[3].y || 1), r.height / (radii[1].y + radii[2].y || 1));
      radii.forEach(p => { p.x *= scale; p.y *= scale; });
      const heading = element.querySelector('h1,h2,h3,.metric-label,.liquid-stat-label');
      const clearance = heading ? Math.max(0, heading.getBoundingClientRect().top - r.top - 8) : Infinity;
      surfaces.push({ x: r.left, y: r.top, width: r.width, height: r.height,
        radii, clearance, inset: Math.max(1, parseFloat(style.borderTopWidth) || 0), field: fieldFor(element, index) });
    });
    protectedAreas = [];
    for (const el of document.querySelectorAll('#accountMenu:not([hidden]), [role=menu]:not([hidden]), [role=listbox]:not([hidden]), main button, main select, main input, main textarea, main h1, main h2, main h3, main .metric-label, main .stat strong, main .stat small, .liquid-stat-label, .atlas-liquid-card strong, .atlas-liquid-card small, main #cover-meta, main .head .right')) {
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
    const { field: f, width: span, radii, inset } = surface;
    const tileHeight = Math.min(surface.height, Math.max(radii[0].y, radii[1].y) + MAX_DEPTH + 4);
    const w = Math.ceil(span * ratio), h = Math.ceil(tileHeight * ratio), version = Math.floor(elapsed * 2);
    const geometry = JSON.stringify([span, tileHeight, radii, inset, ratio, surface.clearance]);
    if (f.version === version && f.geometry === geometry && f.light === light) return f.tile;
    const tile = f.tile; tile.width = w; tile.height = h;
    const c = tile.getContext('2d'); if (!c) return tile;
    const image = c.createImageData(w, h), pixels = image.data;
    const grain = (x, y) => f.grain[((y & 63) * 256 + (x & 255))];
    const microRelief = (x, y) => {
      const ix = Math.floor(x), iy = Math.floor(y), tx = smooth(x - ix), ty = smooth(y - iy);
      return (grain(ix, iy) * (1 - tx) + grain(ix + 1, iy) * tx) * (1 - ty)
        + (grain(ix, iy + 1) * (1 - tx) + grain(ix + 1, iy + 1) * tx) * ty;
    };
    // Geometry carries the broad drifts. Fine grain changes illumination, never
    // the opacity of the body: translucent coarse noise reads as smoke.
    for (let px = 0; px < w; px++) {
      const x = (px + .5) / ratio;
      const position = clamp(x / span) * (BINS - 1), i = Math.floor(position), j = Math.min(BINS - 1, i + 1), t = smooth(position - i);
      const loose = f.loose[i] * (1 - t) + f.loose[j] * t, packed = f.packed[i] * (1 - t) + f.packed[j] * t;
      const corner = x < radii[0].x ? radii[0] : span - x < radii[1].x ? radii[1] : null;
      const edgeDistance = x < radii[0].x ? x : span - x;
      const normalY = corner?.x ? Math.sqrt(Math.max(0, 1 - (1 - edgeDistance / corner.x) ** 2)) : 1;
      const top = (corner ? corner.y * (1 - normalY) : 0) + inset;
      // Steep sides hold less snow, and the whole layer follows the ellipse.
      const exposure = normalY ** 2 * smooth(Math.min(x, span - x) / 7);
      const limit = Math.max(0, Math.min(MAX_DEPTH - 2, surface.clearance - top));
      const depth = limit * (1 - Math.exp(-(packed * 1.55 + loose * 2.5) / Math.max(.1, limit))) * exposure;
      if (depth < .06) continue;
      const ripple = (smoothNoise(x / 19, f.seed + 7) - .5) * Math.min(1.3, depth * .15)
        + (smoothNoise(x / 2.1, f.seed + 9) - .5) * Math.min(.35, depth * .08);
      const bottom = top + Math.max(.06, depth + ripple);
      for (let py = Math.max(0, Math.floor((top - 1) * ratio)); py < Math.min(h, Math.ceil((bottom + 1.5) * ratio)); py++) {
        const y = (py + .5) / ratio, fraction = clamp((y - top) / Math.max(.1, depth));
        const coverage = clamp((y - top) * ratio + .5) * clamp((bottom - y) * ratio + .5);
        const offset = (py * w + px) * 4;
        if (coverage > 0) {
          const crystal = grain(Math.floor(x * 2), Math.floor(y * 2));
          const micro = (crystal - .5) * 11 + (microRelief(x / 1.3, y / 1.3) - .5) * 10;
          const sparkle = crystal > .985 ? 7 : 0;
          // A lit upper face and a compact, cool lower lip establish volume.
          const shade = Math.pow(fraction, 3.5) * 43;
          const relief = (smoothNoise(x / 36 + fraction * .25, f.seed + 14) - .5) * 4;
          pixels[offset] = 241 - shade + micro + relief + sparkle;
          pixels[offset + 1] = 246 - shade * .78 + micro + relief + sparkle;
          pixels[offset + 2] = 249 - shade * .52 + micro + relief + sparkle;
          pixels[offset + 3] = Math.round(coverage * 255);
        } else if (y > bottom && y < bottom + 1.2) {
          // Narrow contact shadow, not a blurred halo around the snow.
          pixels[offset] = 29; pixels[offset + 1] = 44; pixels[offset + 2] = 63;
          pixels[offset + 3] = Math.round((1 - (y - bottom) / 1.2) * (light ? 48 : 65) * clamp(depth / 3));
        }
      }
    }
    c.putImageData(image, 0, 0);
    f.version = version; f.geometry = geometry; f.light = light; return tile;
  }
  function paint(dt) {
    if (!ctx) return;
    if (dirty || elapsed - measuredAt > .5) measure();
    ctx.clearRect(0, 0, width, height);
    ctx.save(); ctx.beginPath(); ctx.rect(0, headerBottom, width, height - headerBottom); ctx.clip();
    const light = root.dataset.theme !== 'dark';
    if (settling()) for (const surface of surfaces) {
      if (dt) evolve(surface.field, dt);
      ctx.save(); ctx.beginPath(); ctx.roundRect(surface.x, surface.y, surface.width, surface.height, surface.radii); ctx.clip();
      const tile = depositTile(surface, light);
      ctx.drawImage(tile, surface.x, surface.y, tile.width / ratio, tile.height / ratio); ctx.restore();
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
