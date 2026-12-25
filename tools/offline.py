import base64, hashlib, json, re, subprocess, sys
from pathlib import Path

root = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else Path(__file__).resolve().parents[1]
web = root / 'web'
release = root / 'staging/v2'
sys.path.insert(0, str(root / 'tools/v2'))
from v2stage import verify_staging

errors = verify_staging(release)
if errors:
    raise SystemExit(errors)

def encode(data):
    return base64.b64encode(data).decode('ascii')

def image(path):
    return 'data:image/png;base64,' + encode(path.read_bytes())

manifest = json.loads((release / 'manifest.json').read_text('utf8'))
paths = ['manifest.json'] + [item['path'] for item in manifest['files']]
assets = {'/generated/layout_v2.json': web / 'generated/layout_v2.json'}
for name in paths:
    if not re.fullmatch(r'(manifest\.json|index\.json|layout\.json|firmware/(bootloader|partition-table|app)\.bin|roles/[\w-]+/(avatar\.png|gallery\.bin|books/\d+\.book))', name):
        raise ValueError(name)
    assets['/v2/' + name] = release / name

# 保留原始索引、校验和串口写入逻辑，仅在离线模块内替换资源读取。
binary = web / 'node_modules/.bin' / ('esbuild.cmd' if sys.platform == 'win32' else 'esbuild')
js = subprocess.check_output([str(binary), 'v2.js', '--bundle', '--format=esm', '--target=es2022', '--minify', '--define:location.href="https://offline.invalid/"', '--define:fetch=offlineRead'], cwd=web).decode()
for layer in ['badge-base.png', 'badge-details.png']:
    js = js.replace(layer, image(web / layer))
js = '''function offlineRead(url) {
  const u = new URL(url);
  const node = document.getElementById(u.pathname);
  if (u.origin !== 'https://offline.invalid' || !node || node.type !== 'application/octet-stream') throw Error('Missing offline resource');
  const raw = atob(node.textContent), bytes = new Uint8Array(raw.length);
  for (let i=0; i<raw.length; i++) bytes[i]=raw.charCodeAt(i);
  return new Response(bytes);
}
''' + js
assert 'offlineRead(' in js and '</script' not in js.lower()
sha = encode(hashlib.sha256(js.encode()).digest())
html = (web / 'v2.html').read_text('utf8')
html = html.replace("default-src 'self'; img-src 'self' blob:;", f"default-src 'none'; script-src 'sha256-{sha}'; style-src 'unsafe-inline'; img-src data: blob:;")
html = html.replace('/v2/roles/hoot/avatar.png', image(release / 'roles/hoot/avatar.png'))
html = html.replace('<link rel="stylesheet" href="v2.css">', '<style>' + (web / 'v2.css').read_text('utf8') + '</style>')
html = html.replace('<script type="module" src="v2.js"></script>', '')
licenses = [root / 'LICENSE', root / 'firmware/LICENSE', root / 'firmware/assets/fonts/OFL.txt']
licenses += [web / 'node_modules' / path for path in ('esptool-js/LICENSE','js-md5/LICENSE.txt','atob-lite/LICENSE.md','pako/LICENSE')]
out = Path(sys.argv[1])
with out.open('w', encoding='utf8', newline='\n') as f:
    f.write(html.split('</body>')[0])
    for path in licenses:
        f.write('<!-- ' + path.name + '\n' + path.read_text('utf8').replace('-->', '-- >') + '\n-->\n')
    for key,path in assets.items():
        f.write(f'<script type="application/octet-stream" id="{key}">{encode(path.read_bytes())}</script>\n')
    f.write('<script type="module">' + js + '</script></body></html>')
print(len(assets), out.stat().st_size, hashlib.sha256(out.read_bytes()).hexdigest())
