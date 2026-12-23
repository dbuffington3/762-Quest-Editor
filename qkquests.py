"""Turn the indexed scripts into quests a person can read, and keep them in the database.

index()  fills quest / quest_step / quest_text (rebuilt by "qk.py build")
notes    live in work/notes.db, which a rebuild never touches
"""
import json, os, re, sqlite3, time

import qkcore
import qkflow
import qkpeople
import qktalk, qkfix, qkq, qksave

NOTES = os.path.join(qkcore.WORK, 'notes.db')
STRING = r'"((?:[^"\\]|\\.)*)"'
TEXT = r'(?:@str\(\d+, )?' + STRING                 # base game wording is printed as @str(id, "...")

# lifecycle method -> (order, heading a player would understand)
HERE = os.path.dirname(os.path.abspath(__file__))
STAGES = {
    'TakeQuest': (1, 'When you take the quest'),
    'GoalReached': (2, 'When the goal is achieved'),
    'CompleteQuest': (3, 'When you hand it in'),
    'GoalFailed': (4, 'If it goes wrong'),
    'FailQuest': (5, 'When it is marked as failed'),
}
ENDINGS = ('CompleteQuest', 'GoalReached', 'GoalFailed', 'FailQuest')
STATE_WORDS = {'-11110': 'not taken yet', '-11109': 'in progress', '-11108': 'goal achieved',
               '-11107': 'gone wrong', '-11106': 'completed', '-11105': 'failed'}

SCHEMA = """
CREATE TABLE quest(key TEXT PRIMARY KEY, title TEXT, module TEXT, people TEXT, search TEXT);
CREATE TABLE quest_step(quest TEXT, ord INTEGER, seq INTEGER, heading TEXT, module TEXT, pid INTEGER, effects TEXT);
CREATE TABLE quest_flow(quest TEXT, ord INTEGER, label TEXT, who TEXT, cond TEXT, does TEXT);
CREATE TABLE quest_talk(quest TEXT, ord INTEGER, part TEXT, who TEXT, tree TEXT);
CREATE TABLE quest_offer(quest TEXT, ord INTEGER, part TEXT, who TEXT, detail TEXT);
CREATE TABLE person(label TEXT PRIMARY KEY, name TEXT, role TEXT, place TEXT);
CREATE TABLE quest_text(tid INTEGER PRIMARY KEY, quest TEXT, module TEXT, pid INTEGER, kind TEXT, who TEXT,
                        stage TEXT, text TEXT, editable INTEGER);
CREATE INDEX ix_qtext ON quest_text(quest);
CREATE INDEX ix_qstep ON quest_step(quest);
"""


def words(code):
    """IgnasioAnberto -> Ignasio Anberto."""
    return re.sub(r'(?<=[a-z])(?=[A-Z0-9])|(?<=[0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])', ' ', code).strip()


def unquote(s):
    return re.sub(r'\\(.)', lambda m: {'n': '\n', 't': '\t'}.get(m.group(1), m.group(1)), s)


class Names:
    def __init__(self, con, titles):
        self.obj = {(m, i): n for m, i, n in con.execute('SELECT module,id,name FROM obj')}
        self.titles = titles

    def of_code(self, code):
        return self.titles.get(code) or words(code)

    def of(self, ref, quest):
        """A readable name for Object[601] / Object^[1:Bank2Depozit] / ObjectRef[0]."""
        if ref.startswith('ObjectRef'):
            return self.titles.get(quest, words(quest))
        m = re.match(r'Object(\^?)\[(\d+)(?::(\w+))?\]', ref)
        if not m:
            return ref
        code = m.group(3) or self.obj.get(('HardLife' if m.group(1) else 'e6q', int(m.group(2))))
        if int(m.group(2)) == 601 and not m.group(1):
            return 'you'
        if not code:
            return 'someone (#%s)' % m.group(2)
        return self.titles.get(code) or words(code)


