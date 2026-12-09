import { WebGLRenderer, Scene, OrthographicCamera, Mesh, PlaneGeometry, ShaderMaterial,
  Vector2, WebGLRenderTarget, HalfFloatType, LinearFilter, ACESFilmicToneMapping, SRGBColorSpace } from 'three';
import blackHoleStill from './assets/gargantua-preview.webp';

const vertex = `varying vec2 vUv; void main(){vUv=uv;gl_Position=vec4(position.xy,0.,1.);}`;
// A bounded Schwarzschild ray integration, with an art-directed thin disk.
// This is a cinematic approximation, not the film's Kerr/DNGR scientific renderer.
const fragment = `
varying vec2 vUv;
uniform float uTime;
uniform float uAspect;
float hash(vec3 p){p=fract(p*.1031);p+=dot(p,p.yzx+33.33);return fract((p.x+p.y)*p.z);}
float noise(vec3 p){
  vec3 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);
  return mix(mix(mix(hash(i),hash(i+vec3(1,0,0)),f.x),mix(hash(i+vec3(0,1,0)),hash(i+vec3(1,1,0)),f.x),f.y),
    mix(mix(hash(i+vec3(0,0,1)),hash(i+vec3(1,0,1)),f.x),mix(hash(i+vec3(0,1,1)),hash(i+vec3(1,1,1)),f.x),f.y),f.z);
}
vec3 disk(vec3 p){
  float r=length(p.xz), a=atan(p.z,p.x)-uTime*.36*pow(3.1/r,1.5);
  vec3 q=vec3(cos(a),sin(a),r*.52);
  float cloud=noise(q*3.2)*.66+noise(q*7.4)*.34;
  float stream=noise(vec3(cos(a)*12.,sin(a)*12.,r*5.+cloud*2.));
  float grain=noise(q*29.);
  float bands=.5+.5*sin(r*36.+cloud*9.+stream*3.)*(1.-smoothstep(.5,2.,fwidth(r)*36.));
  float fine=.5+.5*sin(r*92.+cloud*13.)*(1.-smoothstep(.5,2.,fwidth(r)*92.));
  float edge=smoothstep(3.05,3.35,r)*(1.-smoothstep(7.5,10.,r));
  float density=.12+1.8*pow(cloud,2.)+.7*pow(stream,3.)+.28*bands+.12*fine+.08*grain;
  float energy=pow(3.3/r,1.6)*edge*density;
  vec3 color=mix(vec3(1.2,.39,.12),vec3(2.5,2.05,1.52),pow(3.05/r,.9));
  return color*energy*.86;
}
vec3 acceleration(vec3 p,float h2){float r2=dot(p,p);return -1.5*h2*p/(r2*r2*sqrt(r2));}
void main(){
  // A fixed rolled camera, close enough for the upper/lower disk to leave the
  // frame. The matter rotates in 3D; the silhouette is never spun as a picture.
  vec2 uv=(vUv-vec2(.62,.46))*vec2(uAspect,1.)*6.5;
  float roll=.40;
  uv=mat2(cos(roll),-sin(roll),sin(roll),cos(roll))*uv;
  vec3 origin=vec3(0.,2.4,20.);
  vec3 forward=normalize(-origin),right=vec3(1,0,0),up=normalize(cross(right,forward));
  vec3 velocity=normalize(forward*20.+right*uv.x+up*uv.y),p=origin;
  vec3 angular=cross(p,velocity);float h2=dot(angular,angular);
  vec3 diskHit=vec3(5.,0.,0.);float found=0.,closest=20.;int crossings=0;
  for(int i=0;i<190;i++){
    float r=length(p);closest=min(closest,r);if(r<1.015 || r>38.)break;
    float dt=clamp(r*.065,.065,.85);
    vec3 acc=acceleration(p,h2);
    vec3 next=p+velocity*dt+.5*acc*dt*dt;
    velocity+=(acc+acceleration(next,h2))*.5*dt;
    if(p.y*next.y<0.){
      crossings++;if(crossings>2)break;
      vec3 hit=mix(p,next,p.y/(p.y-next.y));float radius=length(hit.xz);
      if(radius>3.05 && radius<10.){diskHit=hit;found=1.;break;}
    }
    p=next;
  }
  // Evaluate derivatives after the divergent integration loop. Fine disk bands
  // are filtered in screen space instead of flickering near the critical curve.
  vec3 radiance=disk(diskHit)*found;
  float impact=sqrt(h2), footprint=max(fwidth(impact),.012);
  // Higher-order images crowd into subpixel widths around the critical curve.
  // Fade unresolved paths instead of showing unstable isolated bright pixels.
  float resolved=smoothstep(2.598+footprint*.8,2.598+footprint*2.8,impact);
  // Foreground disk rays never approach the photon sphere. They must still
  // cross in front of the shadow, even when their impact parameter is small.
  radiance*=mix(resolved,1.,smoothstep(1.8,2.2,closest));
  gl_FragColor=vec4(radiance,1.);
}`;

