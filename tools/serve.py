from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, unquote
import re
import json

ROOT = Path(__file__).resolve().parents[1]
def published(name):
    path = ROOT/'staging/v2/manifest.json'
    if not path.is_file():
        return False
    manifest = json.loads(path.read_text('utf8'))
    return any(item['path']==name for item in manifest['files'])


class Handler(SimpleHTTPRequestHandler):
    def translate_path(self, path):
        name = unquote(urlsplit(path).path).lstrip('/')
        if name in ('', 'index.html'):
            name = 'v2.html'
        scope = ROOT/'web'
        if name.startswith('v2/'):
            scope = ROOT/'staging'/'v2'
            name = name[3:]
            if name != 'manifest.json' and not published(name):
                return str(ROOT/'.not-public')
            if not re.fullmatch(r'(manifest\.json|index\.json|layout\.json|firmware/(bootloader|partition-table|app)\.bin|roles/[a-zA-Z0-9_-]+/(avatar\.png|gallery\.bin|books/\d+\.book))', name):
                return str(ROOT/'.not-public')
        elif not re.fullmatch(r'(badge-(base|details)\.png|v2\.html|v2\.css|flash\.js|layout\.js|v2(-device|-format|-cover)?\.js|vendor/(esptool|md5)\.js|generated/layout_v2\.json)', name):
            return str(ROOT/'.not-public')
        target = (scope/name).resolve()
        if not target.is_relative_to(scope) or not target.is_file() or '\\' in name or ':' in name:
            return str(ROOT/'.not-public')
        return str(target)

    def end_headers(self):
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        super().end_headers()


if __name__ == '__main__':
    server = ThreadingHTTPServer(('127.0.0.1',8766), Handler)
    print('http://127.0.0.1:8766/v2.html',flush=True)
    server.serve_forever()
