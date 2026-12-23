"""Write rewrite/batch-N.json: every Hard Life quest's wording (with ids) and the facts a summary needs.

A literal is listed once, under the first quest that uses it. Quests named in `done` are skipped.
"""
import json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import qkquests  # noqa: E402

STRING = re.compile(r'"(?:[^"\\]|\\.)*"')
SPOKEN = re.compile(r'^\s*(say\(|answer \(|[\w\^\[\]:]+\.Say\(|call Phrase\[5\]\(|call Phrase\[8\]\(|PrintToJournalExact\()')


def literals(text):
    for line in text.split('\n'):
        m = SPOKEN.match(line)
        if not m:
            continue
        for s in STRING.finditer(line):
            if line[:s.start()].rstrip().endswith(',') and '@str(' in line[:s.start()][-12:]:
                continue
            value = qkquests.unquote(s[0][1:-1])
            title_arg = m[1].startswith('PrintToJournalExact') and line[s.end():].lstrip().startswith(', ')
            if re.search(r'[A-Za-z]{2}', value) and not title_arg and '@str(' not in line:
                yield value


def facts(p):
    def tree(nodes, who, out):
        for n in nodes:
            if n['t'] == 'say':
                out.append('%s: %s' % (who, n['text']))
            elif n['t'] == 'do':
                out.append('  [effect] ' + n['text'])
            elif n['t'] == 'choice':
                for o in n['options']:
                    out.append('  YOU: %s%s' % (o['text'], ' {only if %s}' % '; '.join(o['cond']) if o['cond'] else ''))
                    tree(o['then'], who, out)
            elif n['t'] == 'if':
                out.append('  [if %s]' % '; '.join(n['cond']))
                tree(n['then'], who, out)
                tree(n['other'], who, out)
    talk = []
    for t in p['talks']:
        talk.append('== conversation with ' + t['who'])
        tree([{'t': 'choice', 'options': t['openers']}], t['who'], talk)
    return {'title': p['title'], 'people': p['persons'], 'how_to_get': p['offers'], 'order': p['flow'],
            'effects': [{'stage': s['heading'], 'effects': s['effects']} for s in p['steps']], 'conversations': talk}


def main(batches=6):
    listing = qkquests.listing()['quests']
    done = set()                                            # quest keys you have already rewritten
    seen, quests, n = set(), [], 0
    for key in sorted(done):                                # their literals are already reworded
        for pid in qkquests.page(key)['pids']:
            for r in qkquests.query("SELECT text FROM phrase WHERE module='HardLife' AND id=? AND kind='phrase'", (pid,)):
                seen.update((pid, v) for v in literals(r['text']))
    for r in listing:
        if r['module'] != 'HardLife' or r['key'] in done:
            continue
        p = qkquests.page(r['key'])
        lines = []
        for pid in p['pids']:
            row = qkquests.query("SELECT text FROM phrase WHERE module='HardLife' AND id=? AND kind='phrase'", (pid,))
            for value in literals(row[0]['text']) if row else ():
                if (pid, value) not in seen:
                    seen.add((pid, value))
                    n += 1
                    lines.append({'id': n, 'pid': pid, 'text': value})
        quests.append({'key': r['key'], 'facts': facts(p), 'lines': lines,
                       'size': sum(len(x['text']) for x in lines)})
    groups = [[] for _ in range(batches)]
    for q in sorted(quests, key=lambda q: -q['size']):
        min(groups, key=lambda g: sum(x['size'] for x in g)).append(q)
    for i, g in enumerate(groups, 1):
        with open(os.path.join(HERE, 'batch-%d.json' % i), 'w', encoding='utf-8') as fh:
            json.dump(g, fh, ensure_ascii=False, indent=1)
        print(i, len(g), 'quests', sum(len(q['lines']) for q in g), 'lines', sum(q['size'] for q in g), 'chars',
              os.path.getsize(os.path.join(HERE, 'batch-%d.json' % i)), 'bytes')
    print(len(quests), 'quests', n, 'lines')


if __name__ == '__main__':
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 6)
