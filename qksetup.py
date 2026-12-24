"""The local web server's plumbing, and the setup page that chooses the game and decompiler folders.

This has to run before the folders are known, so it imports nothing that needs them. Once they are
set, the same server carries on as the full editor (qkweb).
"""
import json, os, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import qkconfig

APPLY_LOCK = threading.Lock()


def browse(b):
    kind = b.get('kind')
    if kind not in ('game', 'tool'):
        raise ValueError('unknown folder')
    title = 'Choose the 7.62 Hard Life folder' if kind == 'game' else "Choose Petra's quest decompiler folder"
    return {'path': qkconfig.browse(title, b.get('start', ''))}


class Handler(BaseHTTPRequestHandler):
    PAGES = {'/setup': 'setup.html'}
    GET = {'/api/setup': lambda q: qkconfig.status()}
    POST = {'/api/browse': browse, '/api/setup': None}      # None: handled by apply()
    home = '/setup'                                         # before setup, every page leads there

    def log_message(self, *a):
        pass

    def send(self, code, body, ctype='application/json'):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode('utf-8', 'replace')
        self.send_response(code)
        self.send_header('Content-Type', ctype + '; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def local(self):
        """Reject other sites reaching this server through the browser (DNS rebinding, cross-site posts)."""
        ok = ('127.0.0.1:%d' % self.server.server_port, 'localhost:%d' % self.server.server_port)
        origin = self.headers.get('Origin')
        return self.headers.get('Host') in ok and (origin is None or urlparse(origin).netloc in ok)

    def run(self, fn, arg):
        try:
            self.send(200, fn(arg))
        except (Exception, SystemExit) as e:
            self.send(400, {'error': str(e)})

    def do_GET(self):
        u = urlparse(self.path)
        if not self.local():
            return self.send(403, {'error': 'local only'})
        path = self.home if u.path == '/' and self.home else u.path
        if path in self.PAGES:
            with open(os.path.join(qkconfig.HERE, self.PAGES[path]), 'rb') as f:
                return self.send(200, f.read(), 'text/html')
        if path in self.GET:
            return self.run(self.GET[path], {k: v[0] for k, v in parse_qs(u.query).items()})
        self.send(404, {'error': 'not found'})

    def do_POST(self):
        if not self.local() or self.headers.get('Content-Type') != 'application/json':
            # read what was sent first, or Windows can drop the connection before the refusal arrives
            length = self.headers.get('Content-Length', '')
            if length.isdigit():
                self.rfile.read(min(int(length), 2_000_000))
            return self.send(403, {'error': 'local only'})
        if self.path not in self.POST:
            return self.send(404, {'error': 'not found'})
        self.run(self.parse_and_call, self.POST[self.path] or self.apply)

    def parse_and_call(self, fn):
        length = int(self.headers.get('Content-Length', 0))
        if not 0 <= length <= 2_000_000:
            raise ValueError('request too large')
        body = json.loads(self.rfile.read(length) or b'{}')
        if not isinstance(body, dict):
            raise ValueError('expected a JSON object')
        return fn(body)

    def apply(self, b):
        """Remember the folders, index the game, and turn this server into the editor."""
        with APPLY_LOCK:
            before = qkconfig.get('tool')
            roots = qkconfig.save(b.get('game'), b.get('tool'))
            import qkweb                                    # only importable once the decompiler is known
            restart = os.path.normcase(qkweb.qkcore.TOOL) != os.path.normcase(roots['tool'])
            qkweb.use_game(roots['game'])
            self.server.RequestHandlerClass = qkweb.Handler
            return {'saved': True, 'restart': restart and bool(before)}


def serve(port, handler=Handler):
    print('questkit: http://127.0.0.1:%d   (Ctrl+C to stop)' % port)
    ThreadingHTTPServer(('127.0.0.1', port), handler).serve_forever()


def start(port=8762):
    """Open the editor, or the setup page if the folders are missing or the game cannot be indexed."""
    if qkconfig.status()['game_ok'] and qkconfig.status()['tool_ok']:
        import qkweb
        try:
            qkweb.ensure_database()
        except (Exception, SystemExit) as e:
            print('Could not index the game: %s' % e)
        else:
            return serve(port, qkweb.Handler)
    else:
        print('First run: open the address below and choose your folders.')
    serve(port)
