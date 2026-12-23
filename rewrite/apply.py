"""Apply rewrite/out-*.json: merge the summaries into briefs.json, reword the lines, one test build, then
check that the only thing different in every touched step is the wording."""
import glob, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [ROOT, HERE]
import check, qkcore, qkfix, qkquests  # noqa: E402

STRING = re.compile(r'"(?:[^"\\]|\\.)*"')


def load(path):
    with open(path, encoding='utf-8') as fh:
        return json.load(fh)


def main():
    changes, briefs, bad = {}, {}, []
    for batch_file in sorted(glob.glob(os.path.join(HERE, 'batch-*.json'))):
        out_file = batch_file.replace('batch-', 'out-')
        if not os.path.exists(out_file):
            bad.append('missing ' + os.path.basename(out_file))
            continue
        batch, out = load(batch_file), load(out_file)
        bad += check.problems(batch, out)
        for quest in batch:
            got = out.get(quest['key'], {})
            briefs[quest['key']] = got.get('brief')
            lines = {str(x['id']): x for x in quest['lines']}
            for i, new in got.get('rewrites', {}).items():
                if i in lines and new != lines[i]['text']:
                    changes.setdefault(lines[i]['pid'], {})[lines[i]['text']] = new
    if bad:
        print('\n'.join(bad[:40]))
        raise SystemExit('%d problem(s); nothing applied' % len(bad))
    print(sum(map(len, changes.values())), 'lines in', len(changes), 'steps')
    qkquests.set_wording('HardLife', changes)
    path = os.path.join(ROOT, 'briefs.json')
    merged = load(path) if os.path.exists(path) else {}
    merged.update({k: v for k, v in briefs.items() if v})
    with open(path, 'w', encoding='utf-8') as fh:
        json.dump(merged, fh, ensure_ascii=False, indent=1)
    verify()


def verify():
    """Original and built scripts must be identical once string contents are blanked out."""
    def source(folder):
        mod = qkcore.E1PModule.load(folder, lang='en')
        return qkfix.Decompiler(mod).decompile()
    before = source(os.path.join(qkfix.OUT, 'HardLife', 'baseline', 'HardLife'))
    after = source(os.path.join(qkfix.OUT, 'HardLife', 'patched', 'HardLife'))
    a, b = STRING.sub('""', before).split('\n'), STRING.sub('""', after).split('\n')
    import difflib
    other = [l for l in difflib.unified_diff(a, b, lineterm='', n=0) if l[:1] in '+-' and l[:3] not in ('+++', '---')]
    wording = sum(x != y for x, y in zip(before.split('\n'), after.split('\n'))) if len(a) == len(b) else None
    print('structure lines different (expect only what your other fixes change):', len(other))
    print('\n'.join(other[:30]))
    print('source lines with new wording:', wording)


if __name__ == '__main__':
    verify() if sys.argv[1:] == ['verify'] else main()
