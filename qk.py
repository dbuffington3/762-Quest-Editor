#!/usr/bin/env python3
"""questkit command line.  python qk.py -h"""
import argparse, json, sys

sys.dont_write_bytecode = True
for s in (sys.stdout, sys.stderr):
    s.reconfigure(encoding='utf-8', errors='replace')


def line(h):
    cond = '  [if %s]' % ' AND '.join(h['guard']) if h.get('guard') else ''
    body = ('"%s"' % h['say']) if h.get('say') is not None else h['text']
    return '%-16s %-42s %s%s' % (h['ref'], (h.get('name') or '')[:42], body[:200], cond[:300])


def chain(nodes, indent='    '):
    for n in nodes:
        print('%s<- %s %s (%s)' % (indent, n['ref'], n['name'], n['how']))
        chain(n['from'], indent + '    ')


def main():
    ap = argparse.ArgumentParser(description='Browse, check and fix 7.62 Hard Life quests.')
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('build', help='index the installed game').add_argument('--lang', default='en', choices=['en', 'ru'])
    sub.add_parser('search', help='find phrases, dialogue lines or a strID').add_argument('text')
    sub.add_parser('show', help='print a phrase, e.g. 4212 or e6q:306').add_argument('ref')
    p = sub.add_parser('trace', help='who does X, under what conditions, and what leads there')
    p.add_argument('effect')
    p.add_argument('--depth', type=int, default=2)
    sub.add_parser('symbol', help='where a flag, object, event or place is used').add_argument('name')
    sub.add_parser('check', help='run consistency checks').add_argument('name', nargs='?')
    sub.add_parser('diagram', help='Mermaid for one phrase').add_argument('ref')
    sub.add_parser('map', help='Mermaid of one quest/NPC object').add_argument('object')
    sub.add_parser('conflicts', help='fixes that touch the same phrase')
    p = sub.add_parser('fix', help='apply fixes/*.e1plus and compile into work/out')
    p.add_argument('--module', default='HardLife', choices=['HardLife', 'e6q', 'patch_1_01'])
    p.add_argument('--dry-run', action='store_true')
    p.add_argument('files', nargs='*')
    for cmd, text in (('install', 'build the fixes and put them into the game'),
                      ('uninstall', 'remove installed fixes from the game')):
        sub.add_parser(cmd, help=text).add_argument('--module', default='HardLife', choices=['HardLife', 'e6q', 'patch_1_01'])
    sub.add_parser('web', help='browser editor on 127.0.0.1').add_argument('--port', type=int, default=8762)
    p = sub.add_parser('setup', help='show or set the game and decompiler folders')
    p.add_argument('--game')
    p.add_argument('--tool')
    a = ap.parse_args()

    if a.cmd == 'setup':
        import qkconfig
        if a.game or a.tool:
            qkconfig.save(a.game or qkconfig.get('game'), a.tool or qkconfig.get('tool'))
        print(json.dumps(qkconfig.status(), indent=1, ensure_ascii=False))
    elif a.cmd == 'build':
        import qkcore
        print('database:', qkcore.build(a.lang))
    elif a.cmd == 'web':
        import qksetup
        qksetup.start(a.port)
    elif a.cmd in ('install', 'uninstall'):
        import qkfix, qkinstall
        if a.cmd == 'uninstall':
            out = qkinstall.uninstall(a.module)
        else:
            qkinstall.refuse_if_running()
            out = qkfix.build_fixes(a.module)
            if not out['built']:
                raise RuntimeError('Nothing installed: ' + json.dumps(out, ensure_ascii=False))
            out = qkinstall.install(a.module, out['output'])
        print(json.dumps(out, indent=1, ensure_ascii=False))
    elif a.cmd in ('conflicts', 'fix'):
        import qkfix
        out = qkfix.conflicts() if a.cmd == 'conflicts' else qkfix.build_fixes(a.module, a.files or None,
                                                                             dry_run=a.dry_run)
        print(json.dumps(out, indent=1, ensure_ascii=False))
    else:
        import qkq
        if a.cmd == 'search':
            r = qkq.search(a.text)
            for n in r['phrases']:
                print('%-16s %s' % (n['ref'], n['name']))
            for h in r['statements']:
                print(line(h))
        elif a.cmd == 'show':
            r = qkq.phrase(a.ref)
            print(r['text'])
            print('\n// called by:', ', '.join('%s %s' % (c['ref'], c['name']) for c in r['called_by']) or 'nothing found')
            if r['replaced_by']:
                print('// REPLACED at load by', ', '.join(r['replaced_by']))
        elif a.cmd == 'trace':
            for h in qkq.trace(a.effect, limit=2000, depth=a.depth):
                print(line(h))
                chain(h['reached_from'])
        elif a.cmd == 'symbol':
            for h in qkq.symbol(a.name):
                print('%-4s %s' % (h['mode'], line(h)))
        elif a.cmd == 'check':
            if a.name and a.name not in qkq.CHECKS:
                ap.error('checks: ' + ', '.join(qkq.CHECKS))
            res = qkq.checks(a.name)
            for name, why in qkq.CHECKS.items():
                hits = [r for r in res if r['check'] == name]
                if hits:
                    print('\n== %s (%d) - %s' % (name, len(hits), why))
                    for h in hits:
                        print('  %-22s %s' % (h['ref'], h['detail']))
        elif a.cmd == 'diagram':
            print(qkq.diagram(a.ref))
        elif a.cmd == 'map':
            print(qkq.quest_map(a.object))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, RuntimeError) as e:
        sys.exit('error: %s' % e)
