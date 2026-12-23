"""Queries, checks and Mermaid diagrams over work/quests.db."""
import json, re
from qkcore import connect

PKEY = 's.module=p.module AND s.pid=p.id AND s.pkind=p.kind'


def rows(con, sql, args=()):
    return [dict(r) for r in con.execute(sql, args)]


def parse_ref(ref):
    """'HardLife:4196', '4196' (HardLife) or 'e6q:conv:12' -> (module, kind, id)."""
    parts = str(ref).split(':')
    if len(parts) == 1:
        return 'HardLife', 'phrase', int(parts[0])
    if len(parts) == 2:
        return parts[0], 'phrase', int(parts[1])
    return parts[0], parts[1], int(parts[2])


def key(module, kind, pid):
    return '%s:%d' % (module, pid) if kind == 'phrase' else '%s:%s:%d' % (module, kind, pid)


def _decorate(r):
    r['ref'] = key(r['module'], r['pkind'], r['pid'])
    r['guard'] = json.loads(r['guard']) if r.get('guard') else []
    return r


def search(q, limit=60, con=None):
    con = con or connect()
    like = '%' + q + '%'
    names = rows(con, 'SELECT module,kind,id,name FROM phrase WHERE name LIKE ? LIMIT ?', (like, limit))
    for n in names:
        n['ref'] = key(n['module'], n['kind'], n['id'])
    where, args = 's.say LIKE ? OR s.text LIKE ?', [like, like]
    if q.isdigit():
        where, args = where + ' OR s.strid=?', args + [int(q)]
    hits = rows(con, 'SELECT s.*, p.name FROM stmt s JOIN phrase p ON %s WHERE %s ORDER BY s.say IS NULL, s.sid LIMIT ?'
                % (PKEY, where), args + [limit])
    return {'phrases': names, 'statements': [_decorate(h) for h in hits]}


def strid(number, con=None):
    """Every statement that shows the base game text with this strID."""
    con = con or connect()
    hits = rows(con, 'SELECT s.*, p.name FROM stmt s JOIN phrase p ON %s WHERE s.strid=? ORDER BY s.sid LIMIT 500'
                % PKEY, (number,))
    return [_decorate(h) for h in hits]


def bindings(con, module, pid):
    return rows(con, """SELECT b.tmodule, b.obj, b.method, o.name FROM bind b
                        LEFT JOIN obj o ON o.module=b.tmodule AND o.id=b.obj
                        WHERE b.pmodule=? AND b.pid=? GROUP BY 1,2,3""", (module, pid))


def callers(con, module, pid, _replaced=True):
    """Direct calls, plus calls of a method name this phrase is bound to."""
    direct = rows(con, """SELECT DISTINCT s.module,s.pid,s.pkind,p.name,'direct call' AS how FROM ref r
        JOIN stmt s ON s.sid=r.sid JOIN phrase p ON %s
        WHERE r.kind='phrase' AND r.tmodule=? AND r.key=?""" % PKEY, (module, str(pid)))
    via = []
    for b in bindings(con, module, pid):
        objname = b['name'] or ''
        for c in rows(con, """SELECT DISTINCT s.module,s.pid,s.pkind,p.name,s.text FROM ref r
            JOIN stmt s ON s.sid=r.sid JOIN phrase p ON %s
            WHERE r.kind='method' AND r.key=? COLLATE NOCASE LIMIT 400""" % PKEY, (b['method'],)):
            m = re.search(r'(?:Object\^?\[\d+:([^\]]+)\])\.' + re.escape(b['method']) + r'\b', c['text'])
            if m and objname and m.group(1) != objname:
                continue                                    # explicitly a different object
            c['how'] = ('calls %s.%s' if m else 'calls .%s (object chosen at run time)') % (
                (objname, b['method']) if m else (b['method'],))
            del c['text']
            via.append(c)
    if _replaced:                                   # whatever reached the phrase it replaces now reaches this one
        for r in con.execute('SELECT old FROM rep WHERE module=? AND new=?', (module, pid)).fetchall():
            for c in callers(con, 'e6q', r[0], False):
                c['how'] += ' (via replaced e6q:%d)' % r[0]
                via.append(c)
    seen, out = set(), []
    for c in sorted(direct + via, key=lambda c: 'run time' in c['how']):   # certain callers first
        c['ref'] = key(c['module'], c['pkind'], c['pid'])
        if c['ref'] not in seen:
            seen.add(c['ref'])
            out.append(c)
    return out


