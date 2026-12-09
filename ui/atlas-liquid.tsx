import React from 'react';
import {createRoot, type Root} from 'react-dom/client';
import {GlassButton} from './vendor/liquid-glass/glass-button';
import {GlassCard} from './vendor/liquid-glass/glass-card';
import {GlassTabs} from './vendor/liquid-glass/glass-tabs';
import {GlassSelect} from './vendor/liquid-glass/glass-select';
import {GlassInput} from './vendor/liquid-glass/glass-input';
import {GlassLayer} from './vendor/liquid-glass/glass-layer';
import {Switch} from './vendor/liquid-glass/controls/Switch';
import {setGlassTempo} from './vendor/liquid-glass/engine';

// Adapt existing Atlas controls without changing their data access or action handlers.
// Each island is disposable: the classic DOM remains the source of truth.
type Entry={host:HTMLElement;root:Root;originals:HTMLElement[];signature:string;kind:string};
const entries=new Map<HTMLElement,Entry>();
const html=document.documentElement;
const active=()=>html.dataset.designSystem==='liquid';
const dark=()=>html.dataset.theme==='dark';
const blur=()=>html.dataset.glassClarity==='blur'?3:0;
const reduced=matchMedia('(prefers-reduced-motion: reduce)');
const reducedTransparency=matchMedia('(prefers-reduced-transparency: reduce)');
const routes=['overview','files','runs','assets','cluster','guide'];
let wallpaper:HTMLDivElement|null=null, frame=0, refreshing=false;
setGlassTempo('quick');

