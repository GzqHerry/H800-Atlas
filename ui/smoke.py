"""Browser integration check. Requires Python playwright and an installed Chrome."""
import base64, functools, http.server, json, os, re, tempfile, threading
from pathlib import Path
from playwright.sync_api import sync_playwright

repo = Path(__file__).resolve().parent.parent
page_html = (repo / 'dist/index.html').read_text(encoding='utf-8')
for marker, asset in re.findall(r"\('([^']+)','([^']+)'\)", (repo / 'publish.sh').read_text(encoding='utf-8')):
    if marker in page_html:
        page_html = page_html.replace(marker, (repo / 'dist' / asset).read_text(encoding='utf-8'))
for marker, asset in {'__ATLAS_CREW__': 'crew.webp', '__ATLAS_LUNAR_COVER__': 'lunar-cover.webp', '__ATLAS_WINTER_SCENE__': 'mars-snow-cover.webp', '__ATLAS_INTERSTELLAR_SCENE__': 'interstellar-cover.webp'}.items():
    page_html = page_html.replace(marker, base64.b64encode((repo / 'dist' / asset).read_bytes()).decode())

class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args): pass

with tempfile.TemporaryDirectory(prefix='atlas-liquid-') as directory, sync_playwright() as playwright:
    Path(directory, 'index.html').write_text(page_html, encoding='utf-8')
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=directory))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    browser = playwright.chromium.launch(channel='chrome', headless=True, args=['--enable-unsafe-swiftshader'])
    try:
        for fallback in [False, True]:
            context = browser.new_context(viewport={'width':1440, 'height':1000}, color_scheme='dark')
            if fallback:
                context.add_init_script("const get=HTMLCanvasElement.prototype.getContext;HTMLCanvasElement.prototype.getContext=function(type,...args){return /webgl/.test(type)?null:get.call(this,type,...args)}")
            def api(route):
                name = route.request.url.split('/api/')[1].split('?')[0]
                fixtures = {'overview': {'home':'/home/demo','roots':[],'user':'demo','host':'preview','stamp':1796745600,'mounts':[]}, 'jobs':[], 'checkpoint-groups':[], 'avatars':{}, 'version':{'release':'__ATLAS_RELEASE__'}}
                route.fulfill(status=200 if name in fixtures else 503, content_type='application/json', body=json.dumps(fixtures.get(name, {})))
            context.route('**/api/**', api)
            page = context.new_page(); errors=[]
            page.on('pageerror', lambda error:errors.append(str(error)))
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.wait_for_selector('#account:text("demo")')
            page.locator('#initials').click(); page.locator('#menuSettings').click()
            assert page.locator('.appearance-section[open]').count() == 0
            page.locator('label:has(input[name="designSystem"][value="liquid"])').click()
            page.wait_for_function("document.documentElement.dataset.liquidReady==='true'")
            page.locator('.atlas-liquid-select button').first.wait_for()
            page.get_by_role('combobox', name='外观', exact=True).click()
            page.get_by_role('option', name='浅色模式', exact=True).click()
            page.locator('[data-appearance-group="components"]>summary').click()
            page.get_by_role('combobox', name='背景清晰度', exact=True).click()
            page.get_by_role('option', name='模糊', exact=True).click()
            page.locator('#settingsClose').click()
            page.wait_for_function("document.documentElement.dataset.liquidReady==='true'")
            if not fallback: page.wait_for_selector('[data-glass-ready]')
            for width in [1440,820,390]:
                page.set_viewport_size({'width':width,'height':1000})
                page.wait_for_function('document.documentElement.scrollWidth<=innerWidth')
            page.locator('.liquid-nav').get_by_role('link', name='训练记录', exact=True).click()
            page.wait_for_function("location.hash.includes('runs')")
            page.reload(); page.wait_for_selector('#account:text("demo")')
            page.wait_for_function("document.documentElement.dataset.liquidReady==='true'")
            assert page.evaluate("document.documentElement.dataset.glassClarity==='blur'")
            page.locator('#initials').click(); page.locator('#menuSettings').click()
            page.locator('label:has(input[name="designSystem"][value="atlas"])').click()
            page.wait_for_function("!document.documentElement.dataset.liquidReady")
            assert page.locator('[data-liquid-island]').count() == 0
            assert page.locator('#theme').is_visible()
            assert not errors, errors
            context.close()
        print('PASS: theme hierarchy, native component interactions, responsive layout, navigation, persistence, classic restoration, WebGL fallback')
    finally:
        browser.close(); server.shutdown()
