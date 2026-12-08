/* Independent appearance layers. Add future options to their own group. */
(() => {
  'use strict';
  const root = document.documentElement;
  const cities = {
    beijing: ['北京', 39.9042, 116.4074], shanghai: ['上海', 31.2304, 121.4737],
    hangzhou: ['杭州', 30.2741, 120.1551], shenzhen: ['深圳', 22.5431, 114.0579],
    guangzhou: ['广州', 23.1291, 113.2644], chengdu: ['成都', 30.5728, 104.0668],
    wuhan: ['武汉', 30.5928, 114.3055], xian: ['西安', 34.3416, 108.9398]
  };
  const groups = [
    { id: 'skin', key: 'h800-skin', label: '整体背景', fallback: 'classic', options: [
      ['classic', '默认', '经典纯色背景', 'plain'], ['sky', '星空', '随城市与当前时间变化', 'stars']
    ] },
    { id: 'components', key: 'h800-components', label: '组件风格', fallback: 'default', options: [
      ['default', '默认', '清晰、实色的面板', 'solid'], ['glass', 'iOS 玻璃', '透过卡片看见背景', 'glass']
    ] },
    { id: 'atlasTheme', key: 'h800-atlas-theme', label: 'Atlas 场景', fallback: 'default', options: [
      ['default', '月球基地', '经典月球基地贴图', 'lunar'], ['mars', '火星雪原', '覆雪的火星探索基地', 'winter'],
      ['interstellar', '星际穿越', '永恒号 · 深空航行', 'interstellar']
    ] },
    { id: 'weather', key: 'h800-weather', label: '天气特效', fallback: 'none', options: [
      ['none', '无', '只展示场景，不添加天气', 'weather-clear'], ['snow', '大雪', '可搭配任意基地场景', 'weather-snow']
    ] }
  ];
  const read = (key, fallback) => { try { return localStorage.getItem(key) ?? fallback; } catch { return fallback; } };
  const state = {};
  function load() {
    const legacySnow = read('h800-atlas-theme', '') === 'snow';
    for (const group of groups) {
      let value = read(group.key, group.id === 'weather' && legacySnow ? 'snow' : group.fallback);
      if (group.id === 'atlasTheme' && value === 'snow') value = 'mars';
      state[group.id] = group.options.some(option => option[0] === value) ? value : group.fallback;
    }
    // Preserve the old Mars + snow appearance once, then save the two choices independently.
    if (legacySnow) { save('h800-weather', state.weather); save('h800-atlas-theme', state.atlasTheme); }
    const city = read('h800-sky-city', 'beijing');
    state.skyCity = Object.hasOwn(cities, city) ? city : 'beijing';
    state.snowMotion = read('h800-snow-motion', 'true') !== 'false';
    state.snowSettle = read('h800-snow-settle', 'true') !== 'false';
    state.interstellarWarp = read('h800-interstellar-warp', 'true') !== 'false';
  }
  function save(key, value) {
    try { localStorage.setItem(key, String(value)); }
    catch { document.getElementById('appearanceStorage').textContent = '当前浏览器无法保存，选择仅在此页面生效。'; }
  }
  const host = document.getElementById('skinCategories');
  host.innerHTML = groups.map((group, i) => `<fieldset class="skin-group"><legend><span>0${i + 1}</span>${group.label}</legend><div class="skin-options">${group.options.map(([value, label, detail, preview]) => `<label class="skin-choice"><input type="radio" name="${group.id}" value="${value}"><span class="skin-option-body"><span class="skin-preview preview-${preview}" aria-hidden="true"><i></i></span><span class="skin-option-label">${label}<span class="skin-check" aria-hidden="true">✓</span></span><small>${detail}</small></span></label>`).join('')}</div>${group.id === 'skin' ? '<div class="skin-extra" id="skyCityRow" hidden><label for="skyCity">观星城市</label><select id="skyCity" class="theme" aria-describedby="skyNote"></select><p id="skyNote">朝北仰望，白天星光渐隐，夜晚显现。不含天气与光污染。</p></div>' : group.id === 'atlasTheme' ? '<div class="skin-extra snow-options" id="interstellarOptions" hidden><label><input type="checkbox" id="interstellarWarp">空间扭曲</label><p id="warpNote"></p></div>' : group.id === 'weather' ? '<div class="skin-extra snow-options" id="snowOptions" hidden><label><input type="checkbox" id="snowMotion">飘雪动画</label><label><input type="checkbox" id="snowSettle">组件积雪</label><button type="button" class="link" id="snowClear">清除积雪</button><p id="snowMotionNote">雪在表面逐渐堆积、压实并向内沉积，菜单与操作区域保持清晰。</p></div>' : ''}</fieldset>`).join('');
  const citySelect = document.getElementById('skyCity');
  for (const [value, [name]] of Object.entries(cities)) citySelect.add(new Option(name, value));
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  function apply() {
    for (const group of groups) {
      root.dataset[group.id] = state[group.id];
      for (const input of host.querySelectorAll(`input[name="${group.id}"]`)) input.checked = input.value === state[group.id];
    }
    root.dataset.skyCity = state.skyCity;
    root.dataset.snowMotion = String(state.snowMotion);
    root.dataset.snowSettle = String(state.snowSettle);
    root.dataset.interstellarWarp = String(state.interstellarWarp);
    citySelect.value = state.skyCity;
    document.getElementById('skyCityRow').hidden = state.skin !== 'sky';
    document.getElementById('snowOptions').hidden = state.weather !== 'snow';
    document.getElementById('snowMotion').checked = state.snowMotion;
    document.getElementById('snowSettle').checked = state.snowSettle;
    document.getElementById('interstellarOptions').hidden = state.atlasTheme !== 'interstellar';
    document.getElementById('interstellarWarp').checked = state.interstellarWarp;
    document.getElementById('warpNote').textContent = reduced.matches ? '系统已开启减少动态效果：空间光环静止显示。' : '弯曲星光与引力光环缓慢旋转，空间站本体保持清晰。';
    document.getElementById('snowMotionNote').textContent = reduced.matches ? '系统已开启减少动态效果：暂停飘雪与积累，保留场景和已有积雪。' : '雪在表面逐渐堆积、压实并向内沉积，菜单与操作区域保持清晰。';
    window.dispatchEvent(new Event('atlas-appearance-change'));
  }
  host.addEventListener('change', event => {
    const input = event.target, group = groups.find(item => item.id === input.name);
    if (group) { state[group.id] = input.value; save(group.key, input.value); }
    else if (input === citySelect) { state.skyCity = input.value; save('h800-sky-city', input.value); }
    else if (input.id === 'interstellarWarp') { state.interstellarWarp = input.checked; save('h800-interstellar-warp', input.checked); }
    else if (input.id === 'snowMotion' || input.id === 'snowSettle') {
      state[input.id] = input.checked;
      save(input.id === 'snowMotion' ? 'h800-snow-motion' : 'h800-snow-settle', input.checked);
    }
    apply();
  });
  document.getElementById('snowClear').onclick = () => window.dispatchEvent(new Event('atlas-snow-clear'));
  document.getElementById('appearanceReset').onclick = () => {
    for (const group of groups) { state[group.id] = group.fallback; save(group.key, group.fallback); }
    apply();
  };
  const keys = [...groups.map(group => group.key), 'h800-sky-city', 'h800-snow-motion', 'h800-snow-settle', 'h800-interstellar-warp'];
  addEventListener('storage', event => { if (!event.key || keys.includes(event.key)) { load(); apply(); } });
  reduced.addEventListener('change', apply);
  const visibility = () => { root.dataset.appearancePaused = String(document.hidden); };
  document.addEventListener('visibilitychange', visibility); visibility();
  window.atlasAppearance = { cities };
  load(); apply();
})();
