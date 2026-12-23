"""python -I check.py N : mechanical checks of out-N.json against batch-N.json."""
import json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))


def problems(batch, out):
    keys = {q['key'] for q in batch}
    for q in batch:
        got = out.get(q['key'])
        if not got:
            yield '%s: missing' % q['key']
            continue
        brief = got.get('brief') or {}
        if not brief.get('goal') or not isinstance(brief.get('steps'), list) or not brief['steps']:
            yield '%s: brief needs a goal and steps' % q['key']
        if set(brief) - {'goal', 'steps', 'deadline', 'reward', 'choice', 'warning'}:
            yield '%s: unknown brief field' % q['key']
        lines = {str(x['id']): x['text'] for x in q['lines']}
        for i, new in (got.get('rewrites') or {}).items():
            old = lines.get(i)
            where = '%s id %s' % (q['key'], i)
            if old is None:
                yield where + ': no such id in this quest'
                continue
            if not isinstance(new, str) or not new.strip():
                yield where + ': empty'
                continue
            if not new.isascii():
                yield where + ': not plain ASCII'
            for token in ('^', '\n', '{', '}', '%'):
                if old.count(token) != new.count(token) and not (token == '%' and '%' not in new):
                    yield where + ': count of %r changed' % token
            if (old[:1] == ' ') != (new[:1] == ' ') or (old[-1:] == ' ') != (new[-1:] == ' '):
                yield where + ': leading/trailing space changed'
            if sorted(re.findall(r'\d+', old.replace(',', ''))) != sorted(re.findall(r'\d+', new.replace(',', ''))):
                yield where + ': numbers differ: %r -> %r' % (old, new)
            if len(new) > len(old) * 1.6 + 40:
                yield where + ': much longer than the original'
    for k in set(out) - keys:
        yield '%s: not in this batch' % k


if __name__ == '__main__':
    n = sys.argv[1]
    load = lambda f: json.load(open(os.path.join(HERE, f), encoding='utf-8'))
    found = list(problems(load('batch-%s.json' % n), load('out-%s.json' % n)))
    print('\n'.join(found[:60]) or 'OK')
    print(len(found), 'problem(s)')