def phrase(ref, con=None):
    con = con or connect()
    module, kind, pid = parse_ref(ref)
    r = con.execute('SELECT * FROM phrase WHERE module=? AND kind=? AND id=?', (module, kind, pid)).fetchone()
    if not r:
        raise ValueError('No phrase %s' % ref)
    out = dict(r, ref=key(module, kind, pid))
    out['statements'] = [_decorate(x) for x in rows(
        con, 'SELECT * FROM stmt WHERE module=? AND pkind=? AND pid=? ORDER BY seq', (module, kind, pid))]
    calls = {}
    for c in rows(con, """SELECT r.tmodule, r.key, p.name FROM ref r JOIN stmt s ON s.sid=r.sid
                          LEFT JOIN phrase p ON p.module=r.tmodule AND p.kind='phrase' AND p.id=CAST(r.key AS INTEGER)
                          WHERE r.kind='phrase' AND s.module=? AND s.pkind=? AND s.pid=?""", (module, kind, pid)):
        if int(c['key']) >= 0:
            calls['%s:%s' % (c['tmodule'], c['key'])] = c['name'] or ''
    out['calls'] = calls
    out['called_by'] = callers(con, module, pid) if kind == 'phrase' else []
    out['bound_as'] = bindings(con, module, pid) if kind == 'phrase' else []
    rep = con.execute('SELECT module,new FROM rep WHERE old=?', (pid,)).fetchall() if module == 'e6q' else []
    out['replaced_by'] = ['%s:%d' % (m, n) for m, n in rep]
    return out


def trace(effect, limit=80, depth=2, con=None):
    """Every place that does `effect` (e.g. BecomeHostile), the conditions on it, and what leads there."""
    con = con or connect()
    hits = rows(con, """SELECT s.*, p.name FROM stmt s JOIN phrase p ON %s
                        WHERE s.text LIKE ? AND s.kind NOT IN ('if','event') ORDER BY s.sid LIMIT ?""" % PKEY,
                ('%' + effect + '%', limit))
    cache = {}

    def up(module, kind, pid, d, seen):
        if kind != 'phrase' or d == 0:
            return []
        if (module, pid) not in cache:
            cache[(module, pid)] = callers(con, module, pid)
        out = []
        for c in cache[(module, pid)][:6]:
            if c['ref'] not in seen:
                out.append({'ref': c['ref'], 'name': c['name'], 'how': c['how'],
                            'from': up(c['module'], c['pkind'], c['pid'], d - 1, seen | {c['ref']})})
        return out

    for h in hits:
        _decorate(h)
        h['reached_from'] = up(h['module'], h['pkind'], h['pid'], depth, {h['ref']})
    return hits


def symbol(name, limit=120, con=None):
    """Where an attribute, object name, event or place is read and written."""
    con = con or connect()
    out = []
    for o in rows(con, 'SELECT module,id,name FROM obj WHERE name=? COLLATE NOCASE', (name,)):
        out += rows(con, """SELECT s.*, p.name, r.mode, 'object' AS what FROM ref r JOIN stmt s ON s.sid=r.sid
            JOIN phrase p ON %s WHERE r.kind='object' AND r.tmodule=? AND r.key=? LIMIT ?""" % PKEY,
                    (o['module'], str(o['id']), limit))
    out += rows(con, """SELECT s.*, p.name, r.mode, r.kind AS what FROM ref r JOIN stmt s ON s.sid=r.sid
        JOIN phrase p ON %s WHERE r.kind IN ('attr','event','place','func','method') AND r.key=? COLLATE NOCASE
        LIMIT ?""" % PKEY, (name, limit))
    return [_decorate(x) for x in out[:limit]]


# ---------------------------------------------------------------- checks
CHECKS = {
    'missing-phrase': 'A call or method binding points at a phrase number that does not exist.',
    'flag-never-set': 'Code tests `x has NAME` but no script ever creates or assigns NAME.',
    'event-never-thrown': 'A literal event is waited for but no script throws it (the engine may still).',
    'unknown-place': 'A place name that no sector file defines (some, like "random", are engine keywords).',
    'replaced-twice': 'Two modules replace the same base-game phrase; only the later one runs.',
    'unreachable': 'Phrase that nothing calls, binds or replaces into. Often dead or engine-invoked code.',
}

NOISY = ('event-never-thrown', 'unreachable')   # run by name only: many are engine-driven


