"""Tests against the installed game's quest files.  python -I tests/test_toolkit.py

Builds go to a temporary folder. Nothing in the game folder, fixes/ or work/out is touched.
"""
import json, os, shutil, subprocess, sys, tempfile, threading, unittest, urllib.request, urllib.error
from http.server import ThreadingHTTPServer
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [ROOT, HERE]
import qkcore, qkfix, qkinstall, qkq, qkweb  # noqa: E402
from treediff import diff                 # noqa: E402

sys.path.insert(0, os.path.join(ROOT, 'tools'))
import make_blast_fix    # noqa: E402
BLASTS = make_blast_fix.write(tempfile.mkdtemp(prefix='qkblast'))


class Temp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='qktest')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for name in ('OUT', 'FIXES'):
            p = mock.patch.object(qkfix, name, os.path.join(self.tmp, name.lower()))
            p.start()
            self.addCleanup(p.stop)

    def fix(self, text, name='t'):
        return qkfix.save_fix(name, text)


class Build(Temp):
    def test_every_module_round_trips_byte_for_byte(self):
        for name, _ in qkcore.MODULES:
            with self.subTest(name):
                self.assertTrue(qkfix.baseline(name, 'en', os.path.join(self.tmp, name))[3])

    def test_blast_fix_changes_exactly_the_seven_actions(self):
        r = qkfix.build_fixes(files=[BLASTS])
        self.assertEqual((r['built'], r['changed_phrases'], r['warnings']), (True, [2846], []))
        old = qkfix.load_module('HardLife')
        new = qkcore.E1PModule.load(os.path.join(r['output'], 'HardLife'), lang='en')
        self.assertEqual(len(old.top_nodes), len(new.top_nodes))
        found = [(x, y) for a, b in zip(old.top_nodes, new.top_nodes) for _, x, y in diff(a, b)]
        self.assertEqual(len(found), 7)
        for x, y in found:
            self.assertEqual((x.op, y.op), (0x31, 0x0C))    # call became "if { call }"

    def test_unknown_phrase_is_refused(self):
        for text in ('phrase 999999 "x" {\n    Object[14].ForcePrefix = 0;\n}\n',
                     'phrase_append 999999 {\n    Object[14].ForcePrefix = 0;\n}\n'):
            with self.subTest(text[:20]):
                r = qkfix.build_fixes(files=[self.fix(text)])
                self.assertFalse(r['built'])
                self.assertTrue(r['warnings'], r)

    def test_new_phrase_keeps_its_number(self):
        text = ('phrase 4303 "Added::Step" [locals: ints=0, strs=0, objs=0] {\n    Object[14].ForcePrefix = 7;\n}\n'
                'phrase_append 2846 {\n    call Phrase[4303]();\n}\n')
        r = qkfix.build_fixes(files=[self.fix(text)])
        self.assertEqual((r['built'], r['changed_phrases']), (True, [2846, 4303]), r)
        new = qkcore.E1PModule.load(os.path.join(r['output'], 'HardLife'), lang='en')
        after = qkfix.extract_phrases(qkfix.Decompiler(new).decompile())
        self.assertIn('ForcePrefix = 7', after[4303])
        self.assertIn('call Phrase[4303]', after[2846])

    def test_broken_script_is_refused(self):
        text = qkfix.read(BLASTS).replace('Object[14].ForcePrefix = 4;', 'Object[14].ForcePrefix = ((((;')
        try:
            r = qkfix.build_fixes(files=[self.fix(text)])
        except (RuntimeError, ValueError):
            return
        self.assertFalse(r['built'], r)

    def test_module_name_cannot_point_outside_the_build_folder(self):
        removed = []
        with mock.patch.object(qkfix.shutil, 'rmtree', lambda p, *a, **k: removed.append(p)):
            for bad in ('..', r'..\..', 'C:\\', '', 'nope'):
                with self.subTest(bad), self.assertRaises(ValueError):
                    qkfix.build_fixes(bad, files=[BLASTS])
        self.assertEqual(removed, [])

    def test_stale_index_is_refused(self):
        with mock.patch.object(qkcore, 'stale_sources', lambda lang: ['x.gen']), self.assertRaises(RuntimeError):
            qkfix.build_fixes(files=[BLASTS])

    def test_index_matches_the_installed_game(self):
        self.assertEqual(qkcore.stale_sources('en'), [])

    def test_failed_save_keeps_the_previous_fix(self):
        path = self.fix('// first version\n')
        with self.assertRaises(ValueError):
            self.fix('// not representable: \u4e2d\n')
        self.assertEqual(qkfix.read(path), '// first version\n')


class Query(unittest.TestCase):
    def test_trace_is_not_cut_off(self):
        self.assertGreater(len(qkq.trace('BecomeHostile', limit=2000)), 80)
        self.assertIn('HardLife:2846', {r['ref'] for r in qkq.trace('MakeExplosion', limit=2000)})

    def test_odd_input_does_not_crash(self):
        for text in ("'", '"', '%', '_', '\\', 'a' * 5000):
            with self.subTest(text[:5]):
                qkq.search(text), qkq.trace(text), qkq.symbol(text)