function destroy(key:HTMLElement,entry:Entry){
  // A data refresh may already have detached an island. React still owns its children.
  try{entry.root.unmount();}catch{/* Parent was replaced by Atlas's keyed renderer. */}
  if(entry.host.hasAttribute('data-liquid-island'))entry.host.remove();
  entry.originals.forEach(el=>el.removeAttribute('data-liquid-native'));
  key.classList.remove('atlas-liquid-control');
  entries.delete(key);
}
function island(key:HTMLElement,kind:string,originals:HTMLElement[],signature:string,render:()=>React.ReactNode){
  let entry=entries.get(key);
  if(entry&&(!entry.host.isConnected||entry.kind!==kind||!entry.host.hasAttribute('data-liquid-island'))){destroy(key,entry);entry=undefined;}
  if(!entry){
    const host=document.createElement(kind==='layer'?'span':'div');
    host.dataset.liquidIsland=kind;
    host.className=kind==='layer'?'atlas-liquid-surface':kind==='nav'?'liquid-nav-slot':kind==='tabs'?'atlas-liquid-tabs':kind==='select'?'atlas-liquid-select':kind==='input'?'atlas-liquid-input':kind==='stat'?'liquid-stat-slot':'atlas-liquid-switch';
    if(['select','input','stat','switch'].includes(kind))key.after(host);else key.append(host);
    if(kind==='layer'){key.classList.add('atlas-liquid-control');host.setAttribute('data-glass-host','');}
    entry={host,root:createRoot(host),originals,signature:'',kind};entries.set(key,entry);
  }
  entry.originals=originals;
  originals.forEach(el=>el.setAttribute('data-liquid-native',''));
  const full=signature+'|'+html.dataset.theme+'|'+blur()+'|'+reducedTransparency.matches+'|'+(innerWidth<700)+'|'+reduced.matches;
  if(entry.signature!==full){entry.signature=full;entry.root.render(render());}
}
function nativeChildren(el:HTMLElement){return [...el.children].filter((node):node is HTMLButtonElement=>node instanceof HTMLButtonElement);}
function change(el:HTMLSelectElement|HTMLInputElement,value:string|boolean){
  if(typeof value==='boolean')(el as HTMLInputElement).checked=value;else el.value=value;
  el.dispatchEvent(new Event('change',{bubbles:true}));schedule();
}
function restore(){
  for(const [key,entry] of [...entries])destroy(key,entry);
  wallpaper?.remove();wallpaper=null;
  document.querySelectorAll('[data-liquid-native]').forEach(el=>el.removeAttribute('data-liquid-native'));
  html.removeAttribute('data-liquid-ready');
}
function refresh(){
  frame=0;if(refreshing)return;refreshing=true;
  try{
    if(!active()){restore();return;}
    if(!wallpaper){wallpaper=document.createElement('div');wallpaper.className='atlas-liquid-wallpaper';wallpaper.setAttribute('aria-hidden','true');document.body.prepend(wallpaper);}
    for(const [key,entry] of [...entries])if(!key.isConnected||!entry.host.isConnected)destroy(key,entry);
    const nav=document.getElementById('nav')!;
    const links=nativeChildren(nav);
    island(nav,'nav',links,links.map(e=>e.textContent+e.getAttribute('aria-current')).join('|'),()=>
      <div className="liquid-nav">{links.map((el,index)=><GlassButton key={el.textContent} asChild size={innerWidth<700?'sm':'md'} material={el.hasAttribute('aria-current')?'tinted':'clear'} pull={false} tint={.22}>
        <a href={'#'+routes[Number(el.dataset.page??index)]} aria-current={el.hasAttribute('aria-current')?'page':undefined} onClick={event=>{event.preventDefault();el.click();}}>{el.textContent}</a>
      </GlassButton>)}</div>);
    document.querySelectorAll<HTMLElement>('.atlas-home .summary>.stat').forEach((el,index)=>{
      const label=el.querySelector('.metric-label')?.textContent||el.querySelector('small')?.textContent||'';
      const value=el.querySelector('strong')?.textContent||'—';const hint=el.querySelector('small:last-child')?.textContent||'';
      island(el,'stat',[el],label+value+hint,()=>
        <GlassCard blur={blur()} tint={reducedTransparency.matches?1:dark()?.48:.54} className="atlas-liquid-card" role="button" tabIndex={0} aria-label={el.getAttribute('aria-label')||label} onClick={()=>el.click()} onKeyDown={e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();el.click();}}}>
          <span className="liquid-stat-label"><i style={{'--stat-color':['#64aaff','#43c697','#eab363','#ad8ded'][index]} as React.CSSProperties}/>{label}</span><strong>{value}</strong><small>{hint}</small>
        </GlassCard>);
    });
    document.querySelectorAll<HTMLElement>('.studio-switch').forEach(el=>{
      if(el.closest('[data-liquid-island]'))return;
      const choices=nativeChildren(el);if(choices.length<2||choices.length>6)return;
      const selected=choices.findIndex(b=>b.getAttribute('aria-pressed')==='true');
      const signature=choices.map(b=>b.textContent+'|'+b.getAttribute('aria-pressed')+'|'+b.disabled).join(';');
      island(el,'tabs',choices,signature,()=> <GlassTabs aria-label={el.getAttribute('aria-label')||'显示方式'} size="sm" value={String(selected)} options={choices.map((b,i)=>({value:String(i),label:b.textContent}))} onValueChange={v=>{const choice=choices[Number(v)];if(choice&&!choice.disabled)choice.click();schedule();}}/>);
    });
    document.querySelectorAll<HTMLSelectElement>('#settingsDialog select').forEach(el=>{
      const label=document.querySelector<HTMLLabelElement>(`label[for="${el.id}"]`)?.textContent||'选择';
      const signature=el.value+'|'+el.disabled+'|'+el.innerHTML;
      island(el,'select',[el],signature,()=> <GlassSelect label={label} value={el.value} disabled={el.disabled} options={[...el.options].map(o=>({value:o.value,label:o.textContent,disabled:o.disabled}))} onValueChange={v=>{if(v!==null)change(el,v);}}/>);
    });
    document.querySelectorAll<HTMLInputElement>('#finder>input[name=q],#assetFinder>input[name=q]').forEach(el=>{
      island(el,'input',[el],el.value+el.placeholder,()=> <GlassInput size="lg" value={el.value} placeholder={el.placeholder} aria-label={el.getAttribute('aria-label')||el.placeholder} clearLabel="清除搜索" blur={blur()} className="w-full" onValueChange={(value)=>{el.value=value;el.dispatchEvent(new Event('input',{bubbles:true}));schedule();}}/>);
    });
    for(const id of ['snowMotion','snowSettle','stationSpin','blackHoleMotion']){
      const input=document.getElementById(id) as HTMLInputElement;
      const label=input.closest('label')!;
      island(label,'switch',[label],String(input.checked),()=> <Switch checked={input.checked} onChange={v=>change(input,v)} theme={dark()?'dark':'light'} label={id==='snowMotion'?'飘雪动画':id==='stationSpin'?'空间站旋转':id==='blackHoleMotion'?'吸积盘流动':'组件积雪'} size="sm"/>);
    }
    const controlSelector='button.outline,button.chip,button.tab,button.primary,#settingsClose,#appearanceReset,#snowClear,.appearance-section>summary,#accountMenu';
    document.querySelectorAll<HTMLElement>(controlSelector).forEach(el=>{
      if(el.closest('[data-liquid-island]')||el.hasAttribute('data-liquid-native'))return;
      const isMenu=el.id==='accountMenu';
      island(el,'layer',[],el.textContent+'|'+el.getAttribute('disabled')+'|'+el.getAttribute('aria-pressed'),()=>
        <GlassLayer material="clear" tint={reducedTransparency.matches?1:isMenu?.88:.35} blur={blur()} except=".atlas-liquid-control" pull={false} swell={!isMenu&&!reduced.matches} trigger={isMenu?undefined:'button,summary'} disabled={(el as HTMLButtonElement).disabled} />);
    });
    html.dataset.liquidReady='true';
  }finally{refreshing=false;}
}
function schedule(){if(!frame)frame=requestAnimationFrame(refresh);}
const observer=new MutationObserver(records=>{
  if(records.some(r=>!(r.target instanceof Element?r.target:r.target.parentElement)?.closest('[data-liquid-island]')))schedule();
});
observer.observe(document.body,{childList:true,subtree:true,attributes:true,attributeFilter:['aria-pressed','aria-current','disabled','hidden']});
new MutationObserver(schedule).observe(html,{attributes:true,attributeFilter:['data-design-system','data-theme','data-glass-clarity']});
window.addEventListener('atlas-appearance-change',schedule);
window.addEventListener('resize',schedule,{passive:true});
document.addEventListener('change',schedule);
document.addEventListener('toggle',schedule,true);
reduced.addEventListener('change',schedule);reducedTransparency.addEventListener('change',schedule);
schedule();