def checks(which=None, con=None):
    con = con or connect()
    out = []

    def add(check, module, pid, pkind, detail):
        out.append({'check': check, 'ref': key(module, pkind, pid), 'detail': detail})

    def want(c):
        return which == c or (which is None and c not in NOISY)

    if want('missing-phrase'):
        for r in rows(con, """SELECT DISTINCT s.module,s.pid,s.pkind,r.tmodule,r.key,s.text FROM ref r JOIN stmt s ON s.sid=r.sid
              WHERE r.kind='phrase' AND CAST(r.key AS INTEGER)>0 AND NOT EXISTS
              (SELECT 1 FROM phrase p WHERE p.module=r.tmodule AND p.kind='phrase' AND p.id=CAST(r.key AS INTEGER))"""):
            add('missing-phrase', r['module'], r['pid'], r['pkind'],
                'refers to %s:%s: %s' % (r['tmodule'], r['key'], r['text'][:120]))
    if want('flag-never-set'):
        for r in rows(con, """SELECT r.key, COUNT(*) n, MIN(r.sid) sid FROM ref r WHERE r.kind='attr' AND r.mode='has'
              AND r.key NOT IN (SELECT key FROM ref WHERE kind='attr' AND mode='w') GROUP BY r.key ORDER BY n DESC"""):
            s = con.execute('SELECT module,pid,pkind FROM stmt WHERE sid=?', (r['sid'],)).fetchone()
            add('flag-never-set', s['module'], s['pid'], s['pkind'], '"%s" tested %d time(s)' % (r['key'], r['n']))
    if want('event-never-thrown'):
        for r in rows(con, """SELECT r.key, COUNT(*) n, MIN(r.sid) sid FROM ref r WHERE r.kind='event' AND r.mode='ref'
              AND r.key NOT IN (SELECT key FROM ref WHERE kind='event' AND mode='throw')
              AND r.key NOT IN ('t1','t2','') GROUP BY r.key"""):
            s = con.execute('SELECT module,pid,pkind,text FROM stmt WHERE sid=?', (r['sid'],)).fetchone()
            if 'throw_event' not in s['text']:
                add('event-never-thrown', s['module'], s['pid'], s['pkind'], '"%s" (%d)' % (r['key'], r['n']))
    if want('unknown-place'):
        for r in rows(con, """SELECT DISTINCT s.module,s.pid,s.pkind,r.key,s.text FROM ref r JOIN stmt s ON s.sid=r.sid
              WHERE r.kind='place' AND lower(r.key) NOT IN (SELECT lower(name) FROM place)"""):
            add('unknown-place', r['module'], r['pid'], r['pkind'], '"%s" in %s' % (r['key'], r['text'][:100]))
    if want('replaced-twice'):
        for r in rows(con, 'SELECT old, group_concat(module||":"||new, ", ") g FROM rep GROUP BY old HAVING COUNT(DISTINCT module)>1'):
            add('replaced-twice', 'e6q', r['old'], 'phrase', r['g'])
    if want('unreachable'):
        for r in rows(con, """SELECT p.module,p.id,p.name FROM phrase p WHERE p.kind='phrase' AND p.id>0
              AND NOT EXISTS (SELECT 1 FROM ref r WHERE r.kind='phrase' AND r.tmodule=p.module AND r.key=CAST(p.id AS TEXT))
              AND NOT EXISTS (SELECT 1 FROM bind b WHERE b.pmodule=p.module AND b.pid=p.id)
              AND NOT EXISTS (SELECT 1 FROM rep x WHERE x.module=p.module AND x.new=p.id)
              AND NOT (p.module='e6q' AND EXISTS (SELECT 1 FROM rep x WHERE x.old=p.id))"""):
            add('unreachable', r['module'], r['id'], 'phrase', r['name'])
    return out


# ---------------------------------------------------------------- diagrams
def _esc(s, n=90):
    s = re.sub(r'\s+', ' ', s).strip()
    if len(s) > n:
        s = s[:n - 3] + '...'
    return s.replace('&', '&amp;').replace('"', "'").replace('<', '&lt;').replace('>', '&gt;').replace('#', 'no.')


