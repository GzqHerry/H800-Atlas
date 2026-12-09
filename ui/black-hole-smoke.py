"""Exercise the black-hole lensing shader in Chrome, including actual GPU submissions."""
import base64, functools, http.server, io, json, re, tempfile, threading
from pathlib import Path
from playwright.sync_api import sync_playwright
from PIL import Image

repo = Path(__file__).resolve().parent.parent
html = (repo / 'dist/index.html').read_text(encoding='utf-8')
for marker, asset in re.findall(r"\('([^']+)','([^']+)'\)", (repo / 'publish.sh').read_text(encoding='utf-8')):
    if marker in html:
        html = html.replace(marker, (repo / 'dist' / asset).read_text(encoding='utf-8'))
for marker, asset in {'__ATLAS_CREW__':'crew.webp', '__ATLAS_LUNAR_COVER__':'lunar-cover.webp',
                      '__ATLAS_WINTER_SCENE__':'mars-snow-cover.webp', '__ATLAS_INTERSTELLAR_SCENE__':'interstellar-cover.webp'}.items():
    html = html.replace(marker, base64.b64encode((repo / 'dist' / asset).read_bytes()).decode())

class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args): pass
    def end_headers(self):
        self.send_header('Content-Security-Policy', "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; img-src 'self' data: blob:; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
        super().end_headers()

with tempfile.TemporaryDirectory(prefix='atlas-black-hole-') as directory, sync_playwright() as p:
    Path(directory, 'index.html').write_text(html, encoding='utf-8')
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=directory))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    browser = p.chromium.launch(channel='chrome', headless=True, args=['--enable-unsafe-swiftshader'])
    try:
        for fallback in [False, True]:
            ctx = browser.new_context(viewport={'width':1440, 'height':1000}, color_scheme='dark')
            ctx.add_init_script("""(() => {
              window.blackHoleDraws=0;
              window.blackHoleCspViolations=[];
              document.addEventListener('securitypolicyviolation',e=>window.blackHoleCspViolations.push(e.violatedDirective));
              const get=HTMLCanvasElement.prototype.getContext;
              HTMLCanvasElement.prototype.getContext=function(type,...args){
                if (FALLBACK && /webgl/.test(type)) return null;
                const gl=get.call(this,type,...args);
                if(gl && /webgl/.test(type) && !gl.atlasInstrumented){
                  gl.atlasInstrumented=true; const draw=gl.drawElements;
                  gl.drawElements=function(...a){
                    if(this.canvas.closest('.atlas-black-hole'))window.blackHoleDraws++;
                    return draw.apply(this,a);
                  };
                } return gl;
              };
            })()""".replace('FALLBACK', str(fallback).lower()))
            def api(route):
                name = route.request.url.split('/api/')[1].split('?')[0]
                fixtures = {'overview':{'home':'/home/demo','roots':[],'user':'demo','host':'preview','stamp':1796745600,'mounts':[]}, 'jobs':[], 'checkpoint-groups':[], 'avatars':{}, 'version':{'release':'__ATLAS_RELEASE__'}}
                route.fulfill(status=200 if name in fixtures else 503, content_type='application/json', body=json.dumps(fixtures.get(name, {})))
            ctx.route('**/api/**', api)
            page=ctx.new_page(); errors=[]
            page.on('pageerror', lambda error:errors.append(str(error)))
            page.on('console', lambda message: errors.append(message.text)
                    if message.type=='error' and 'THREE.WebGLProgram' in message.text else None)
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.wait_for_selector('#account:text("demo")')
            assert page.locator('.atlas-black-hole').count()==0, 'Lunar scene must not create a 3D renderer'
            def settings():
                page.locator('#initials').click(); page.locator('#menuSettings').click()
            def scene_options():
                if page.locator('[data-appearance-group="atlasTheme"]').get_attribute('open') is None:
                    page.locator('[data-appearance-group="atlasTheme"]>summary').click()
            def still():
                page.wait_for_timeout(120)
                count=page.evaluate('window.blackHoleDraws'); page.wait_for_timeout(250)
                assert page.evaluate('window.blackHoleDraws')==count, 'Paused scene still submits GPU draws'
            def moves():
                count=page.evaluate('window.blackHoleDraws')
                page.wait_for_function('n=>window.blackHoleDraws>n',arg=count)
            settings(); scene_options()
            page.locator('label:has(input[name="atlasTheme"][value="gargantua"])').click()
            page.wait_for_function("v=>document.documentElement.dataset.blackHoleRenderer===v", arg='fallback' if fallback else 'ready')
            if fallback:
                assert '静态' in page.locator('#blackHoleNote').inner_text()
                page.locator('#settingsClose').click()
                assert page.locator('.atlas-black-hole svg').is_visible()
                assert page.locator('.atlas-black-hole canvas').count()==0
                assert page.locator('.head').evaluate("e=>getComputedStyle(e,'::before').animationName")=='none'
            else:
                page.locator('#settingsClose').click(); moves()
                before=page.locator('.atlas-black-hole').screenshot();page.wait_for_timeout(1200)
                assert before!=page.locator('.atlas-black-hole').screenshot(), 'Disk does not flow'
                picture=Image.open(io.BytesIO(before)).convert('RGB');w,h=picture.size
                center=lambda y:max(picture.getpixel((w//2,int(h*y))))
                assert max(center(y/100) for y in range(45,65))>150, 'Foreground disk must cross the shadow'
                assert center(.38)<35, 'The upper central shadow must stay dark'
                assert max(center(y/100) for y in range(5,25))>150, 'Missing upper lensed arc'
                assert max(center(y/100) for y in range(70,95))>150, 'Missing lower lensed arc'
                assert page.locator('.head').evaluate("e=>getComputedStyle(e,'::before').display")=='none'
                for theme in ['atlas','liquid']:
                    settings()
                    page.locator(f'label:has(input[name="designSystem"][value="{theme}"])').click()
                    if theme=='liquid': page.wait_for_function("()=>document.documentElement.dataset.liquidReady==='true'")
                    scene_options()
                    if theme=='liquid': page.get_by_role('switch',name='吸积盘流动',exact=True).click()
                    else: page.locator('#blackHoleMotion').uncheck()
                    page.locator('#settingsClose').click(); still()
                    for width in [1440,820,390]:
                        page.set_viewport_size({'width':width,'height':1000})
                        page.wait_for_timeout(100)
                        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                        cover=page.locator('.head').bounding_box(); canvas=page.locator('.atlas-black-hole').bounding_box()
                        assert canvas['x']>=cover['x'] and canvas['x']+canvas['width']<=cover['x']+cover['width']+1
                        assert canvas['y']>=cover['y'] and canvas['y']+canvas['height']<=cover['y']+cover['height']+1
                    page.set_viewport_size({'width':1440,'height':1000})
                    page.reload(); page.wait_for_selector('#account:text("demo")')
                    page.wait_for_function("()=>document.documentElement.dataset.blackHoleRenderer==='ready'"); still()
                    settings(); scene_options()
                    if theme=='liquid': page.get_by_role('switch',name='吸积盘流动',exact=True).click()
                    else: page.locator('#blackHoleMotion').check()
                    page.locator('#settingsClose').click(); moves()
                page.emulate_media(reduced_motion='reduce'); still()
                page.emulate_media(reduced_motion='no-preference'); moves()
                page.evaluate("Object.defineProperty(document,'hidden',{configurable:true,value:true});document.dispatchEvent(new Event('visibilitychange'))")
                still()
                page.evaluate("delete document.hidden;document.dispatchEvent(new Event('visibilitychange'))"); moves()
                page.evaluate('scrollTo(0,document.body.scrollHeight)'); still()
                page.evaluate('scrollTo(0,0)'); moves()
                page.locator('.liquid-nav').get_by_role('link',name='训练记录',exact=True).click()
                page.wait_for_function("()=>!document.body.classList.contains('atlas-home')"); still()
                page.locator('.liquid-nav').get_by_role('link',name='工作台',exact=True).click(); moves()
                settings(); scene_options()
                page.locator('label:has(input[name="atlasTheme"][value="default"])').click()
                page.locator('#settingsClose').click(); still()
                assert page.locator('.atlas-black-hole').is_hidden()
                # A lost graphics context should expose the original photo, not a blank cover.
                settings(); scene_options()
                page.locator('label:has(input[name="atlasTheme"][value="gargantua"])').click()
                page.locator('#settingsClose').click(); moves()
                page.locator('.atlas-black-hole canvas').evaluate("c=>c.dispatchEvent(new Event('webglcontextlost',{cancelable:true}))")
                page.wait_for_function("()=>document.documentElement.dataset.blackHoleRenderer==='fallback'")
                assert page.locator('.atlas-black-hole svg').is_visible()
            assert not errors, errors
            assert not page.evaluate('window.blackHoleCspViolations'), 'Production CSP violation'
            ctx.close()
        print('PASS: black-hole lensing shader, visible flow, independent controls, persistence, dual themes, responsive layout, reduced motion, visibility suspension, CSP and static fallback')
    finally:
        browser.close(); server.shutdown()