class Install(Temp):
    """Against a throwaway folder standing in for the game."""
    def setUp(self):
        super().setUp()
        built = qkfix.build_fixes(files=[BLASTS])['output']
        self.built = built
        for target, name, value in ((qkcore, 'GAME', os.path.join(self.tmp, 'game')),
                                    (qkinstall, 'running_game', lambda: [])):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.folder = qkinstall.module_dir('HardLife')

    def read(self, *path):
        with open(os.path.join(*path), 'rb') as f:
            return f.read()

    def test_install_then_uninstall_leaves_nothing(self):
        out = qkinstall.install('HardLife', self.built)
        self.assertIn('HardLife.gen', out['installed'])
        for n in out['installed']:
            self.assertEqual(self.read(self.folder, n), self.read(self.built, n))
        qkinstall.install('HardLife', self.built)                     # reinstalling over our own files is fine
        self.assertEqual(sorted(qkinstall.uninstall('HardLife')['removed']), sorted(n.lower() for n in out['installed']))
        self.assertEqual(os.listdir(self.folder), [])

    def test_installed_files_are_not_taken_for_game_files(self):
        data = os.path.join(qkcore.GAME, 'Data')
        qkinstall.install('HardLife', self.built)
        self.assertEqual([n for n, _ in qkcore.iter_layer(data)], ['HARDLIFE/Quests/' + qkinstall.MANIFEST])

    def test_someone_elses_file_is_never_overwritten_or_removed(self):
        os.makedirs(self.folder)
        theirs = os.path.join(self.folder, 'HardLife.gen')
        with open(theirs, 'wb') as f:
            f.write(b'theirs')
        with self.assertRaises(RuntimeError):
            qkinstall.install('HardLife', self.built)
        self.assertEqual(qkinstall.uninstall('HardLife')['removed'], [])
        self.assertEqual((self.read(theirs), os.listdir(self.folder)), (b'theirs', ['HardLife.gen']))

    def test_a_file_edited_after_install_is_kept(self):
        qkinstall.install('HardLife', self.built)
        with open(os.path.join(self.folder, 'HardLife.gen'), 'ab') as f:
            f.write(b'!')
        self.assertEqual(qkinstall.uninstall('HardLife')['left_alone_because_changed'], ['hardlife.gen'])
        self.assertTrue(os.path.exists(os.path.join(self.folder, 'HardLife.gen')))

    def test_refused_while_the_game_runs(self):
        with mock.patch.object(qkinstall, 'running_game', lambda: ['HLA.exe']):
            for call in (lambda: qkinstall.install('HardLife', self.built), lambda: qkinstall.uninstall('HardLife')):
                with self.assertRaises(RuntimeError):
                    call()
        self.assertFalse(os.path.exists(self.folder))


class Mcp(unittest.TestCase):
    def test_server_survives_junk_and_answers(self):
        def call(i, method, **params):
            return json.dumps({'jsonrpc': '2.0', 'id': i, 'method': method, 'params': params})
        lines = ['5', '[]', '"x"', '{broken', call(1, 'initialize'), call(2, 'tools/list'),
                 call(3, 'tools/call', name='trace_effect', arguments={'effect': 'BecomeHostile'}),
                 call(4, 'tools/call', name='no_such_tool'), call(5, 'no/such/method')]
        run = subprocess.run([sys.executable, os.path.join(ROOT, 'qkmcp.py')], input='\n'.join(lines) + '\n',
                             capture_output=True, text=True, encoding='utf-8', timeout=120)
        self.assertEqual(run.returncode, 0, run.stderr[-800:])
        got = {m['id']: m for m in map(json.loads, run.stdout.splitlines())}
        self.assertEqual(sorted(got), [1, 2, 3, 4, 5])
        self.assertIn('trace_effect', [t['name'] for t in got[2]['result']['tools']])
        self.assertFalse(got[3]['result'].get('isError'))
        self.assertTrue(got[4]['result']['isError'])
        self.assertIn('error', got[5])


class Web(Temp):
    def setUp(self):
        super().setUp()
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), qkweb.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = 'http://127.0.0.1:%d' % self.server.server_port

    def call(self, path, data=None, headers={}):
        req = urllib.request.Request(self.url + path, data=data, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_other_sites_are_refused(self):
        self.assertEqual(self.call('/api/fixes', headers={'Host': 'evil.example'})[0], 403)
        self.assertEqual(self.call('/api/fixes', headers={'Origin': 'http://evil.example'})[0], 403)
        self.assertEqual(self.call('/api/save', b'{}', {'Content-Type': 'text/plain'})[0], 403)

    def test_bad_requests_get_an_error_reply(self):
        json_type = {'Content-Type': 'application/json'}
        for path, data in (('/api/save', b'{not json'), ('/api/save', b'[]'), ('/api/build', b'"x"'),
                           ('/api/search', None), ('/api/phrase?ref=zzz', None)):
            with self.subTest(path, data=data):
                code, body = self.call(path, data, json_type if data else {})
                self.assertEqual(code, 400)
                self.assertIn('error', json.loads(body))


if __name__ == '__main__':
    unittest.main(verbosity=2)