def diagram(ref, max_nodes=150, con=None):
    """Mermaid flowchart of one phrase's dialogue, rebuilt from statement order and nesting depth."""
    p = phrase(ref, con)
    st = [s for s in p['statements'] if 'WriteToLog' not in s['text'] and 'WriteToHLALog' not in s['text']]
    lines = ['flowchart TD', '  start(["%s"])' % _esc(p['name'] or p['ref'])]
    clicks, count = [], [0]
    PLAIN = ('cmd', 'set', 'bind', 'throw')

    def plain(s):
        return s['kind'] in PLAIN and s['text'] not in ('stop_chat', 'end_chat', 'wait_choice', 'ask_choice')

    def node(s, run=()):
        count[0] += 1
        n = 'n%d' % s['sid']
        k, t = s['kind'], s['say'] if s['say'] is not None else s['text']
        if run:                                          # several actions in a row share one box
            body = [_esc(x['text'], 60) for x in run[:4]]
            if len(run) > 4:
                body.append('+%d more' % (len(run) - 4))
            lines.append('  %s["%s"]' % (n, '<br/>'.join(body)))
        elif k == 'say':
            tag = '#%d ' % s['strid'] if s['strid'] is not None else ''
            lines.append('  %s["%s"]' % (n, _esc(tag + 'NPC: ' + t)))
        elif k == 'answer':
            lines.append('  %s(["%s"])' % (n, _esc('You: ' + t)))
        elif k in ('if', 'switch', 'loop', 'event'):
            lines.append('  %s{"%s"}' % (n, _esc(t, 70)))
        elif k == 'call':
            lines.append('  %s[["%s"]]' % (n, _esc(t, 70)))
            m = re.search(r'Phrase(\^?)\[-?(\d+)', t)
            if m:
                target = '%s:%s' % (p['module'] if m.group(1) else 'e6q', m.group(2))
                clicks.append('  click %s call qkOpen("%s")' % (n, target))
        else:
            lines.append('  %s>"%s"]' % (n, _esc(t, 70)))
        return n

    def body_end(i, depth):
        while i < len(st) and st[i]['depth'] > depth:
            i += 1
        return i

    def block(i, end, depth, heads):
        """Emit st[i:end], whose statements sit at `depth` or deeper. heads = [(node, edge label)] to link from."""
        while i < end and count[0] < max_nodes:
            s = st[i]
            if s['depth'] > depth:
                heads = block(i, body_end(i, depth), s['depth'], heads)
                i = body_end(i, depth)
                continue
            if s['kind'] == 'answer':                    # consecutive answers are alternatives
                exits = []
                while i < end and st[i]['depth'] == depth and st[i]['kind'] == 'answer':
                    n = node(st[i])
                    link(heads, n)
                    j = body_end(i + 1, depth)
                    exits += block(i + 1, j, depth + 1, [(n, '')])
                    i = j
                heads = exits
                continue
            if plain(s):
                j = i
                while j < end and st[j]['depth'] == depth and plain(st[j]):
                    j += 1
                n = node(s, st[i:j])
                link(heads, n)
                heads, i = [(n, '')], j
                continue
            n = node(s)
            link(heads, n)
            i += 1
            if s['kind'] in ('if', 'switch', 'loop', 'event'):
                stop, tails, labels = body_end(i, depth), [], set()
                while i < stop:                          # one run per branch, told apart by the guard
                    cond = st[i]['guard'][depth]
                    j = i
                    while j < stop and st[j]['guard'][depth] == cond:
                        j += 1
                    if s['kind'] == 'if':
                        label = 'no' if cond.startswith('not ') else 'yes'
                    elif s['kind'] == 'switch':
                        label = cond.split(' is ')[-1]
                    else:
                        label = 'then'
                    labels.add(label)
                    tails += block(i, j, depth + 1, [(n, label)])
                    i = j
                if s['kind'] == 'if':
                    tails += [(n, x) for x in ('yes', 'no') if x not in labels]
                else:
                    tails.append((n, ''))
                heads = tails
            elif s['text'] in ('stop_chat', 'end_chat'):
                heads = []
            else:
                heads = [(n, '')]
        return heads

    def link(heads, n):
        for h, label in heads:
            lines.append('  %s -->%s %s' % (h, '|%s|' % _esc(label, 30) if label else '', n))

    block(0, len(st), 0, [('start', '')])
    if count[0] >= max_nodes:
        lines.append('  cut["diagram cut at %d nodes"]' % max_nodes)
    return '\n'.join(lines + clicks)


def quest_map(obj, con=None):
    """Mermaid graph of one object's methods (a quest or NPC) and the calls between them."""
    con = con or connect()
    ps = rows(con, "SELECT module,id,name,method FROM phrase WHERE object=? COLLATE NOCASE AND kind='phrase'", (obj,))
    if not ps:
        raise ValueError('No object named %s' % obj)
    ids = {(p['module'], p['id']): p for p in ps}
    nid = lambda m, i: 'p_%s_%d' % (m, i)
    lines, edges, extra = ['flowchart LR'], set(), {}
    for p in ps:
        lines.append('  %s["%s"]' % (nid(p['module'], p['id']), _esc(p['method'], 60)))
        lines.append('  click %s call qkOpen("%s:%d")' % (nid(p['module'], p['id']), p['module'], p['id']))
        for r in con.execute("""SELECT DISTINCT r.tmodule, CAST(r.key AS INTEGER) FROM ref r JOIN stmt s ON s.sid=r.sid
                                WHERE r.kind='phrase' AND s.module=? AND s.pid=? AND s.pkind='phrase'""",
                             (p['module'], p['id'])):
            t = (r[0], r[1])
            if t[1] < 0:
                continue
            if t not in ids:
                q = con.execute("SELECT name FROM phrase WHERE module=? AND id=? AND kind='phrase'", t).fetchone()
                extra[t] = q[0] if q and q[0] else '%s:%d' % t
            edges.add((nid(p['module'], p['id']), nid(*t)))
    for t, name in extra.items():
        lines.append('  %s[["%s"]]' % (nid(*t), _esc(name, 60)))
        lines.append('  click %s call qkOpen("%s:%d")' % (nid(*t), t[0], t[1]))
    lines += ['  %s --> %s' % e for e in sorted(edges)]
    return '\n'.join(lines)
