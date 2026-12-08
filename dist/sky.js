/* Current north-facing sky, adapted from robot-scheduler. XHIP J2000 positions;
   approximate sidereal projection, without precession, weather or light pollution. */
(() => {
  'use strict';
  const root = document.documentElement;
  const cities = {
    beijing: ['北京', 39.9042, 116.4074],
    shanghai: ['上海', 31.2304, 121.4737],
    hangzhou: ['杭州', 30.2741, 120.1551],
    shenzhen: ['深圳', 22.5431, 114.0579],
    guangzhou: ['广州', 23.1291, 113.2644],
    chengdu: ['成都', 30.5728, 104.0668],
    wuhan: ['武汉', 30.5928, 114.3055],
    xian: ['西安', 34.3416, 108.9398]
  };
  const skinSelect = document.getElementById('skin');
  const citySelect = document.getElementById('skyCity');
  const cityRow = document.getElementById('skyCityRow');
  const note = document.getElementById('skyNote');
  const storageNote = document.getElementById('appearanceStorage');
  function read(key, fallback) {
    try { return localStorage.getItem(key) || fallback; } catch { return fallback; }
  }
  function save(key, value) {
    try { localStorage.setItem(key, value); }
    catch { storageNote.textContent = '当前浏览器无法保存设置，本次选择仅在此页面生效。'; }
  }
  let skin = read('h800-skin', 'classic') === 'sky' ? 'sky' : 'classic';
  let city = read('h800-sky-city', 'beijing');
  if (!Object.hasOwn(cities, city)) city = 'beijing';
  for (const [value, [name]] of Object.entries(cities)) citySelect.add(new Option(name, value));
  let canvas, context, caption, stars, timer, resizeFrame;
  const RAD = Math.PI / 180;
  const clock = new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', hourCycle: 'h23'
  });
  function project(east, north, up, width, height) {
    const tilt = 32 * RAD, forward = north * Math.cos(tilt) + up * Math.sin(tilt);
    if (up < 0 || forward < -.15) return null;
    const scale = Math.max(width * .48, height * .56), k = 2 * scale / (1 + forward);
    const x = width / 2 + k * east, y = height * .57 - k * (up * Math.cos(tilt) - north * Math.sin(tilt));
    return x < -10 || x > width + 10 || y < -10 || y > height + 10 ? null : { x, y };
  }
  function init() {
    if (canvas) return;
    canvas = document.createElement('canvas');
    canvas.className = 'atlas-sky'; canvas.setAttribute('aria-hidden', 'true');
    document.body.prepend(canvas);
    context = canvas.getContext('2d');
    caption = document.createElement('div'); caption.className = 'atlas-sky-caption';
    document.body.append(caption);
    try {
      stars = JSON.parse(document.getElementById('atlasSkyCatalogue').textContent);
      if (!Array.isArray(stars) || !stars.length) throw Error('Empty catalogue');
    } catch { stars = []; }
  }
  function draw() {
    if (skin !== 'sky' || document.hidden) return;
    init();
    const now = new Date(), [name, latitude, longitude] = cities[city];
    const available = context && window.SunCalc && stars.length;
    caption.textContent = `${name} · 向北望 · ${clock.format(now)}${available ? '' : ' · 星空暂不可用'}`;
    caption.title = '按当前时间与城市位置估算的星空，不含天气、云层及城市光污染。';
    if (!available) return;
    const width = innerWidth, height = innerHeight, ratio = Math.min(devicePixelRatio || 1, 2);
    if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) {
      canvas.width = Math.round(width * ratio); canvas.height = Math.round(height * ratio);
    }
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    const light = root.dataset.theme !== 'dark';
    const sun = SunCalc.getPosition(now, latitude, longitude);
    const night = Math.max(0, Math.min(1, (-sun.altitude / RAD + 1) / 13));
    const bg = context.createLinearGradient(0, 0, 0, height);
    bg.addColorStop(0, light ? '#dfe7f3' : night > .5 ? '#070d1c' : '#142236');
    bg.addColorStop(.65, light ? '#edf1f8' : '#101c30');
    bg.addColorStop(1, light ? '#e7eaf2' : night > .5 ? '#192435' : '#29394b');
    context.fillStyle = bg; context.fillRect(0, 0, width, height);
    const haze = context.createRadialGradient(width * .52, height * .9, 0, width * .52, height * .9, width * .65);
    haze.addColorStop(0, light ? 'rgba(165,180,212,.16)' : 'rgba(83,104,153,.14)');
    haze.addColorStop(1, 'rgba(80,100,155,0)');
    context.fillStyle = haze; context.fillRect(0, 0, width, height);
    const days = now.getTime() / 86400000 - 10957.5, centuries = days / 36525;
    const sidereal = (280.46061837 + 360.98564736629 * days + .000387933 * centuries ** 2 + longitude) * RAD;
    const sinLat = Math.sin(latitude * RAD), cosLat = Math.cos(latitude * RAD);
    for (const [ra, dec, mag, bv] of stars) {
      const h = sidereal - ra * RAD, d = dec * RAD;
      const up = Math.sin(d) * sinLat + Math.cos(d) * Math.cos(h) * cosLat;
      const p = project(-Math.cos(d) * Math.sin(h), Math.sin(d) * cosLat - Math.cos(d) * Math.cos(h) * sinLat, up, width, height);
      if (!p) continue;
      const brightness = Math.max(.08, Math.min(.85, 1 - mag / 7)) * night * Math.min(1, up * 5);
      if (brightness < .02) continue;
      const radius = Math.max(.45, 1.9 - mag * .23);
      const rgb = light ? '72,94,135' : bv > .8 ? '233,209,179' : bv < 0 ? '183,211,255' : '215,225,245';
      context.fillStyle = `rgba(${rgb},${brightness * (light ? .6 : .95)})`;
      context.beginPath(); context.arc(p.x, p.y, radius, 0, Math.PI * 2); context.fill();
      if (mag < 2.3) {
        const glow = context.createRadialGradient(p.x, p.y, 0, p.x, p.y, radius * 5);
        glow.addColorStop(0, `rgba(${rgb},${brightness * .18})`); glow.addColorStop(1, `rgba(${rgb},0)`);
        context.fillStyle = glow; context.fillRect(p.x - radius * 5, p.y - radius * 5, radius * 10, radius * 10);
      }
    }
    const moon = SunCalc.getMoonPosition(now, latitude, longitude), cosAlt = Math.cos(moon.altitude);
    const p = project(-Math.sin(moon.azimuth) * cosAlt, -Math.cos(moon.azimuth) * cosAlt, Math.sin(moon.altitude), width, height);
    if (p) {
      const illumination = SunCalc.getMoonIllumination(now), r = 5;
      context.save(); context.translate(p.x, p.y); context.rotate(illumination.angle - moon.parallacticAngle);
      context.fillStyle = light ? '#b8c4d6' : '#67758b';
      context.beginPath(); context.arc(0, 0, r, 0, Math.PI * 2); context.fill();
      context.fillStyle = light ? '#f9fbff' : '#d8e2ee';
      context.beginPath(); context.arc(0, 0, r, -Math.PI / 2, Math.PI / 2);
      context.ellipse(0, 0, Math.abs(1 - 2 * illumination.fraction) * r, r, 0, Math.PI / 2, -Math.PI / 2, illumination.fraction < .5);
      context.fill(); context.restore();
    }
  }
  function resume() {
    clearInterval(timer); timer = null;
    if (skin === 'sky' && !document.hidden) { draw(); timer = setInterval(draw, 30000); }
  }
  function apply() {
    root.dataset.skin = skin; skinSelect.value = skin; citySelect.value = city;
    cityRow.hidden = note.hidden = skin !== 'sky';
    if (canvas) canvas.hidden = caption.hidden = skin !== 'sky';
    resume();
  }
  skinSelect.addEventListener('change', () => { skin = skinSelect.value; save('h800-skin', skin); apply(); });
  citySelect.addEventListener('change', () => { city = citySelect.value; save('h800-sky-city', city); draw(); });
  addEventListener('storage', event => {
    if (event.key && !['h800-skin', 'h800-sky-city'].includes(event.key)) return;
    skin = read('h800-skin', 'classic') === 'sky' ? 'sky' : 'classic';
    city = read('h800-sky-city', 'beijing');
    if (!Object.hasOwn(cities, city)) city = 'beijing';
    apply();
  });
  new MutationObserver(draw).observe(root, { attributes: true, attributeFilter: ['data-theme'] });
  addEventListener('resize', () => {
    if (skin !== 'sky') return;
    cancelAnimationFrame(resizeFrame); resizeFrame = requestAnimationFrame(draw);
  });
  document.addEventListener('visibilitychange', resume);
  apply();
})();
