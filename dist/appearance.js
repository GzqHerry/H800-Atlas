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
      ['interstellar', '永恒号', '星际穿越 · 三维深空航行', 'interstellar'],
      ['gargantua', '卡冈图雅', '星际穿越 · 黑洞与吸积盘', 'black-hole']
    ] },
    { id: 'weather', key: 'h800-weather', label: '天气特效', fallback: 'none', options: [
      ['none', '无', '只展示场景，不添加天气', 'weather-clear'], ['snow', '大雪', '可搭配任意基地场景', 'weather-snow']
    ] }
  ];
  const read = (key, fallback) => { try { return localStorage.getItem(key) ?? fallback; } catch { return fallback; } };
  const state = {};
  function load() {
    state.designSystem = read('h800-design-system', 'atlas') === 'liquid' ? 'liquid' : 'atlas';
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
    state.glassClarity = read('h800-glass-clarity', 'clear') === 'blur' ? 'blur' : 'clear';
    state.stationSpin = read('h800-station-spin', 'true') !== 'false';
    state.blackHoleMotion = read('h800-black-hole-motion', 'true') !== 'false';
  }
  function save(key, value) {
    try { localStorage.setItem(key, String(value)); }
    catch { document.getElementById('appearanceStorage').textContent = '当前浏览器无法保存，选择仅在此页面生效。'; }
  }
  const host = document.getElementById('skinCategories');
  host.innerHTML = groups.map((group, i) => `<fieldset class="skin-group"><legend><span>0${i + 1}</span>${group.label}</legend><div class="skin-options">${group.options.map(([value, label, detail, preview]) => `<label class="skin-choice"><input type="radio" name="${group.id}" value="${value}"><span class="skin-option-body"><span class="skin-preview preview-${preview}" aria-hidden="true"><i></i></span><span class="skin-option-label">${label}<span class="skin-check" aria-hidden="true">✓</span></span><small>${detail}</small></span></label>`).join('')}</div>${group.id === 'skin' ? '<div class="skin-extra" id="skyCityRow" hidden><label for="skyCity">观星城市</label><select id="skyCity" class="theme" aria-describedby="skyNote"></select><p id="skyNote">朝北仰望，白天星光渐隐，夜晚显现。不含天气与光污染。</p></div>' : group.id === 'weather' ? '<div class="skin-extra snow-options" id="snowOptions" hidden><label><input type="checkbox" id="snowMotion">飘雪动画</label><label><input type="checkbox" id="snowSettle">组件积雪</label><button type="button" class="link" id="snowClear">清除积雪</button><p id="snowMotionNote">雪在表面逐渐堆积、压实并向内沉积，菜单与操作区域保持清晰。</p></div>' : ''}</fieldset>`).join('');
  host.querySelector('input[name="components"]').closest('fieldset').insertAdjacentHTML('beforeend', '<div class="skin-extra" id="glassClarityRow" hidden><label for="glassClarity">背景清晰度</label><select id="glassClarity" class="theme" aria-describedby="glassClarityNote"><option value="clear">清晰</option><option value="blur">模糊</option></select><p id="glassClarityNote">清晰保留星空细节，模糊呈现磨砂玻璃效果。</p></div>');
  const glassClaritySelect = document.getElementById('glassClarity');
  host.querySelector('input[name="atlasTheme"]').closest('fieldset').insertAdjacentHTML('beforeend', '<div class="skin-extra snow-options" id="stationSpinRow" hidden><label><input type="checkbox" id="stationSpin">空间站旋转</label><p id="stationSpinNote"></p><p id="stationModelCredit">3D 模型：<a href="https://sketchfab.com/3d-models/interstellar-endurance-high-fidelity-e6c8117c8a994e0e9550f81b2ee8b6fc" target="_blank" rel="noopener noreferrer">devPilot</a> · <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noopener noreferrer">CC BY 4.0</a></p></div>');
  host.querySelector('input[name="atlasTheme"]').closest('fieldset').insertAdjacentHTML('beforeend', '<div class="skin-extra snow-options" id="blackHoleMotionRow" hidden><label><input type="checkbox" id="blackHoleMotion">吸积盘流动</label><p id="blackHoleNote"></p></div>');
  const sectionLabels = ['背景与星空', '材质与清晰度', '封面场景', '天气与动效'];
  for (const [index, fieldset] of [...host.querySelectorAll('.skin-group')].entries()) {
    const details = document.createElement('details');
    details.className = 'appearance-section'; details.name = 'atlas-customization';
    details.dataset.appearanceGroup = groups[index].id;
    details.innerHTML = `<summary><span>${sectionLabels[index]}</span><small class="appearance-selection"></small><span class="appearance-chevron" aria-hidden="true">⌄</span></summary>`;
    fieldset.before(details); details.append(fieldset);
    fieldset.setAttribute('aria-label', sectionLabels[index]);
  }
  host.insertAdjacentHTML('afterbegin', `<fieldset class="design-system-group"><legend>整体主题</legend><p>选择整套界面语言，再按需调整细节。</p><div class="design-system-options">
    <label class="skin-choice"><input type="radio" name="designSystem" value="atlas"><span class="design-system-card"><span class="design-preview design-preview-atlas" aria-hidden="true"><i></i><b></b><em></em></span><span class="design-system-title">Atlas 经典<span class="skin-check" aria-hidden="true">✓</span></span><small>熟悉的工作台 · 自由搭配材质</small></span></label>
    <label class="skin-choice"><input type="radio" name="designSystem" value="liquid"><span class="design-system-card"><span class="design-preview design-preview-liquid" aria-hidden="true"><i></i><b></b><em></em></span><span class="design-system-title">Liquid Glass<span class="skin-check" aria-hidden="true">✓</span></span><small>液态控件 · 折射光感 · 全站主题</small></span></label>
    </div><p class="design-system-note" id="designSystemNote" role="status"></p></fieldset><div class="appearance-custom-heading"><h3>个性化细节</h3><small>按需展开</small></div>`);
  document.querySelector('#settingsDialog>.appearance-note').textContent = '先选择整体主题，背景、封面与天气可以继续独立搭配。';
  document.getElementById('appearanceReset').textContent = '恢复经典默认';
  const citySelect = document.getElementById('skyCity');
  for (const [value, [name]] of Object.entries(cities)) citySelect.add(new Option(name, value));
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  function updateStationNote() {
    document.getElementById('stationSpinNote').textContent = root.dataset.stationRenderer === 'fallback'
      ? '当前设备无法显示 3D，已保留静态空间站贴图。'
      : reduced.matches ? '系统已开启减少动态效果，三维空间站暂时静止。'
      : '三维永恒号绕自身轴线旋转，舱段与光影随角度自然变化。';
  }
  document.addEventListener('atlas-station-status', updateStationNote);
  function updateBlackHoleNote() {
    document.getElementById('blackHoleNote').textContent = root.dataset.blackHoleRenderer === 'fallback'
      ? '当前设备使用静态黑洞场景。' : reduced.matches ? '系统已开启减少动态效果，吸积盘暂时静止。'
      : '光线绕过黑洞，形成上下光弧；吸积盘缓慢流动。';
  }
  document.addEventListener('atlas-black-hole-status', updateBlackHoleNote);
  function apply() {
    root.dataset.designSystem = state.designSystem;
    for (const group of groups) {
      root.dataset[group.id] = group.id === 'components' && state.designSystem === 'liquid' ? 'liquid' : state[group.id];
      for (const input of host.querySelectorAll(`input[name="${group.id}"]`)) input.checked = input.value === state[group.id];
      const details = host.querySelector(`[data-appearance-group="${group.id}"]`);
      details.querySelector('.appearance-selection').textContent = group.id === 'components' && state.designSystem === 'liquid' ? `Liquid Glass · ${state.glassClarity === 'blur' ? '模糊' : '清晰'}` : group.options.find(option => option[0] === state[group.id])[1];
    }
    for (const input of host.querySelectorAll('input[name="designSystem"]')) input.checked = input.value === state.designSystem;
    document.getElementById('designSystemNote').textContent = state.designSystem === 'liquid' ? 'Liquid Glass 已应用到导航、筛选、操作与设置。你的背景、封面和天气继续保留。' : '经典布局与组件风格。切换主题不会清除你的个性化设置。';
    host.querySelector('[data-appearance-group="components"] .skin-options').hidden = state.designSystem === 'liquid';
    root.dataset.skyCity = state.skyCity;
    root.dataset.snowMotion = String(state.snowMotion);
    root.dataset.snowSettle = String(state.snowSettle);
    root.dataset.glassClarity = state.glassClarity;
    root.dataset.stationSpin = String(state.stationSpin);
    document.getElementById('stationSpinRow').hidden = state.atlasTheme !== 'interstellar';
    document.getElementById('stationSpin').checked = state.stationSpin;
    updateStationNote();
    root.dataset.blackHoleMotion = String(state.blackHoleMotion);
    document.getElementById('blackHoleMotionRow').hidden = state.atlasTheme !== 'gargantua';
    document.getElementById('blackHoleMotion').checked = state.blackHoleMotion;
    updateBlackHoleNote();
    glassClaritySelect.value = state.glassClarity;
    document.getElementById('glassClarityRow').hidden = state.components !== 'glass' && state.designSystem !== 'liquid';
    citySelect.value = state.skyCity;
    document.getElementById('skyCityRow').hidden = state.skin !== 'sky';
    document.getElementById('snowOptions').hidden = state.weather !== 'snow';
    document.getElementById('snowMotion').checked = state.snowMotion;
    document.getElementById('snowSettle').checked = state.snowSettle;
    document.getElementById('snowMotionNote').textContent = reduced.matches ? '系统已开启减少动态效果：暂停飘雪与积累，保留场景和已有积雪。' : '雪在表面逐渐堆积、压实并向内沉积，菜单与操作区域保持清晰。';
    window.dispatchEvent(new Event('atlas-appearance-change'));
  }
  host.addEventListener('change', event => {
    const input = event.target, group = groups.find(item => item.id === input.name);
    if (group) { state[group.id] = input.value; save(group.key, input.value); }
    else if (input.name === 'designSystem') { state.designSystem = input.value; save('h800-design-system', input.value); }
    else if (input === citySelect) { state.skyCity = input.value; save('h800-sky-city', input.value); }
    else if (input === glassClaritySelect) { state.glassClarity = input.value; save('h800-glass-clarity', input.value); }
    else if (input.id === 'blackHoleMotion') { state.blackHoleMotion = input.checked; save('h800-black-hole-motion', input.checked); }
    else if (input.id === 'stationSpin') { state.stationSpin = input.checked; save('h800-station-spin', input.checked); }
    else if (input.id === 'snowMotion' || input.id === 'snowSettle') {
      state[input.id] = input.checked;
      save(input.id === 'snowMotion' ? 'h800-snow-motion' : 'h800-snow-settle', input.checked);
    }
    apply();
  });
  document.getElementById('snowClear').onclick = () => window.dispatchEvent(new Event('atlas-snow-clear'));
  document.getElementById('appearanceReset').onclick = () => {
    state.designSystem = 'atlas'; save('h800-design-system', 'atlas');
    for (const group of groups) { state[group.id] = group.fallback; save(group.key, group.fallback); }
    apply();
  };
  const keys = [...groups.map(group => group.key), 'h800-sky-city', 'h800-snow-motion', 'h800-snow-settle', 'h800-glass-clarity', 'h800-design-system', 'h800-station-spin', 'h800-black-hole-motion'];
  addEventListener('storage', event => { if (!event.key || keys.includes(event.key)) { load(); apply(); } });
  reduced.addEventListener('change', apply);
  const visibility = () => { root.dataset.appearancePaused = String(document.hidden); };
  document.addEventListener('visibilitychange', visibility); visibility();
  window.atlasAppearance = { cities };
  load(); apply();
})();
