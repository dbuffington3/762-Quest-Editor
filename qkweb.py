"""Local browser editor. Listens on 127.0.0.1 only and never writes into the game folder."""
import os, threading

import qkcore, qkedit, qkfix, qkinstall, qkq, qkquests, qksetup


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


def ensure_database():
    built = qkcore.built_from()
    if built is None or os.path.normcase(built) != os.path.normcase(qkcore.GAME):
        qkcore.build()


def use_game(folder):
    """Point the running editor at a game folder and index it. Leaves things as they were if that fails."""
    with BUILD_LOCK:
        before, qkcore.GAME = qkcore.GAME, folder
        try:
            ensure_database()
        except BaseException:
            qkcore.GAME = before
            raise


class Handler(qksetup.Handler):
    PAGES = {'/': 'quests.html', '/advanced': 'ui.html', '/editor': 'editor.html', **qksetup.Handler.PAGES}
    GET = {**GET, **qksetup.Handler.GET}
    POST = {**POST, **qksetup.Handler.POST}
    home = None
