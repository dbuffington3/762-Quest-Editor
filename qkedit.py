"""Edit a script step as blocks: lines, choices, conditions and actions.

A step is read into a list of nodes that writes back to the same script, so anything the editor does not
understand is kept as it is. Every save is test-built, and the compiled result is read back and compared;
if either fails, the fix files are put back as they were. Saved steps are fixes\\zz-step-NNNNN.e1plus, which
apply after every other fix. Hard Life only: the base game's text table cannot be rewritten safely.
"""
import os, re

import qkcore, qkfix, qkq, qkquests

MODULE = 'HardLife'
STRING = r'"(?:[^"\\]|\\.)*"'
_STRING = re.compile(STRING)


# ---------------------------------------------------------------- script <-> blocks
def _skip(s, i):
    m = _STRING.match(s, i)
    return m.end() if m else i + 1


def _close(s, i):
    """Index of the brace matching s[i] == '{'."""
    depth = 0
    while i < len(s):
        if s[i] == '"':
            i = _skip(s, i)
            continue
        depth += s[i] == '{'
        depth -= s[i] == '}'
        if not depth:
            return i
        i += 1
    raise ValueError('A { in this step is never closed')


def _node(head, body=None, other=None, semi=True):
    head = head.strip()
    if body is None:
        m = re.match(r'say\((%s)\)$' % STRING, head)
        if m:
            return {'k': 'say', 'text': qkquests.unquote(m[1][1:-1])}
        return {'k': 'code', 'code': head, 'semi': semi}
    m = re.match(r'answer \((%s), (.*)\)$' % STRING, head, re.S)
    if m:
        return {'k': 'answer', 'text': qkquests.unquote(m[1][1:-1]), 'code': m[2], 'body': body, 'semi': semi}
    if head.startswith('if (') and head.endswith(')'):
        return {'k': 'if', 'cond': head[4:-1], 'body': body, 'other': other, 'semi': semi}
    return {'k': 'block', 'head': head, 'body': body, 'semi': semi}


def parse(s):
    out, i, n = [], 0, len(s)
    while i < n:
        if s[i] in ' \t\r\n;':
            i += 1
            continue
        j, depth = i, 0
        while j < n and not (depth == 0 and s[j] in ';{'):
            if s[j] == '"':
                j = _skip(s, j)
                continue
            depth += s[j] in '(['
            depth -= s[j] in ')]'
            j += 1
        if j >= n or s[j] == ';':
            out.append(_node(s[i:j], semi=j < n))
            i = j + 1
            continue
        end = _close(s, j)
        head, body, other = s[i:j], parse(s[j + 1:end]), None
        i = end + 1
        m = re.compile(r'\s*else\s*\{').match(s, i)
        if m:
            end = _close(s, m.end() - 1)
            other, i = parse(s[m.end():end]), end + 1
        semi = re.compile(r'\s*;').match(s, i)
        out.append(_node(head, body, other, bool(semi)))
        if semi:
            i = semi.end()
    return out


def write(nodes, depth=1):
    pad, out = '    ' * depth, []
    for n in nodes:
        k = n.get('k')
        if k == 'say':
            out.append('%ssay(%s);' % (pad, qkquests.quote(n['text'])))
            continue
        if k == 'code':
            out.append(pad + n['code'].strip() + (';' if n.get('semi', True) else ''))
            continue
        if k == 'answer':
            head = 'answer (%s, %s)' % (qkquests.quote(n['text']), n['code'].strip())
        elif k == 'if':
            head = 'if (%s)' % n['cond'].strip()
        elif k == 'block':
            head = n['head'].strip()
        else:
            raise ValueError('Unknown block %r' % k)
        out.append(pad + head + ' {')
        out += write(n['body'], depth + 1)
        if k == 'if' and n.get('other') is not None:
            out.append(pad + '} else {')
            out += write(n['other'], depth + 1)
        out.append(pad + '}' + (';' if n.get('semi', True) else ''))
    return out


def split_block(text):
    """'phrase N ... [locals...] { body }' -> (header, body)."""
    at = text.index('{', text.index(']') if '[' in text.split('{')[0] else 0)
    return text[:at].strip(), text[at + 1:_close(text, at)]


def compose(header, nodes):
    return '\n'.join([header + ' {'] + write(nodes) + ['}'])


