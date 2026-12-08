import { AmbientLight, Box3, DirectionalLight, Group, Mesh, PCFSoftShadowMap,
  PerspectiveCamera, Scene, SRGBColorSpace, ACESFilmicToneMapping, TextureLoader, Vector3, WebGLRenderer } from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
// Atlas disallows WASM compilation. This small model is decoded once with the
// upstream pure-JS decoder; do not relax the gateway CSP to load a decorative scene.
import { MeshoptDecoder } from './node_modules/meshoptimizer/meshopt_decoder_reference.js';
import modelData from './assets/endurance.glb';

// devPilot's actual volumetric Endurance model. See docs/endurance-3d.md.
// The source ring lies in YZ. X is its axle, not the screen normal.
const root = document.documentElement;
const reduced = matchMedia('(prefers-reduced-motion: reduce)');
const main = document.querySelector('main')!;
let renderer: WebGLRenderer | undefined, scene: Scene, camera: PerspectiveCamera;
let mount: HTMLDivElement | undefined, head: HTMLElement | undefined, rotor: Group;
let pending: Promise<void> | undefined, failed = false, visible = true;
let frame = 0, last = 0, angle = Math.PI * .12, resize: ResizeObserver, intersection: IntersectionObserver;

function status(value: string) {
  if (root.dataset.stationRenderer === value) return;
  root.dataset.stationRenderer = value;
  document.dispatchEvent(new Event('atlas-station-status'));
}
function active() {
  return root.dataset.atlasTheme === 'interstellar' && document.body.classList.contains('atlas-home');
}
function moving() {
  return active() && visible && !document.hidden && root.dataset.stationSpin !== 'false' && !reduced.matches;
}
function stop() { cancelAnimationFrame(frame); frame = 0; last = 0; }
function draw() {
  if (!renderer || !rotor || !mount || !active() || !visible || document.hidden) return;
  rotor.rotation.x = angle;
  renderer.render(scene, camera);
}
function tick(time: number) {
  frame = 0;
  if (!moving()) { last = 0; return; }
  // Cap frame rate to 30fps. Never catch up after a suspended tab or long task.
  if (!last || time - last >= 1000 / 30 - 1) {
    angle = (angle + Math.min(last ? (time - last) / 1000 : 0, .1) * Math.PI * 2 / 60) % (Math.PI * 2);
    last = time; draw();
  }
  frame = requestAnimationFrame(tick);
}
function schedule() {
  if (!renderer || !rotor) return;
  if (!moving()) { stop(); draw(); }
  else if (!frame) { last = 0; frame = requestAnimationFrame(tick); }
}
function fit() {
  if (!renderer || !mount) return;
  const { width, height } = mount.getBoundingClientRect();
  if (!width || !height) return;
  renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 2));
  renderer.setSize(width, height, false);
  camera.aspect = width / height; camera.updateProjectionMatrix();
  draw();
}
function fallback() {
  failed = true; stop();
  head?.removeAttribute('data-station-ready');
  mount?.remove(); resize?.disconnect(); intersection?.disconnect();
  renderer?.dispose(); renderer = undefined;
  status('fallback');
}
async function create() {
  status('loading');
  try {
    mount = document.createElement('div'); mount.className = 'atlas-station-3d';
    mount.setAttribute('aria-hidden', 'true');
    // Construction can fail when WebGL is disabled. The existing photo stays visible.
    renderer = new WebGLRenderer({ alpha: true, antialias: true, powerPreference: 'low-power' });
    renderer.setClearColor(0x000000, 0);
    renderer.outputColorSpace = SRGBColorSpace;
    renderer.toneMapping = ACESFilmicToneMapping; renderer.toneMappingExposure = 1.15;
    renderer.shadowMap.enabled = true; renderer.shadowMap.type = PCFSoftShadowMap;
    mount.append(renderer.domElement); head!.append(mount);
    renderer.domElement.addEventListener('webglcontextlost', event => { event.preventDefault(); fallback(); });
    scene = new Scene(); camera = new PerspectiveCamera(32, 4 / 3, .1, 30);
    camera.position.set(0, 0, 8.6); camera.lookAt(0, 0, 0);
    scene.add(new AmbientLight(0xc8d4e5, .42));
    const sun = new DirectionalLight(0xfff4e4, 3.4);
    sun.position.set(-3, 5, 7); sun.castShadow = true;
    sun.shadow.mapSize.set(1024, 1024);
    Object.assign(sun.shadow.camera, { left: -2.7, right: 2.7, top: 2.7, bottom: -2.7, near: .5, far: 18 });
    sun.shadow.bias = -.00015; sun.shadow.normalBias = .012;
    scene.add(sun);
    const rim = new DirectionalLight(0x8ca9d7, 1.2); rim.position.set(3, -1, -4); scene.add(rim);
    const fill = new DirectionalLight(0xe1eaff, .4); fill.position.set(2, 0, 5); scene.add(fill);
    const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
    loader.register(parser => ({
      name: 'ATLAS_ImageTextures',
      // <img src=blob:> is allowed by img-src. ImageBitmapLoader's fetch(blob:)
      // is correctly blocked by connect-src, so choose Three's image loader.
      loadTexture(index: number) {
        return parser.loadTextureImage(index, parser.json.textures[index].source,
          new TextureLoader(parser.options.manager));
      }
    }));
    const binary = Uint8Array.from(atob(modelData), character => character.charCodeAt(0));
    const gltf = await loader.parseAsync(binary.buffer, '');
    if (failed) return;
    const model = gltf.scene;
    const size = new Box3().setFromObject(model, true).getSize(new Vector3());
    model.scale.setScalar(4 / Math.max(size.y, size.z));
    model.traverse(object => {
      if ((object as Mesh).isMesh) { object.castShadow = true; object.receiveShadow = true; }
    });
    const attitude = new Group();
    // View the docking/engine side (-X), at a fixed oblique angle.
    attitude.quaternion.setFromUnitVectors(new Vector3(-1, 0, 0), new Vector3(.52, -.22, .82).normalize());
    rotor = new Group(); rotor.add(model); attitude.add(rotor); scene.add(attitude);
    resize = new ResizeObserver(fit); resize.observe(mount);
    intersection = new IntersectionObserver(entries => {
      visible = entries[0].isIntersecting; schedule();
    });
    intersection.observe(head!);
    fit();
    // Switch only after a complete render, so slow decoding never leaves an empty cover.
    head!.dataset.stationReady = 'true'; status('ready'); schedule();
  } catch (error) { console.warn('Atlas: 3D station unavailable; keeping the photograph.', error); fallback(); }
}
function sync() {
  head = main.querySelector('.head') as HTMLElement;
  if (!active()) { stop(); return; }
  if (failed) { status('fallback'); return; }
  if (!pending) pending = create();
  else { fit(); schedule(); }
}
window.addEventListener('atlas-appearance-change', sync);
document.addEventListener('visibilitychange', schedule);
reduced.addEventListener('change', schedule);
new MutationObserver(sync).observe(document.body, { attributes: true, attributeFilter: ['class'] });
window.addEventListener('resize', fit, { passive: true });
window.addEventListener('pagehide', stop);
window.addEventListener('pageshow', sync);
sync();
