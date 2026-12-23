"""Who to talk to on a quest, and in what order.

Read from the scripts: a conversation is offered when RelatedTo_<person> says so; talking records facts on an
object (add_attr) that other people's conversations ask about; TakeQuest starts the quest and CompletedFor_
marks who takes it back. A fact required by one person and recorded by another puts them in order.
"""
import re

PERSON = re.compile(r'(RelatedTo|PrintRelatedUserChoices|RelatedConversationFor|CompletedFor|'
                    r'PrintCompletedUserChoices|ResolveQuestFor)_(\w+)')
REF = r'(?:Object\^?\[\d+(?::\w+)?\]|ObjectRef\[0\])'
CALL = re.compile(r'call Phrase(\^?)\[(-?\d+)')
UTILITY = {5, 8, 10, 13}        # base game helpers: journal, news, reward size, start combat


def sub_calls(phrase):
    """(module, id) of the steps a phrase goes on to: '^' is a Hard Life phrase, none is a base game one."""
    for caret, pid in CALL.findall(phrase['text']):
        if caret and phrase['module'] == 'HardLife':
            yield 'HardLife', abs(int(pid))
        elif not caret and phrase['module'] != 'HardLife' and abs(int(pid)) not in UTILITY:
            yield phrase['module'], abs(int(pid))


def walk(start, by_id, code):
    seen, queue = {}, list(start)
    while queue:
        p = queue.pop(0)
        key = (p['module'], p['id'])
        if key in seen:
            continue
        seen[key] = p
        for sub in sub_calls(p):
            q = by_id.get(sub)
            if q and (not q['object'] or q['object'] == code):
                queue.append(q)
    return list(seen.values())


def split_and(cond):
    """Top level '&&' parts of a condition, outer brackets removed."""
    def strip(s):
        s = s.strip()
        while s.startswith('(') and s.endswith(')'):
            depth = 0
            for i, c in enumerate(s):
                depth += c == '('
                depth -= c == ')'
                if depth == 0 and i < len(s) - 1:
                    return s
            s = s[1:-1].strip()
        return s
    s = strip(cond)
    depth, last, parts = 0, 0, []
    for i, c in enumerate(s):
        depth += c in '(['
        depth -= c in ')]'
        if depth == 0 and s.startswith('&&', i):
            parts.append(s[last:i])
            last = i + 2
    if not parts:
        return [s]
    parts.append(s[last:])
    return [q for p in parts for q in split_and(p)]


def condition(text):
    """(negated, bare condition)."""
    s, neg = split_and(text), False
    s = s[0] if len(s) == 1 else text
    while True:
        m = re.match(r'(?:!|not )\s*(\(.*\))$', s)
        if not m:
            return neg, s
        neg, s = not neg, split_and(m[1])[0]


def first_if(text):
    """The condition of the first 'if' in a phrase."""
    i = text.find('if (')
    if i < 0:
        return ''
    depth = 0
    for j in range(i + 3, len(text)):
        depth += text[j] == '('
        depth -= text[j] == ')'
        if depth == 0:
            return text[i + 3:j + 1]
    return ''


def fact_of(cond, code, names):
    """('Object', 'Attr') when the condition is 'object has attr'."""
    m = re.match(r'\(?(%s) has (\w+)\)?$' % REF, cond)
    return (names.of(m[1], code), m[2]) if m else None