def norm(text):
    """Script with layout removed (not inside strings), to compare what was asked with what was compiled."""
    parts = re.split('(%s)' % STRING, text)
    parts[::2] = [re.sub(r'[\s;]+|\[locals[^\]]*\]', '', p) for p in parts[::2]]
    return ''.join(parts)


def groups(text):
    """(script tokens without brackets, the spans that are bracketed)."""
    tokens, open_at, spans = [], [], set()
    for t in re.findall(r'%s|\w+|[^\w\s;]' % STRING, re.sub(r'\[locals[^\]]*\]', '', text)):
        if t == '(':
            open_at.append(len(tokens))
        elif t == ')':
            spans.add((open_at.pop() if open_at else -1, len(tokens)))
        else:
            tokens.append(t)
    return tokens, spans


def only_adds_brackets(written, built):
    (a, mine), (b, theirs) = groups(written), groups(built)
    return a == b and mine <= theirs


# ---------------------------------------------------------------- the step being edited
def _own(pid):
    return os.path.join(qkfix.FIXES, 'zz-step-%05d.e1plus' % pid)


def _text_edit(pid):
    return os.path.join(qkfix.FIXES, 'text-%s-%d.e1plus' % (MODULE, pid))


def _stash(pid):
    """The wording edit a saved step took over, kept so that undo can bring it back. Not applied as a fix."""
    return _own(pid) + '.was'


def _original(pid):
    rows = qkquests.query("SELECT name,text FROM phrase WHERE module=? AND id=? AND kind='phrase'", (MODULE, pid))
    return rows[0] if rows else None


def _current(pid):
    """The step as your fixes leave it, or None."""
    text = (_original(pid) or {}).get('text')
    for path in qkfix.fix_files():
        body = qkfix.read(path)
        block = qkfix.extract_phrases(body).get(pid)
        if block:
            text = block
        partial = [p for p, _, _ in qkfix.extract_phrase_replaces(body)] + \
                  [p for p, _ in qkfix.extract_phrase_appends(body)]
        if pid in partial:
            raise ValueError('%s changes part of step %d, so it cannot be edited as blocks. Edit that fix file '
                             'under Advanced instead.' % (os.path.basename(path), pid))
    return text


def next_free():
    top = qkquests.query('SELECT MAX(id) AS n FROM phrase WHERE module=? AND kind=\'phrase\'', (MODULE,))[0]['n']
    for path in qkfix.fix_files():
        top = max([top] + list(qkfix.extract_phrases(qkfix.read(path))))
    return top + 1


def step(pid):
    text = _current(pid)
    if not text:
        raise ValueError('There is no step %d in Hard Life' % pid)
    header, body = split_block(text)
    nodes = parse(body)
    name = re.search(r'phrase \d+ "([^"]+)"', header)
    calls = sorted({int(x) for x in re.findall(r'Phrase\^\[-?(\d+)\]', text)})
    used_by = qkq.callers(qkq.connect(), MODULE, pid) if _original(pid) else []
    names = {r['id']: r['name'] for r in qkquests.query(
        "SELECT id,name FROM phrase WHERE module=? AND kind='phrase'", (MODULE,))}
    quests = qkquests.query('''SELECT DISTINCT q.key,q.title FROM quest q JOIN
        (SELECT quest,pid,module FROM quest_step UNION SELECT quest,pid,module FROM quest_text) t ON t.quest=q.key
        WHERE t.module=? AND t.pid=?''', (MODULE, pid))
    return {'pid': pid, 'name': name[1] if name else '', 'header': header, 'nodes': nodes,
            'calls': [{'pid': p, 'name': names.get(p) or ''} for p in calls],
            'used_by': [{'pid': int(c['pid']), 'name': c.get('name') or '', 'how': c['how']}
                        for c in used_by if c['module'] == MODULE],
            'quests': quests, 'changed': os.path.exists(_own(pid)), 'new': not _original(pid)}


def new_step():
    pid = next_free()
    return {'pid': pid, 'name': '', 'header': 'phrase %d [locals: ints=0, strs=0, objs=0]' % pid,
            'nodes': [{'k': 'say', 'text': 'New line.'},
                      {'k': 'answer', 'text': 'I see. (End conversation)', 'code': '-3', 'body': [], 'semi': True},
                      {'k': 'code', 'code': 'wait_choice', 'semi': True}],
            'calls': [], 'used_by': [], 'quests': [], 'changed': False, 'new': True}