// Restrained lens bloom from the actually rendered disk, rather than a flat halo.
const composite = `
varying vec2 vUv;uniform sampler2D uImage;uniform vec2 uPixel;
void main(){
  vec3 base=texture2D(uImage,vUv).rgb,glow=vec3(0.);
  for(int i=0;i<8;i++){
    float a=float(i)*.7853981634;vec2 d=vec2(cos(a),sin(a))*uPixel;
    glow+=max(texture2D(uImage,vUv+d*2.).rgb-.65,0.)*.055;
    glow+=max(texture2D(uImage,vUv+d*5.).rgb-.65,0.)*.027;
    glow+=max(texture2D(uImage,vUv+d*11.).rgb-.65,0.)*.011;
  }
  gl_FragColor=vec4(base+glow,1.);
  #include <tonemapping_fragment>
  #include <colorspace_fragment>
}`;

const root=document.documentElement, reduced=matchMedia('(prefers-reduced-motion: reduce)');
root.style.setProperty('--atlas-black-hole-preview', `url("${blackHoleStill}")`);
let mount:HTMLDivElement, renderer:WebGLRenderer, target:WebGLRenderTarget;
let scene:Scene, output:Scene, camera:OrthographicCamera, material:ShaderMaterial, finish:ShaderMaterial;
let initialized=false, failed=false, visible=true, frame=0, last=0, elapsed=0;
const active=()=>root.dataset.atlasTheme==='gargantua' && document.body.classList.contains('atlas-home');
const moving=()=>active() && visible && !document.hidden && !reduced.matches && root.dataset.blackHoleMotion!=='false';
function stop(){cancelAnimationFrame(frame);frame=0;last=0;}
function status(value:string){root.dataset.blackHoleRenderer=value;document.dispatchEvent(new Event('atlas-black-hole-status'));}
function fallback(){failed=true;stop();mount?.classList.remove('is-ready');renderer?.domElement.remove();renderer?.dispose();target?.dispose();status('fallback');}
function draw(){
  if(failed || !renderer || !active() || !visible || document.hidden)return;
  material.uniforms.uTime.value=elapsed;
  renderer.setRenderTarget(target);renderer.render(scene,camera);
  renderer.setRenderTarget(null);renderer.render(output,camera);
}
function tick(t:number){
  frame=0;if(!moving()){last=0;return;}
  if(!last || t-last>=1000/24-1){elapsed+=Math.min(last?(t-last)/1000:0,.1);last=t;draw();}
  frame=requestAnimationFrame(tick);
}
function schedule(){if(!renderer || failed)return;if(!moving()){stop();draw();}else if(!frame)frame=requestAnimationFrame(tick);}
function fit(){
  if(!renderer || failed)return;
  const {width,height}=mount.getBoundingClientRect();if(!width || !height)return;
  // Bound the expensive lens integration independently of high-DPI displays.
  const scale=Math.min(1.5,Math.max(devicePixelRatio||1,1.25),1152/width,480/height);
  const w=Math.round(width*scale),h=Math.round(height*scale);
  renderer.setSize(w,h,false);target.setSize(w,h);
  material.uniforms.uAspect.value=width/height;finish.uniforms.uPixel.value.set(1/w,1/h);draw();
}
function create(){
  initialized=true;mount=document.createElement('div');mount.className='atlas-black-hole';
  mount.setAttribute('aria-hidden','true');mount.innerHTML=`<img src="${blackHoleStill}" alt="">`;
  document.querySelector('main .head')!.append(mount);
  try{
    renderer=new WebGLRenderer({antialias:false,alpha:false,powerPreference:'low-power'});
    renderer.debug.onShaderError=()=>{throw new Error('Black-hole shader unavailable');};
    renderer.outputColorSpace=SRGBColorSpace;renderer.toneMapping=ACESFilmicToneMapping;renderer.toneMappingExposure=1.;
    if(!renderer.extensions.has('EXT_color_buffer_float'))throw new Error('HDR render target unavailable');
    mount.append(renderer.domElement);
    renderer.domElement.addEventListener('webglcontextlost',e=>{e.preventDefault();fallback();});
    target=new WebGLRenderTarget(1,1,{type:HalfFloatType,minFilter:LinearFilter,magFilter:LinearFilter,depthBuffer:false});
    camera=new OrthographicCamera(-1,1,1,-1,0,1);scene=new Scene();output=new Scene();
    material=new ShaderMaterial({vertexShader:vertex,fragmentShader:fragment,uniforms:{uTime:{value:0},uAspect:{value:2.5}},depthTest:false,depthWrite:false,toneMapped:false});
    finish=new ShaderMaterial({vertexShader:vertex,fragmentShader:composite,uniforms:{uImage:{value:target.texture},uPixel:{value:new Vector2()}},depthTest:false,depthWrite:false});
    const geometry=new PlaneGeometry(2,2);scene.add(new Mesh(geometry,material));output.add(new Mesh(geometry,finish));
    new ResizeObserver(fit).observe(mount);
    new IntersectionObserver(entries=>{visible=entries[0].isIntersecting;schedule();}).observe(mount);
    fit();mount.classList.add('is-ready');status('ready');schedule();
  }catch(error){console.warn('Atlas: black hole uses static fallback.',error);fallback();}
}
function sync(){if(!active()){stop();return;}if(!initialized)create();else{fit();schedule();}}
window.addEventListener('atlas-appearance-change',sync);
document.addEventListener('visibilitychange',schedule);
new MutationObserver(sync).observe(document.body,{attributes:true,attributeFilter:['class']});
reduced.addEventListener('change',schedule);window.addEventListener('pagehide',stop);window.addEventListener('pageshow',sync);
sync();