def say_condition(text, code, names):
    """A requirement in words, or None when it is bookkeeping we cannot phrase."""
    neg, c = condition(text)
    m = re.match(r'Object(?:\^)?\[601\]\.HasInTeam\((%s)\) == ([01])\)?$' % REF, c)
    if m:
        return '%s is %swith you' % (names.of(m[1], code), 'not ' if (m[2] == '0') != neg else '')
    m = re.match(r'(%s)\.Live == ([01])$' % REF, c)
    if m:
        return '%s is %s' % (names.of(m[1], code), 'alive' if (m[2] == '1') != neg else 'dead')
    m = re.match(r'(%s)\.MySector == (%s)$' % (REF, REF), c)
    if m:
        return '%s is %sat %s' % (names.of(m[1], code), 'not ' if neg else '', names.of(m[2], code))
    m = re.match(r'Object\[([56]):\w+\]\.CompletedQuests < (\d+)$', c)
    if m and neg:
        return 'you have completed at least %s quests for the %s' % (m[2], 'government' if m[1] == '5' else 'rebels')
    m = re.match(r'(Object\^?\[\d+:\w+\])\.State == (-1111?\d|-1110\d)$', c)
    if m:
        verb = {'-11106': 'completed', '-11110': 'not taken', '-11109': 'taken', '-11105': 'failed'}.get(m[2])
        name = names.of(m[1], code)
        return verb and 'you have %s%s "%s"' % ('not ' if neg and m[2] != '-11110' else '', verb, name)
    m = re.match(r'(%s)\.Master == (%s)$' % (REF, REF), c)
    if m:
        return 'you %s the quest from %s' % ('did not take' if neg else 'took', names.of(m[2], code))
    return None


def people_of(methods, by_id, code, names, effect):
    """One record per person: what they need, what they record and what talking to them does."""
    roles = {}
    for method, p in methods.items():
        m = PERSON.match(method)
        if m:
            roles.setdefault(m[2], {})[m[1]] = p
    out = []
    for person, r in roles.items():
        offered, ending = r.get('RelatedTo'), r.get('CompletedFor')
        if not (offered or ending):
            continue
        talk = walk([r[k] for k in ('PrintRelatedUserChoices', 'RelatedConversationFor') if k in r], by_id, code)
        back = walk([r[k] for k in ('PrintCompletedUserChoices', 'ResolveQuestFor') if k in r], by_id, code)
        rec = {'who': names.of_code(person), 'sets': set(), 'needs': set(), 'some': set(), 'when': [],
               'states': set(), 'starts': False, 'ends': bool(ending), 'talk': bool(offered), 'does': []}

        def require(cond, into):
            neg, bare = condition(cond)
            fact = fact_of(bare, code, names)
            if fact:
                if not neg:
                    into.add(fact)
                return
            m = re.match(r'ObjectRef\[0\]\.State (?:== (-\d+)|in \[([^\]]+)\])$', bare)
            if m and not neg:
                rec['states'].update(s.strip() for s in (m[1] or m[2]).split(','))
                return
            words = say_condition(cond, code, names)
            if words and words not in rec['when']:
                rec['when'].append(words)

        if offered:
            for part in split_and(first_if(offered['text'])):
                require(part, rec['needs'])
        printer = r.get('PrintRelatedUserChoices')
        if printer:        # facts that only some of the choices wait for
            for found in re.findall(r'if \((.*)\) \{', printer['text']):
                for part in split_and(found):
                    neg, bare = condition(part)
                    fact = fact_of(bare, code, names)
                    if fact and not neg:
                        rec['some'].add(fact)
        for p, handing_in in [(p, False) for p in talk] + [(p, True) for p in back]:
            for obj, attr in re.findall(r'(%s)\.add_attr\(\d, "(\w+)"' % REF, p['text']):
                rec['sets'].add((names.of(obj, code), attr))
            if re.search(r'(?:ObjectRef\[0\]|Object\^?\[\d+:%s\])\.TakeQuest\(' % code, p['text']):
                rec['starts'] = True
            for line in p['text'].split('\n'):
                m = re.match(r'\s*(%s)\.SetSector\((Object\^?\[[1-9]\d*(?::\w+)?\])' % REF, line)
                e = '%s turns up at %s' % (names.of(m[1], code), names.of(m[2], code)) if m else effect(line, names, code)
                if e and e not in rec['does'] and not (handing_in and offered):
                    rec['does'].append(e)
        rec['offered'], rec['hand_in'] = bool(talk) or bool(offered), bool(back) or bool(ending)
        out.append(rec)
    return out


