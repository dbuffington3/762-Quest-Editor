"""Local browser editor. Listens on 127.0.0.1 only and never writes into the game folder."""
import json, os, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import qkcore, qkedit, qkfix, qkinstall, qkq, qkquests


BUILD_LOCK = threading.Lock()      # two builds at once would delete each other's work folder


def build(b):
    with BUILD_LOCK:
        return qkfix.build_fixes(b.get('module', 'HardLife'), dry_run=bool(b.get('dry_run')))


def fixes_state():
    return {'files': [{'name': os.path.basename(p)[:-7], 'content': qkfix.read(p)} for p in qkfix.fix_files()],
            'conflicts': qkfix.conflicts()}


def install(b):
    with BUILD_LOCK:
        qkinstall.refuse_if_running()
        if not qkfix.fix_files():
            return qkinstall.uninstall('HardLife')
        out = qkfix.build_fixes('HardLife')
        if not out['built']:
            raise ValueError('; '.join(out['warnings']) or out.get('note', 'Nothing to install'))
        return qkinstall.install('HardLife', out['output'])


def uninstall(b):
    with BUILD_LOCK:
        return qkinstall.uninstall('HardLife')


def edit(b):
    with BUILD_LOCK:
        return qkquests.edit_text(b['tid'], b['text'])


def restore(b):
    with BUILD_LOCK:
        return qkquests.restore_wording(b['key'])


def step_save(b):
    with BUILD_LOCK:
        return qkedit.save(b['pid'], b['nodes'])


def step_revert(b):
    with BUILD_LOCK:
        return qkedit.revert(b['pid'])


def note(b):
    qkquests.save_note(b['key'], b.get('body', ''), b.get('flag', ''))
    return {'saved': True}


def mods():
    folder = qkinstall.module_dir('HardLife')
    record, fixes = qkinstall.manifest(folder), [os.path.basename(p) for p in qkfix.fix_files()]
    built = os.path.join(qkfix.OUT, 'HardLife', 'Data', *dict(qkcore.MODULES)['HardLife'].split('/')[:-1], 'HardLife.gen')
    # every edit test-builds all fixes, so the last build differing from what is installed means "not in the game yet"
    entry = record.get('hardlife.gen')
    pending = bool(record) and (not fixes or (os.path.isfile(built) and qkinstall.md5(built) != entry['md5'] if entry else True))
    return {'installed': sorted(record), 'fixes': fixes, 'pending': pending}


GET = {
    '/api/quests': lambda q: qkquests.listing(q.get('save')),
    '/api/quest': lambda q: qkquests.page(q['key'], q.get('save')),
    '/api/find': lambda q: qkquests.search(q['q']),
    '/api/mods': lambda q: mods(),
    '/api/step': lambda q: qkedit.step(int(q['pid'])),
    '/api/step-new': lambda q: qkedit.new_step(),
    '/api/snippets': lambda q: qkedit.snippets(q['q']),
    '/api/strid': lambda q: qkq.strid(int(q['q'])),
    '/api/search': lambda q: qkq.search(q['q']),
    '/api/phrase': lambda q: qkq.phrase(q['ref']),
    '/api/diagram': lambda q: {'mermaid': qkq.diagram(q['ref'])},
    '/api/map': lambda q: {'mermaid': qkq.quest_map(q['q'])},
    '/api/trace': lambda q: qkq.trace(q['q'], limit=2000),
    '/api/symbol': lambda q: qkq.symbol(q['q']),
    '/api/checks': lambda q: {'help': qkq.CHECKS, 'results': qkq.checks(q.get('q') or None)},
    '/api/fixes': lambda q: fixes_state(),
}
POST = {
    '/api/save': lambda b: {'saved': os.path.basename(qkfix.save_fix(b['name'], b['content'])), **fixes_state()},
    '/api/build': build,
    '/api/note': note,
    '/api/edit': edit,
    '/api/restore': restore,
    '/api/step-save': step_save,
    '/api/step-revert': step_revert,
    '/api/install': install,
    '/api/uninstall': uninstall,
}


PAGES = {'/': 'quests.html', '/advanced': 'ui.html', '/editor': 'editor.html'}


class Handler(BaseHTTPRequestHandler):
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
        except Exception as e:
            self.send(400, {'error': str(e)})

    def do_GET(self):
        u = urlparse(self.path)
        if not self.local():
            return self.send(403, {'error': 'local only'})
        if u.path in PAGES:
            with open(os.path.join(qkcore.HERE, PAGES[u.path]), 'rb') as f:
                return self.send(200, f.read(), 'text/html')
        if u.path in GET:
            return self.run(GET[u.path], {k: v[0] for k, v in parse_qs(u.query).items()})
        self.send(404, {'error': 'not found'})

    def do_POST(self):
        if not self.local() or self.headers.get('Content-Type') != 'application/json':
            # read what was sent first, or Windows can drop the connection before the refusal arrives
            length = self.headers.get('Content-Length', '')
            if length.isdigit():
                self.rfile.read(min(int(length), 2_000_000))
            return self.send(403, {'error': 'local only'})
        if self.path not in POST:
            return self.send(404, {'error': 'not found'})
        self.run(self.parse_and_call, POST[self.path])

    def parse_and_call(self, fn):
        length = int(self.headers.get('Content-Length', 0))
        if not 0 <= length <= 2_000_000:
            raise ValueError('request too large')
        body = json.loads(self.rfile.read(length) or b'{}')
        if not isinstance(body, dict):
            raise ValueError('expected a JSON object')
        return fn(body)


def serve(port=8762):
    if not os.path.exists(qkcore.DB):
        qkcore.build()
    print('questkit editor: http://127.0.0.1:%d   (Ctrl+C to stop)' % port)
    ThreadingHTTPServer(('127.0.0.1', port), Handler).serve_forever()