def trigger(expr, names, quest):
    """When a deferred action fires, in words."""
    m = re.search(r'event_id\("T([12])"\) \+ (\d+)', expr)
    if m:
        n = int(m.group(2))
        if m.group(1) == '1':
            return 'After %d second%s' % (n, '' if n == 1 else 's')
        return 'After %d days' % (n // 24) if n >= 48 and n % 24 == 0 else 'After %d hour%s' % (n, '' if n == 1 else 's')
    out = []
    for pattern, phrase in ((r'"Killed finally " \+ (\S+?)\.ININame', '%s is killed'),
                            (r'"Character " \+ \((\S+?)\.ININame \+ " left sector"', '%s leaves the map'),
                            (r'"Sector " \+ \((\S+?)\.MySector\.Name \+ " unloading', "you leave %s's map")):
        for ref in re.findall(pattern, expr):
            who = names.of(ref, quest)
            out.append(('you leave the map' if who == 'you' else phrase % who))
    return 'When ' + ' or '.join(out) if out else 'Later, when something happens'


def effect(line, names, quest):
    """One script statement as a sentence, or None if it is bookkeeping."""
    s = line.strip().rstrip(';')
    ref = r'(Object\^?\[[^\]]+\]|ObjectRef\[0\])'
    m = re.match(r'on_event\^?\(-?\d+, (.+?), ((?:if \(.*?\) \{ )?(?:%s\.\w+\(.*?\)|\w+\(.*?\)|call Phrase.*?)(?:; \})?), \d' % ref, s)
    if m:
        inner = effect(re.sub(r'^if \(.*?\) \{ |; \}$', '', m.group(2)), names, quest)
        return '%s: %s' % (trigger(m.group(1), names, quest), inner or 'the story moves on')
    rules = [
        (r'Object\[601\]\.AddMoney\((-?\d+)\)', lambda m: 'You %s %s' % ('get' if int(m[1]) > 0 else 'pay', '{:,}'.format(abs(int(m[1]))))),
        (r'Object\[601\]\.AddMoney\(', lambda m: 'You get money (the amount depends on the game so far)'),
        (ref + r'\.ChangePlayerReputation\((-?\d+)\)', lambda m: 'Your reputation with %s %+d' % (names.of(m[1], quest), int(m[2]))),
        (ref + r'\.ChangeReputation\((-?\d+)\)', lambda m: "%s's reputation %+d" % (names.of(m[1], quest), int(m[2]))),
        (r'Object\[601\]\.ChangeProfessionalship\((-?\d+)\)', lambda m: 'Your professionalism %+d' % int(m[1])),
        (ref + r'\.AddItem\("([^"]+)"', lambda m: '%s: %s' % (('You receive' if names.of(m[1], quest) == 'you' else names.of(m[1], quest) + ' receives'), m[2].replace('_', ' '))),
        (ref + r'\.DelItem\("([^"]+)"', lambda m: '%s: %s' % (('You hand over' if names.of(m[1], quest) == 'you' else names.of(m[1], quest) + ' loses'), m[2].replace('_', ' '))),
        (ref + r'\.BecomeHostile', lambda m: '%s turns hostile' % names.of(m[1], quest)),
        (ref + r'\.BecomeEnemy\((.+?)\)', lambda m: '%s becomes an enemy of %s' % (names.of(m[1], quest), names.of(m[2], quest))),
        (ref + r'\.BecomeNeutral', lambda m: '%s stops fighting' % names.of(m[1], quest)),
        (ref + r'\.(Show)\(\)', lambda m: '%s appears in the world' % names.of(m[1], quest)),
        (ref + r'\.GoalReached\(\)', lambda m: 'The goal of "%s" counts as achieved' % names.of(m[1], quest)),
        (ref + r'\.GoalFailed\(\)', lambda m: '"%s" goes wrong' % names.of(m[1], quest)),
        (ref + r'\.CompleteQuest\(\)', lambda m: '"%s" is completed' % names.of(m[1], quest)),
        (ref + r'\.FailQuest\(\)', lambda m: '"%s" is failed' % names.of(m[1], quest)),
        (ref + r'\.TakeQuest\(', lambda m: 'Starts the quest "%s"' % names.of(m[1], quest)),
        (r'MakeExplosion\("([^"]+)", "([^"]+)"\)', lambda m: '%s explodes at "%s"' % (m[2], m[1])),
    ]
    for pattern, say in rules:
        m = re.match(pattern, s)
        if m:
            return say(m)
    return None


def speaker(method):
    m = re.match(r'(?:RelatedConversationFor|ResolveQuestFor|PrintRelatedUserChoices|PrintCompletedUserChoices|TalkAbout|JustTalk)_(\w+)', method)
    return words(m.group(1)) if m else ''


def index(con):
    """Build the quest tables from the already indexed phrase table."""
    con.executescript(SCHEMA)
    cols = 'module,id,name,object,method,text,kind'
    phrases = [dict(zip(cols.split(','), r)) for r in con.execute(
        "SELECT %s FROM phrase WHERE kind IN ('phrase','initial','conv') ORDER BY module='HardLife', id" % cols)]
    by_id = {(p['module'], p['id']): p for p in phrases if p['kind'] == 'phrase'}   # many replies are unnamed phrases

    titles = {}
    for p in phrases:                      # HardLife comes last, so its title wins
        for code, title in re.findall(r'Object\^?\[\d+:(\w+)\]\.RegisterMe\((?:@str\(\d+, )?' + STRING, p['text']):
            if not title.lower().endswith('.ini'):
                titles[code] = unquote(title).strip()

    quests = {}
    for p in phrases:
        if p['object'] and p['method'] in STAGES:
            quests.setdefault(p['object'], {})
    for p in phrases:
        if p['object'] in quests:          # a HardLife method replaces the base game's one of the same name
            quests[p['object']][p['method']] = p
    for code, place in qkpeople.place_names(phrases).items():
        titles.setdefault(code, place)
    names = Names(con, titles)
    givers, attrs = {}, {}                  # quest code -> [(person code, prerequisite code)], fixed attributes
    for p in phrases:
        for giver, code, before in re.findall(r'(Object\^?\[\d+(?::\w+)?\])\.AddQuest\((Object\^?\[\d+:\w+\]), (Object\^?\[\d+(?::\w+)?\])\);', p['text']):
            code = re.search(r':(\w+)', code)[1]
            prior = None if re.match(r'Object\^?\[0[\]:]', before) else before
            if (giver, prior) not in givers.setdefault(code, []):
                givers[code].append((giver, prior))
        for code, attr, value in re.findall(r'Object\^?\[\d+:(\w+)\]\.add_attr\(0, "(\w+)", (-?\d+)\);', p['text']):
            attrs[(code, attr)] = value
    moved = dict(con.execute("SELECT old, new FROM rep WHERE module='HardLife'"))

    cast = qkpeople.people(phrases, names, words)
    con.executemany('INSERT INTO person VALUES(?,?,?,?)', [(k, *v) for k, v in cast.items()])

    groups = {}
    for code, methods in sorted(quests.items(), key=lambda kv: min(p['id'] for p in kv[1].values())):
        module = 'HardLife' if any(p['module'] == 'HardLife' for p in methods.values()) else 'e6q'
        groups.setdefault((titles.get(code) or words(code), module), []).append((code, methods))

    for (title, module), parts in groups.items():
        # a part that another one has to wait for comes first
        parts.sort(key=lambda kv: sum(1 for _, prior in givers.get(kv[0], []) if prior and
                                      any(':%s]' % other in prior for other, _ in parts)))
        key_name = parts[0][0]
        people, found, hay_codes = [], [], []
        for number, (code, methods) in enumerate(parts, 1):
            part = 'Part %d: ' % number if len(parts) > 1 else ''
            add_part(con, names, by_id, key_name, code, methods, part, people, found)
            add_talk(con, names, by_id, key_name, code, methods, number, part, givers.get(code, []), attrs)
            hay_codes += [code, words(code)]
        real = [' '.join(cast[x]) for x in people if x in cast]
        hay = ' '.join([title] + hay_codes + people + real + [f for f in found]).lower()
        con.execute('INSERT INTO quest VALUES(?,?,?,?,?)', (key_name, title, module, json.dumps(people), hay))


def add_talk(con, names, by_id, key_name, code, methods, number, part, givers, attrs):
    """Dialogue trees per person, and what it takes to be offered the quest."""
    speech = qktalk.Speech(code, names, attrs, effect)
    persons = []
    for method in methods:
        m = re.match(r'(?:PrintRelatedUserChoices|PrintCompletedUserChoices)_(\w+)', method)
        if m and m[1] not in persons:
            persons.append(m[1])
    order = [r[0] for r in con.execute('SELECT who FROM quest_flow WHERE quest=? AND ord/100=? ORDER BY ord',
                                       (key_name, number if part else 0))]
    persons.sort(key=lambda x: order.index(names.of_code(x)) if names.of_code(x) in order else 99)
    offered = False
    for n, person in enumerate(persons):
        talk = qktalk.conversation(person, methods, speech, by_id, set())
        who = names.of_code(person)
        if any(o['offer'] for o in talk):
            prior = [b for g, b in givers if b and names.of(g, code) == who]
            detail = qktalk.offer(person, code, methods, talk, prior, speech, lambda ref: names.of(ref, code))
            own = 'you have finished "%s" (completed or failed, either counts)' % names.titles.get(code)
            detail['need'] = ['you have finished the earlier part of this quest' if x == own else x for x in detail['need']]
            con.execute('INSERT INTO quest_offer VALUES(?,?,?,?,?)', (key_name, number * 100 + n, part, who, json.dumps(detail)))
            offered = True
        for o in talk:
            o.pop('raw_conds', None)
        if talk:
            con.execute('INSERT INTO quest_talk VALUES(?,?,?,?,?)', (key_name, number * 100 + n, part, who, json.dumps(talk)))
    if not offered:
        callers = sorted({r[0] for r in con.execute(
            "SELECT object FROM phrase WHERE kind='phrase' AND object!=? AND instr(text, ?)",
            (code, ':%s].TakeQuest(' % code))})
        how = 'No conversation offers it: the game starts it itself'
        callers = [c for c in callers if c]
        if callers:
            how += ' (from %s)' % ', '.join(names.of_code(c) for c in callers if c)
        con.execute('INSERT INTO quest_offer VALUES(?,?,?,?,?)',
                    (key_name, number * 100, part, '', json.dumps({'need': [how], 'accept': [], 'otherwise': '', 'ask': ''})))


def add_part(con, names, by_id, key_name, code, methods, part, people, spoken):
        seen, found = set(), []
        for method in methods:
            m = re.match(r'(?:RelatedTo|CompletedFor|RelatedConversationFor)_(\w+)', method)
            if m and words(m.group(1)) not in people:
                people.append(words(m.group(1)))

        # walk the quest's own methods and every sub-phrase they call
        order = sorted(methods.values(), key=lambda p: (STAGES.get(p['method'], (9,))[0], p['id']))
        queue = [(p, p['method'], speaker(p['method'])) for p in order]
        while queue:
            p, method, who = queue.pop(0)
            key = (p['module'], p['id'])
            if key in seen:
                continue
            seen.add(key)
            stage = STAGES.get(method, (9, ''))[1]
            editable = p['module'] == 'HardLife'
            text = p['text']
            for m in re.finditer(r'call Phrase\[5\]\(ObjectRef\[1\] = ObjectRef\[0\], StringFlag\[6\] = ' + TEXT, text):
                found.append(('journal', '', stage, unquote(m[1]), editable, key))
            for m in re.finditer(r'PrintToJournalExact\(\d, ' + TEXT + ', ' + TEXT, text):
                found.append(('journal', '', stage, unquote(m[2]), editable, key))
            for m in re.finditer(r'call Phrase\[8\]\(Flag\[9\] = \d, StringFlag\[10\] = ' + TEXT, text):
                found.append(('news', '', stage, unquote(m[1]), editable, key))
            # conversation, in the order it is written: replies, your choices and shouted lines
            for m in re.finditer(r'(?:(\bsay\()|(^\s*answer \()|(\.Say\())' + TEXT, text, re.M):
                kind = 'reply' if m[1] else 'answer' if m[2] else 'line'
                found.append((kind, who, stage, unquote(m[4]), editable, key))
            for ref in qkflow.sub_calls(p):
                sub = by_id.get(ref)
                if sub and (not sub['object'] or sub['object'] == code):
                    queue.append((sub, method, who))

        paid, stage_phrases = [], {(p['module'], p['id']) for p in order if p['method'] in STAGES}
        for key in sorted(seen - stage_phrases):              # rewards handed out while talking
            for line in by_id[key]['text'].split('\n'):
                if re.match(r'\s*Object\[601\]\.(AddMoney|ChangeProfessionalship|AddItem|DelItem)\(', line):
                    e = effect(line, names, code)
                    if e and e not in paid:
                        paid.append(e)
        if paid:
            con.execute('INSERT INTO quest_step VALUES(?,?,?,?,?,?,?)',
                        (key_name, int(part[5:-2] or 0) * 10 + 6, 0, part + 'Paid or handed over in conversations (depends on your answers)', '', 0, json.dumps(paid)))

        have = set()
        for kind, who, stage, text, editable, (mod, pid) in found:
            if text.strip() and (kind, mod, pid, text) not in have:
                have.add((kind, mod, pid, text))
                con.execute('INSERT INTO quest_text VALUES(NULL,?,?,?,?,?,?,?,?)',
                            (key_name, mod, pid, kind, who, stage, text, int(editable)))
                spoken.append(text)

        cards = qkflow.order(qkflow.people_of(methods, by_id, code, names, effect))
        for name, unless, only in qkflow.warnings(methods, code, names):
            text = 'The quest fails if %s dies' % name
            if unless:
                tellers = [c['who'] for c in cards if unless in c['sets']]
                teller = ' or '.join(tellers) or 'the right person'
                text += ' before you have %s' % ('got what you need from them' if teller == name else 'talked to ' + teller)
            if only:
                text += ' (%s)' % only
            cards.append({'label': 'Careful', 'who': '', 'when': [text], 'does': [], 'sets': set()})
        for n, c in enumerate(cards):
            con.execute('INSERT INTO quest_flow VALUES(?,?,?,?,?,?)', (key_name, int(part[5:-2] or 0) * 100 + n,
                        part + c['label'], c['who'], json.dumps(c['when']), json.dumps(c['does'])))

        for seq, p in enumerate(order):
            if p['method'] not in STAGES:
                continue
            effects = []
            for line in p['text'].split('\n'):
                e = effect(line, names, code)
                if e and e not in effects and not e.endswith('the story moves on'):
                    effects.append(e)
            con.execute('INSERT INTO quest_step VALUES(?,?,?,?,?,?,?)',
                        (key_name, int(part[5:-2] or 0) * 10 + STAGES[p['method']][0], seq, part + STAGES[p['method']][1], p['module'], p['id'], json.dumps(effects)))


# ---------------------------------------------------------------- reading
def notes_db():
    os.makedirs(os.path.dirname(NOTES), exist_ok=True)
    con = sqlite3.connect(NOTES)
    con.execute('CREATE TABLE IF NOT EXISTS note(quest TEXT PRIMARY KEY, body TEXT, flag TEXT, updated REAL)')
    return con


def all_notes():
    con = notes_db()
    try:
        return {q: {'body': b, 'flag': f, 'updated': u} for q, b, f, u in con.execute('SELECT * FROM note')}
    finally:
        con.close()


def save_note(quest, body, flag=''):
    if flag not in ('', 'broken', 'watch', 'ok'):
        raise ValueError('Unknown flag')
    con = notes_db()
    try:
        with con:
            if body.strip() or flag:
                con.execute('INSERT OR REPLACE INTO note VALUES(?,?,?,?)', (quest, body, flag, time.time()))
            else:
                con.execute('DELETE FROM note WHERE quest=?', (quest,))
    finally:
        con.close()


def query(sql, args=()):
    con = qkcore.connect()
    try:
        return [dict(r) for r in con.execute(sql, args)]
    finally:
        con.close()


def renamer():
    return qkpeople.Renamer({r['label']: (r['name'], r['role'], r['place']) for r in query('SELECT * FROM person')})


def introduce(q):
    """Put real names in a quest page and list who they are."""
    who = renamer()
    labels = list(dict.fromkeys(q['people'] + [f['who'] for f in q['flow'] if f['who']]
                                + [t['who'] for t in q['talks']] + [o['who'] for o in q['offers'] if o['who']]))
    q['persons'] = [dict(zip(('name', 'role', 'place'), who.table.get(x, (x, '', '')))) for x in labels]
    q['people'] = [who.name(x) for x in q['people']]
    for item in q['flow'] + q['talks'] + q['offers'] + q['texts']:
        item['who'] = who.name(item['who'])
    for f in q['flow']:
        f['cond'] = [who.sentence(x) for x in f['cond']]
        f['does'] = [who.sentence(x) for x in f['does']]
    for o in q['offers']:
        o['need'] = [who.sentence(x) for x in o['need']]
        o['accept'] = [who.sentence(x) for x in o['accept']]
    for s in q['steps']:
        s['effects'] = [who.sentence(x) for x in s['effects']]

    def walk(nodes):                 # conditions and effects only; spoken lines stay as written
        for n in nodes:
            if n['t'] == 'do':
                n['text'] = who.sentence(n['text'])
            elif n['t'] == 'if':
                n['cond'] = [who.sentence(x) for x in n['cond']]
                walk(n['then'])
                walk(n['other'])
            elif n['t'] == 'choice':
                for o in n['options']:
                    o['cond'] = [who.sentence(x) for x in o['cond']]
                    walk(o['then'])
    for t in q['talks']:
        for o in t['openers']:
            walk([{'t': 'choice', 'options': [o]}])


def status_map(journal):
    """title -> state; an ended state beats 'active' when one title has several records."""
    out = {}
    for r in journal:
        if out.get(r['title']) in (None, 'active'):
            out[r['title']] = r['state']
    return out


def listing(save=None):
    """Every quest with its status in the save and any note."""
    state = qksave.read(save)
    status, notes = status_map(state['quests']), all_notes()
    rows = query('SELECT key,title,module,people FROM quest ORDER BY title COLLATE NOCASE')
    who = renamer()
    for r in rows:
        r['people'] = [who.name(x) for x in json.loads(r['people'])]
        r['status'] = status.get(r['title'], '')
        r['flag'] = notes.get(r['key'], {}).get('flag', '')
        r['noted'] = r['key'] in notes
    known = {r['title'] for r in rows}
    for title, st in status.items():          # journal entries the scripts write without a quest object
        if title not in known:
            rows.append({'key': 'journal:' + title, 'title': title, 'module': '', 'people': [], 'status': st,
                         'flag': notes.get('journal:' + title, {}).get('flag', ''),
                         'noted': 'journal:' + title in notes})
    return {'save': state['save'], 'saves': [os.path.basename(p) for p in qksave.saves()][:40], 'quests': rows}


def search(text):
    """Keys of the quests whose title, people or text contain every word."""
    terms = [t for t in text.lower().split() if t]
    if not terms:
        return []
    sql = 'SELECT key FROM quest WHERE ' + ' AND '.join(['instr(search, ?)'] * len(terms))
    return [r['key'] for r in query(sql, terms)]


def page(key, save=None):
    state = qksave.read(save)
    row = query('SELECT key,title,module,people FROM quest WHERE key=?', (key,))
    if row:
        q = row[0]
        q['people'] = json.loads(q['people'])
    elif key.startswith('journal:'):
        q = {'key': key, 'title': key[8:], 'module': '', 'people': []}
    else:
        raise ValueError('No quest called %r' % key)
    records = [r for r in state['quests'] if r['title'] == q['title']]
    q['status'] = status_map(records).get(q['title'], '')
    q['save'] = state['save']
    q['diary'] = sorted({(e['day'], e['time'], e['text']) for r in records for e in r['entries']})
    q['note'] = all_notes().get(key, {'body': '', 'flag': ''})
    q['steps'] = query('SELECT heading,module,pid,effects FROM quest_step WHERE quest=? ORDER BY ord,seq', (key,))
    for s in q['steps']:
        s['effects'] = json.loads(s['effects'])
    q['flow'] = query('SELECT label,who,cond,does FROM quest_flow WHERE quest=? ORDER BY ord', (key,))
    for f in q['flow']:
        f['cond'], f['does'] = json.loads(f['cond']), json.loads(f['does'])
    q['offers'] = [{'part': r['part'], 'who': r['who'], **json.loads(r['detail'])}
                   for r in query('SELECT part,who,detail FROM quest_offer WHERE quest=? ORDER BY ord', (key,))]
    q['talks'] = [{'part': r['part'], 'who': r['who'], 'openers': json.loads(r['tree'])}
                  for r in query('SELECT part,who,tree FROM quest_talk WHERE quest=? ORDER BY ord', (key,))]
    q['texts'] = query('SELECT tid,module,pid,kind,who,stage,text,editable FROM quest_text WHERE quest=? ORDER BY tid', (key,))
    edits = read_edits()
    for t in q['texts']:
        new = edits.get((t['module'], t['pid']), {}).get(t['text'])
        t['changed_to'] = new
    introduce(q)
    pids = {(t['module'], t['pid']) for t in q['texts']} | {(s['module'], s['pid']) for s in q['steps']}

    ids = {}

    def number(n):                   # base game lines carry a strID into the game's text table
        at = n['module'], n['pid']
        if at not in ids:
            ids[at] = {unquote(m[2][1:-1]): int(m[1]) for r in query(
                "SELECT text FROM phrase WHERE module=? AND id=? AND kind='phrase'", at)
                for m in re.finditer(r'@str\((\d+), (%s)' % STRING, r['text'])}
        if n.get('raw') in ids[at]:
            n['strid'] = ids[at][n['raw']]

    def spoken(nodes):               # lines in the trees, including ones built from several pieces
        for n in nodes:
            if 'pid' in n:
                pids.add((n['module'], n['pid']))
                number(n)
                changed = {old.replace('^', '\n'): new.replace('^', '\n')
                           for old, new in edits.get((n['module'], n['pid']), {}).items() if len(old) > 8}
                if n['raw'] is None and changed:     # one pass, so new wording is never rewritten again
                    pattern = '|'.join(re.escape(x) for x in sorted(changed, key=len, reverse=True))
                    n['text'] = re.sub(pattern, lambda m: changed[m[0]], n['text'])
            for o in n.get('options', []):
                spoken([o])
            spoken(n.get('then', []))
            spoken(n.get('other', []))
    for t in q['talks']:
        spoken(t['openers'])
    q['pids'] = sorted(pid for module, pid in pids if module == 'HardLife')
    q['reworded'] = sum(len(v) for k, v in edits.items() if k in pids)
    q['brief'] = brief(key)
    refs = {'%s:%d' % p for p in pids}
    q['problems'] = []
    for c in qkq.checks(None):
        if c['ref'] in refs:
            q['problems'].append({'check': qkq.CHECKS[c['check']], 'detail': c['detail']})
    q['fixes'] = [os.path.basename(f) for f in qkfix.fix_files()
                  if any(mod != 'e6q' and pid in _cached(f, 'touched', _touched) for mod, pid in pids)]
    return q


def _touched(path):
    t = qkfix.read(path)
    return (set(qkfix.extract_phrases(t)) | {p for p, _, _ in qkfix.extract_phrase_replaces(t)}
            | {p for p, _ in qkfix.extract_phrase_appends(t)})


# ---------------------------------------------------------------- editing text
# Each edited phrase gets its own fix file holding the whole phrase. The wording changes are listed in its
# first line so they can be shown and undone one by one.
EDIT_MARK = '// questkit-text-edits: '


def edit_file(module, pid):
    return os.path.join(qkfix.FIXES, 'text-%s-%d.e1plus' % (module, pid))


_cache = {}


def _cached(path, what, make):
    stamp = os.stat(path).st_mtime_ns, os.stat(path).st_size
    hit = _cache.get((path, what))
    if not hit or hit[0] != stamp:
        hit = _cache[(path, what)] = (stamp, make(path))
    return hit[1]


def read_edits():
    """{(module, pid): {original text: new text}}"""
    out = {}
    for path in qkfix.fix_files():
        m = re.match(r'text-(\w+)-(\d+)\.e1plus$', os.path.basename(path))
        first = _cached(path, 'first', lambda p: qkfix.read(p).split('\n', 1)[0])
        if m and first.startswith(EDIT_MARK):
            out[(m[1], int(m[2]))] = dict(json.loads(first[len(EDIT_MARK):]))
    return out


def quote(s):
    return '"%s"' % s.replace('\\', '\\\\').replace('"', '\\"').replace('\r', '').replace('\n', '\\n')


def edit_text(tid, new):
    """Change one line of HardLife wording (or restore it when new is the original), then test-build."""
    row = query('SELECT module,pid,text,editable FROM quest_text WHERE tid=?', (int(tid),))
    if not row:
        raise ValueError('That line is no longer in the database; reload the page')
    r = row[0]
    if not r['editable']:
        raise ValueError('This is base game wording. It lives in a table the compiler cannot rewrite safely.')
    new = new.replace('\r', '')
    if not new.strip():
        raise ValueError('The text cannot be empty')
    conflicts = set_wording(r['module'], {r['pid']: {r['text']: new}})
    return {'saved': True, 'restored': new == r['text'], 'conflicts': conflicts}


def set_wording(module, changes):
    """changes: {phrase id: {original literal: new text}}; new == original restores it. One test build.

    Nothing is left changed if any wording cannot be found or the build fails.
    """
    before, plan, known = {}, {}, read_edits()
    for pid, wanted in changes.items():
        edits = dict(known.get((module, pid), {}))
        for old, new in wanted.items():
            if new == old:
                edits.pop(old, None)
            else:
                edits[old] = new
        path = edit_file(module, pid)
        before[path] = qkfix.read(path) if os.path.exists(path) else None
        if not edits:
            plan[path] = None
            continue
        phrase = query("SELECT text FROM phrase WHERE module=? AND id=? AND kind='phrase'", (module, pid))[0]['text']
        if os.path.exists(os.path.join(qkfix.FIXES, 'zz-step-%05d.e1plus' % pid)):
            raise ValueError('Step %d was changed in the editor; change its wording there.' % pid)
        for other in qkfix.fix_files():          # keep what another fix already does to this step
            if not os.path.basename(other).startswith('text-'):
                phrase = qkfix.extract_phrases(qkfix.read(other)).get(pid, phrase)
        literal = re.compile(r'"(?:[^"\\]|\\.)*"')
        for old, new in edits.items():
            hits = [m for m in literal.finditer(phrase) if unquote(m[0][1:-1]) == old]
            if not hits:
                raise ValueError('Could not find that wording in the script: %s' % old[:60])
            for m in reversed(hits):
                phrase = phrase[:m.start()] + quote(new) + phrase[m.end():]
        plan[path] = EDIT_MARK + json.dumps(sorted(edits.items()), ensure_ascii=False) + '\n' + phrase + '\n'

    def put(path, text):
        if text is not None:
            qkfix.save_fix(os.path.basename(path)[:-len('.e1plus')], text)
        elif os.path.exists(path):
            os.remove(path)
    try:
        for path, text in plan.items():
            put(path, text)
        if not qkfix.fix_files():
            return []
        result = qkfix.build_fixes(module)      # so the build output matches the fixes that are left
        if result['warnings']:
            raise ValueError('; '.join(result['warnings']))
    except Exception:
        for path, text in before.items():
            put(path, text)
        raise
    return [c for c in result['conflicts'] if c['target'] in {'phrase %d' % pid for pid in changes}]


def restore_wording(key):
    """Undo every wording change on one quest."""
    q, edits = page(key), read_edits()
    pids = {('HardLife', p) for p in q['pids']}
    changes = {}
    for (module, pid), wording in edits.items():
        if (module, pid) in pids:
            changes[pid] = {old: old for old in wording}
    if changes:
        set_wording('HardLife', changes)
    return {'restored': sum(len(v) for v in changes.values())}


def brief(key):
    """The plain-language summary written for a quest, if there is one."""
    path = os.path.join(HERE, 'briefs.json')
    if not os.path.exists(path):
        return None
    with open(path, encoding='utf-8') as fh:
        return json.load(fh).get(key)