def order(people):
    """Steps in playing order: [{'label','who','when','does'}]."""
    setters = {}
    for p in people:
        for fact in p['sets']:
            setters.setdefault(fact, []).append(p['who'])

    def before(p, facts):
        return {w for f in facts for w in setters.get(f, []) if w != p['who']}

    starters = [p for p in people if p['starts']]
    middle = [p for p in people if not p['starts'] and p['talk']]
    enders = [p for p in people if p['ends']]
    deps = {p['who']: before(p, p['needs'] | p['some']) & {m['who'] for m in middle} for p in middle}
    level, todo = {}, list(deps)
    while todo:
        ready = [w for w in todo if deps[w] <= set(level)] or todo[:1]      # a loop: take one and go on
        for w in ready:
            level[w] = 1 + max((level.get(d, 0) for d in deps[w]), default=0)
        todo = [w for w in todo if w not in level]
    wanted = {d for ds in deps.values() for d in ds}
    chain = [p for p in middle if deps[p['who']] or p['who'] in wanted]
    free = [p for p in middle if p not in chain]

    title_noise = re.compile(r'(is completed|is failed|goes wrong|the story moves on)$')

    def leads_to(p):
        return [d for d in p['does'] if not title_noise.search(d)][:8]

    def card(label, p, after_hard, after_some, extra=()):
        when = []
        if after_hard:
            when.append('Only after you have talked to %s' % ' and '.join(sorted(after_hard)))
        if after_some - after_hard:
            when.append('Some of what you can say appears only after talking to %s' % ' and '.join(sorted(after_some - after_hard)))
        unknown = [f for f in p['needs'] if f not in setters]
        when += ['Needs: %s %s' % (o, a) for o, a in sorted(unknown)]
        when += ['Needs: ' + w for w in p['when']] + list(extra)
        if not when and label != 'Start':
            when = ['No condition: open while the quest is in progress']
        return {'label': label, 'who': p['who'], 'when': when, 'does': leads_to(p), 'sets': p['sets']}

    cards = [card('Start', p, set(), set()) for p in starters]
    steps = sorted({level[p['who']] for p in chain})
    for n, lv in enumerate(steps, 1):
        same = [p for p in chain if level[p['who']] == lv]
        for p in same:
            label = 'Step %d' % n + (' (either order)' if len(same) > 1 else '')
            cards.append(card(label, p, before(p, p['needs']), before(p, p['some'])))
    for p in free:
        extra = []
        if p['states'] == {'-11108'}:
            extra.append('Once the goal is achieved')
        cards.append(card('Any time' if not extra else 'Later', p, before(p, p['needs']), before(p, p['some']), extra))
    cards += [{'label': 'Hand in', 'who': p['who'], 'when': ['Once the goal is achieved (or has gone wrong)'],
               'does': [] if p['starts'] or p['talk'] else leads_to(p), 'sets': set()} for p in enders]
    return cards


def warnings(methods, code, names):
    """Deaths that fail the quest, from the events set when it is taken."""
    take = methods.get('TakeQuest')
    if not take:
        return []
    out, only = [], []          # only = (indent, note) of the 'who gave it' blocks we are inside
    for line in take['text'].split('\n'):
        indent = len(line) - len(line.lstrip())
        only = [o for o in only if o[0] < indent]
        block = re.match(r'\s*if \(!\(\(ObjectRef\[0\]\.Master == (%s)\)\)\) \{' % REF, line)
        if block:
            only.append((indent, 'if you did not take it from %s' % names.of(block[1], code)))
            continue
        if 'GoalFailed' not in line and 'FailQuest' not in line:
            continue
        if '"Killed finally " + ObjectRef[0].Master.ININame' in line:
            out.append(('the person who gave you the quest', None, ''))
            continue
        died = re.search(r'"Killed finally " \+ (%s)\.ININame' % REF, line)
        if died:
            unless = re.search(r'!\(\((%s) has (\w+)\)\)' % REF, line)
            out.append((names.of(died[1], code), unless and (names.of(unless[1], code), unless[2]),
                        only[-1][1] if only else ''))
    return out