def _restore(before):
    for path, data in before.items():
        if data is None:
            if os.path.exists(path):
                os.remove(path)
        else:
            with open(path, 'wb') as fh:
                fh.write(data)


def _backup(*paths):
    out = {}
    for path in paths:
        out[path] = None
        if os.path.exists(path):
            with open(path, 'rb') as fh:
                out[path] = fh.read()
    return out


def _compiled(pid):
    folder = os.path.join(qkfix.OUT, MODULE, 'patched', MODULE)
    lang = qkquests.query("SELECT value FROM meta WHERE key='lang'")[0]['value']
    source = qkfix.Decompiler(qkcore.E1PModule.load(folder, lang=lang)).decompile()
    block = qkfix.extract_phrases(source).get(pid)
    if not block and pid in qkfix.nested_phrases(source):
        a, b = qkfix.nested_phrases(source)[pid][:2]
        block = source[a:b]
    return block


def save(pid, nodes):
    pid = int(pid)
    original = _original(pid)
    existing = None if not original and not os.path.exists(_own(pid)) else _current(pid)
    if existing:
        header = split_block(existing)[0]
    elif pid == next_free():
        header = 'phrase %d [locals: ints=0, strs=0, objs=0]' % pid
    else:
        raise ValueError('A new step has to use number %d' % next_free())
    block = compose(header.strip(), nodes)
    if parse(split_block(block)[1]) != parse('\n'.join(write(nodes))):
        raise ValueError('One of the boxes has an unmatched bracket or quote')
    before = _backup(_own(pid), _text_edit(pid), _stash(pid))
    try:
        qkfix.save_fix('zz-step-%05d' % pid, block + '\n')
        if os.path.exists(_text_edit(pid)):          # its wording is already part of the blocks
            os.replace(_text_edit(pid), _stash(pid))
        result = qkfix.build_fixes(MODULE)
        if result['warnings']:
            raise ValueError('; '.join(result['warnings']))
        if not result['built']:
            raise ValueError('That is the same as the game already has; nothing to save')
        built = _compiled(pid)
        if built and only_adds_brackets(block, built):
            if norm(split_block(built)[1]) != norm(split_block(block)[1]):
                qkfix.save_fix('zz-step-%05d' % pid, built.strip() + '\n')    # show the game's reading
        else:
            raise ValueError('The game\'s script compiler would not keep this as written, so it was not saved.'
                             + ('\n\nIt would become:\n' + built if built else ''))
    except Exception:
        _restore(before)
        raise
    return {'saved': True, 'pid': pid, 'conflicts': result['conflicts']}


def revert(pid):
    pid = int(pid)
    if not os.path.exists(_own(pid)):
        raise ValueError('Step %d has no changes from the editor' % pid)
    if not _original(pid) and pid != next_free() - 1:
        raise ValueError('New steps are numbered in order, so remove step %d first' % (next_free() - 1))
    before = _backup(_own(pid), _text_edit(pid), _stash(pid))
    try:
        os.remove(_own(pid))
        if os.path.exists(_stash(pid)):
            os.replace(_stash(pid), _text_edit(pid))
        if qkfix.fix_files():
            result = qkfix.build_fixes(MODULE)
            if result['warnings']:
                raise ValueError('; '.join(result['warnings']))
    except Exception:
        _restore(before)
        raise
    return {'reverted': True}


def snippets(q, limit=40):
    """Actions and conditions copied from the game's own scripts, to reuse."""
    q = q.strip().lower()
    if len(q) < 2:
        return []
    found = {}
    for r in qkquests.query("SELECT text FROM phrase WHERE module=? AND kind='phrase' AND text LIKE ?",
                            (MODULE, '%' + q + '%')):
        for line in r['text'].split('\n'):
            line = line.strip()
            if q not in line.lower() or 'WriteToLog' in line:
                continue
            if line.startswith('if (') and line.endswith(') {'):
                found[('if', line[4:-3])] = found.get(('if', line[4:-3]), 0) + 1
            elif line.endswith(';') and not line.startswith(('say(', '}', 'phrase ')) and line.count('(') == line.count(')'):
                found[('code', line[:-1])] = found.get(('code', line[:-1]), 0) + 1
    return [{'k': k, 'text': t} for (k, t), _ in sorted(found.items(), key=lambda x: -x[1])[:limit]]
