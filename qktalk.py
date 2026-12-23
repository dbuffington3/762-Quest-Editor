"""Conversations as they play: what the person says, your choices, and what each choice leads to.

A conversation starts from an opener that PrintRelatedUserChoices_<person> (or PrintCompletedUserChoices_ for
handing in) puts on the menu; RelatedConversationFor_ / ResolveQuestFor_ says which step each opener runs.
Steps are read as one stream of statements, so choices made in a sub-step are answered where the script
answers them. Also works out what it takes to be offered a quest.

Node kinds in a tree (a list): say, choice{options[{text,cond,then,end}]}, do, if{cond,then,other}, loop, stop.
"""
import re

import qkflow

STRING = r'"(?:[^"\\]|\\.)*"'
# Named checks whose meaning is in their own code, described once.
CHECKS = {'IsPlayerSniper': 'your selected merc is holding a sniper rifle or scoped weapon, with marksmanship '
                            'and camouflage both above 70'}
LIMIT = 700         # statements expanded for one person, a guard against hubs that call each other


# ---------------------------------------------------------------- parsing
def _scan(s, i, opening, closing):
    """Index just past the bracket matching s[i]."""
    depth, n = 0, len(s)
    while i < n:
        c = s[i]
        if c == '"':
            i = re.compile(STRING).match(s, i).end()
            continue
        depth += c == opening
        depth -= c == closing
        i += 1
        if not depth:
            break
    return i


def parse(s):
    """Decompiled statements -> [(kind, head, body, other)]."""
    out, i, n = [], 0, len(s)
    while i < n:
        if s[i] in ' \t\r\n;':
            i += 1
            continue
        word = re.compile(r'(if|switch|when|answer|for|while)\b\s*\^?\s*\(').match(s, i)
        if word:
            kind = word[1]
            end = _scan(s, word.end() - 1, '(', ')')
            head = s[word.end():end - 1]
            j = end
            while j < n and s[j] != '{':
                j += 1
            k = _scan(s, j, '{', '}')
            body, other = parse(s[j + 1:k - 1]), []
            i = k
            m = re.compile(r'\s*else\s*').match(s, i)
            if kind == 'if' and m:
                i = m.end()
                if s.startswith('{', i):
                    k = _scan(s, i, '{', '}')
                    other, i = parse(s[i + 1:k - 1]), k
            out.append((kind, head, body, other))
            continue
        j, depth = i, 0
        while j < n:
            c = s[j]
            if c == '"':
                j = re.compile(STRING).match(s, j).end()
                continue
            depth += c in '([{'
            depth -= c in ')]}'
            if c == ';' and depth <= 0:
                break
            j += 1
        out.append(('line', s[i:j].strip(), [], []))
        i = j + 1
    return out


def body_of(phrase):
    text = phrase['text']
    i = text.find('{')
    if i < 0:
        return []
    inner = text[i + 1:text.rfind('}')]
    inner = re.sub(r'\n\s*internal \{.*?\n\s*\}', '', inner, flags=re.S)
    return parse(inner)


def split_top(s, sep):
    depth, last, parts, i = 0, 0, [], 0
    while i < len(s):
        c = s[i]
        if c == '"':
            i = re.compile(STRING).match(s, i).end()
            continue
        depth += c in '(['
        depth -= c in ')]'
        if not depth and c == sep:
            parts.append(s[last:i])
            last = i + 1
        i += 1
    parts.append(s[last:])
    return [p.strip() for p in parts]


def literal(expr):
    """The raw text when the expression is one plain string (so it can be edited), else None."""
    e = expr.strip()
    m = re.fullmatch(r'@str\(\d+, (%s)\)' % STRING, e) or re.fullmatch('(%s)' % STRING, e)
    return re.sub(r'\\(.)', lambda x: {'n': '\n', 't': '\t'}.get(x[1], x[1]), m[1][1:-1]) if m else None


class Speech:
    """Turns script expressions and conditions into words for one quest."""

    def __init__(self, code, names, attrs, effect):
        self.code, self.names, self.attrs, self.effect = code, names, attrs, effect

    def text(self, expr):
        e = expr.strip()
        raw = literal(e)
        if raw is not None:
            return raw
        if e.startswith('(') and _scan(e, 0, '(', ')') == len(e):
            return self.text(e[1:-1])
        parts = split_top(e, '+')
        if len(parts) > 1:
            return ''.join(self.text(p) for p in parts)
        m = re.match(r'Object\[601\]\.SEX\((.*)\)$', e, re.S)
        if m:
            return self.text(split_top(m[1], ',')[0])
        if e.startswith('call Phrase[18]('):      # the game words the time left here
            return 'a set time'
        m = re.match(r'call Phrase\[10\]\((.*)\)$', e)
        if m:
            return '/'.join(re.findall(r'= (\d+)', m[1]))
        m = re.match(r'Object\^?\[\d+:(\w+)\]\.(\w+)$', e)
        if m and (m[1], m[2]) in self.attrs:
            return self.attrs[(m[1], m[2])]
        return e if e.isdigit() else '…'

    def number(self, expr):
        t = self.text(expr)
        return '{:,}'.format(int(t)) if t.isdigit() else None

    def condition(self, cond):
        """A requirement in words, or None for bookkeeping."""
        neg, c = qkflow.condition(cond)
        m = re.match(r'ObjectRef\[0\]\.State (?:== (-\d+)|in \[([^\]]+)\])$', c)
        if m:
            words = {'-11110': 'not yet taken', '-11109': 'in progress', '-11108': 'goal achieved',
                     '-11107': 'gone wrong', '-11106': 'completed', '-11105': 'failed'}
            states = [words.get(x.strip(), x) for x in (m[1] or m[2]).split(',')]
            return 'the quest is %s%s' % ('not ' if neg else '', ' or '.join(states))
        m = re.match(r'Object\[601\]\.GetMoney\(\) (<|>|>=) (.+)$', c)
        if m and self.number(m[2]):
            enough = (m[1] != '<') != neg
            return 'you carry %s %s eldo' % ('at least' if enough else 'less than', self.number(m[2]))
        m = re.match(r'Object\[601\]\.MyTeam\.size\(\) < (\d+)$', c)
        if m:
            return ('you have at least %s squad member' if neg else 'you have fewer than %s squad members') % m[1]
        m = re.match(r'Object\[601\]\.HasWeaponInHands\(\) == 1$', c)
        if m:
            return 'you are %sholding a weapon' % ('not ' if neg else '')
        m = re.match(r'[\w\^\[\]:]+\.(\w+)\(\)(?: == ([01]))?$', c)
        if m and m[1] in CHECKS:
            return ('it is NOT true that ' if neg != (m[2] == '0') else '') + CHECKS[m[1]]
        m = re.match(r'(%s) has (\w+)$' % qkflow.REF, c)
        if m and re.search(r'D\d+_|_[BN]\d|^Asked|Asked$', m[2]):
            return None                 # "already asked this" bookkeeping
        if m:
            return '%s%s: %s' % ('not yet, ' if neg else '', self.names.of(m[1], self.code), spaced(m[2]))
        said = qkflow.say_condition(cond, self.code, self.names)
        if said:
            return said
        m = re.match(r'(%s)\.(\w+) (==|<|>|>=|<=) (-?\d+)$' % qkflow.REF, c)
        if m:
            return '%s%s: %s %s %s' % ('not ' if neg else '', self.names.of(m[1], self.code), spaced(m[2]),
                                       'is' if m[3] == '==' else m[3], m[4])
        return None

    def conditions(self, conds):
        out = []
        for cond in conds:
            if cond.strip().startswith(('!', 'not ')) and len(qkflow.split_and(cond.strip().lstrip('!').replace('not ', '', 1))) > 1:
                continue                # "not (A and B)" says nothing clear about either
            for part in qkflow.split_and(cond):
                w = self.condition(part)
                if w and w not in out:
                    out.append(w)
        return out

    def action(self, line):
        m = re.match(r'Object\[601\]\.DecMoney\((.+)\)$', line)
        if m:
            return 'You pay %s' % (self.number(m[1]) or 'money')
        if re.search(r'\.TakeQuest\(', line) and not line.startswith('on_event'):
            m = re.match(r'(%s)\.TakeQuest' % qkflow.REF, line)
            return 'The quest "%s" starts' % self.names.of(m[1], self.code) if m else None
        if line.startswith('on_event'):
            return None
        return self.effect(line, self.names, self.code)


def spaced(code):
    return re.sub(r'(?<=[a-z])(?=[A-Z0-9])', ' ', code).replace('_', ' ')


# ---------------------------------------------------------------- playing a conversation through
class Player:
    def __init__(self, speech, by_id, lines):
        self.speech, self.by_id, self.lines, self.budget, self.used = speech, by_id, lines, LIMIT, set()

    def stream(self, stmts, phrase, stack):
        """Statements with sub-steps spliced in, each tagged with the phrase it came from."""
        out = []
        for st in stmts:
            kind, head = st[0], st[1]
            m = kind == 'line' and re.match(r'call Phrase(\^?)\[(-?\d+)[^\]]*\]\(\)$', head)
            if not m:
                out.append((st, phrase, stack))
                continue
            refs = list(qkflow.sub_calls({'module': phrase['module'], 'text': head}))
            if not refs:
                continue
            sub = self.by_id.get(refs[0])
            if not sub:
                continue
            if refs[0] in stack or self.budget <= 0:
                out.append((('loop', '', [], []), phrase, stack))
                continue
            self.used.add(refs[0])
            out += self.stream(body_of(sub), sub, stack + (refs[0],))
        return out

    def only_answers(self, stmts):
        return bool(stmts) and all(s[0] == 'answer' or (s[0] == 'if' and self.only_answers(s[2])
                                   and (not s[3] or self.only_answers(s[3]))) for s in stmts)

    def answers(self, stmts, phrase, stack, conds):
        for kind, head, body, other in stmts:
            if kind == 'answer':
                expr, code = split_top(head, ',')[:2]
                yield expr, code, conds, body, phrase, stack
            else:
                yield from self.answers(body, phrase, stack, conds + [head])
                if other:
                    yield from self.answers(other, phrase, stack, conds + ['!(%s)' % head])

    def run(self, items):
        """items: output of stream(). Returns (tree, ended)."""
        tree, pending, i = [], [], 0
        while i < len(items):
            (kind, head, body, other), phrase, stack = items[i]
            i += 1
            self.budget -= 1
            if kind == 'loop':
                tree.append({'t': 'loop'})
                return tree, True
            if kind == 'answer':
                pending += self.answers([(kind, head, body, other)], phrase, stack, [])
                continue
            if kind == 'if' and self.only_answers(body) and (not other or self.only_answers(other)):
                pending += self.answers([(kind, head, body, other)], phrase, stack, [])
                continue
            tests = kind in ('switch', 'if') and 'wait_choice' in head
            waits = kind == 'line' and re.match(r'(wait_choice|ask_choice)\b', head)
            if pending and (tests or waits):
                if tests:
                    i -= 1
                branches = []
                while i < len(items) and items[i][0][0] in ('switch', 'if') and 'wait_choice' in items[i][0][1]:
                    branches.append(items[i])
                    i += 1
                options, open_end, led = [], False, False
                for expr, code, conds, inline, where, path in pending:
                    then = self.stream(inline, where, path)
                    for (bk, bhead, bbody, bother), bphrase, bstack in branches:
                        picked = pick(bk, bhead, bbody, bother, code.strip())
                        then += self.stream(picked, bphrase, bstack)
                    sub, ended = self.run(then) if then and self.budget > 0 else ([], False)
                    led = led or bool(sub)
                    open_end = open_end or not ended
                    options.append(self.option(expr, conds, where, sub, ended))
                pending = []
                tree.append({'t': 'choice', 'options': options})
                if branches and not open_end:
                    return tree, True
                continue
            if pending:              # choices left on screen when something else runs
                tree.append({'t': 'choice', 'options': [self.option(e, c, w, [], False) for e, _, c, _, w, _ in pending]})
                pending = []
            if kind == 'line':
                if head.startswith('stop_chat'):
                    tree.append({'t': 'stop'})
                    return tree, True
                m = re.match(r'(say|[\w\^\[\]:]+\.Say)\((.*)\)$', head, re.S)
                if m:
                    expr = split_top(m[2], ',')[0]
                    tree.append(self.line('say', expr, phrase))
                    continue
                act = self.speech.action(head)
                if act:
                    tree.append({'t': 'do', 'text': act})
            elif kind == 'if':
                if head.strip() in ('false', '0'):
                    continue
                if 'wait_choice' in head:
                    continue
                yes, yes_end = self.run(self.stream(body, phrase, stack))
                no, no_end = self.run(self.stream(other, phrase, stack))
                words = self.speech.conditions([head])
                if yes or no:
                    tree.append({'t': 'if', 'cond': words, 'then': yes, 'other': no})
                if other and yes_end and no_end:
                    return tree, True
            elif kind == 'switch':
                for when in body:
                    sub, _ = self.run(self.stream(when[2], phrase, stack))
                    if sub:
                        tree.append({'t': 'if', 'cond': ['depending on how things stand'], 'then': sub, 'other': []})
        if pending:
            tree.append({'t': 'choice', 'options': [self.option(e, c, w, [], False) for e, _, c, _, w, _ in pending]})
        return tree, False

    def line(self, kind, expr, phrase):
        raw = literal(expr)
        if raw is not None:
            self.lines.add((phrase['module'], phrase['id'], raw))
        return {'t': kind, 'text': self.speech.text(expr).replace('^', '\n'), 'raw': raw,
                'module': phrase['module'], 'pid': phrase['id']}

    def option(self, expr, conds, phrase, then, ended):
        node = self.line('option', expr, phrase)
        while then and then[-1]['t'] == 'stop':
            then = then[:-1]
        node.update(cond=self.speech.conditions(conds), then=then, end=ended and not then)
        return node


def pick(kind, head, body, other, code):
    """The statements a switch/if on wait_choice runs for the chosen answer code."""
    try:
        code = int(code)
    except ValueError:
        return []
    if kind == 'switch':
        for _, label, stmts, _ in body:
            m = re.match(r'\s*(-?\d+)\.\.(-?\d+)\s*$', label)
            if m and int(m[1]) <= code <= int(m[2]):
                return stmts
            if str(code) in [x.strip() for x in label.split(',')]:
                return stmts
        return []
    _, bare = qkflow.condition(head)
    neg = qkflow.condition(head)[0]
    wanted = [int(x) for x in re.findall(r'wait_choice == (-?\d+)', bare)]
    if not wanted:
        return []
    return body if (code in wanted) != neg else other


# ---------------------------------------------------------------- a person's conversation
def openers(printer):
    """[(expression, k, conditions)] for the answers a Print...UserChoices step offers; k picks the step."""
    out = []

    def walk(stmts, conds):
        for kind, head, body, other in stmts:
            if kind == 'answer':
                expr, code = split_top(head, ',')[:2]
                m = re.search(r'\+ (\d+)\)?$', code)
                out.append((expr, int(m[1]) if m else None, conds))
            elif kind == 'if':
                walk(body, conds + [head])
                walk(other, conds + ['!(%s)' % head])
            elif kind == 'switch':
                for when in body:
                    walk(when[2], conds + ['%s == %s' % (head, when[1].strip())])
    walk(body_of(printer), [])
    return out


def conversation(person, methods, speech, by_id, lines):
    """[{opener..., hand_in, then}] for one person on one quest."""
    player, out = Player(speech, by_id, lines), []
    for hand_in, printer_name, runner_name in ((False, 'PrintRelatedUserChoices_', 'RelatedConversationFor_'),
                                               (True, 'PrintCompletedUserChoices_', 'ResolveQuestFor_')):
        printer, runner = methods.get(printer_name + person), methods.get(runner_name + person)
        if not printer:
            continue
        cases = {}
        for kind, head, body, other in (body_of(runner) if runner else []):
            if kind == 'switch':
                for when in body:
                    for label in when[1].split(','):
                        cases[label.strip()] = when[2]
        for expr, k, conds in openers(printer):
            player.budget = LIMIT
            sub, _ = player.run(player.stream(cases.get(str(k), []), runner, ((runner['module'], runner['id']),))) if runner else ([], False)
            node = player.option(expr, conds, printer, sub, False)
            node['hand_in'] = hand_in
            node['offer'] = any(re.search(r'ObjectRef\[0\]\.State == -11110', c) and not c.startswith('!') for c in conds) \
                or (not hand_in and find(sub, is_start) is not None)
            stated = node['cond']
            node['stage'] = ('Handing it in' if hand_in else 'Getting the job' if node['offer'] else
                             'While on the job' if 'the quest is in progress' in stated else
                             'Before you have the job' if 'the quest is not in progress' in stated else '')
            node['cond'] = [w for w in stated if not w.startswith('the quest is')]
            node['raw_conds'] = conds
            out.append(node)
    return out


def is_start(node):
    return node['t'] == 'do' and node['text'].startswith('The quest "') and node['text'].endswith('" starts')


def find(tree, wanted, conds=()):
    """The choice conditions on the way to the first node that matches, or None."""
    for n in tree:
        if wanted(n):
            return list(conds)
        if n['t'] == 'choice':
            for o in n['options']:
                got = find(o['then'], wanted, list(conds) + o['cond'])
                if got is not None:
                    return got
            going = [o for o in n['options'] if not o['end']]     # what follows needs one of these
            if going and not any(o['then'] for o in going):
                conds = list(conds) + [w for w in going[0]['cond'] if all(w in o['cond'] for o in going)]
        elif n['t'] == 'if':
            got = find(n['then'], wanted, list(conds) + n['cond'])
            if got is None:
                got = find(n['other'], wanted, conds)
            if got is not None:
                return got
    return None


# ---------------------------------------------------------------- being offered the quest
def offer(person, code, methods, talk, prerequisites, speech, title_of):
    """What it takes for this person to offer the quest and for you to accept it."""
    need, to_accept, otherwise = [], [], ''
    for before in prerequisites:
        need.append('you have finished "%s" (completed or failed, either counts)' % title_of(before))
    related = methods.get('RelatedTo_' + person)
    if related:
        for part in qkflow.split_and(qkflow.first_if(related['text'])):
            if 'ObjectRef[0].State' not in part:
                w = speech.condition(part)
                if w:
                    need.append(w)
    printer = methods.get('PrintRelatedUserChoices_' + person)
    if printer:        # a check the script makes before showing anything: failing it loses the quest
        m = re.search(r'ObjectRef\[0\]\.State == -11110\) && \((Object\^?\[\d+:\w+\])\.Live == 0\)', printer['text'])
        if m:
            need.append('%s is alive (if not, the quest is lost)' % speech.names.of(m[1], code))
    offers = [o for o in talk if o['offer'] and not o['hand_in']]
    paths = [(o, find([{'t': 'choice', 'options': [o]}], is_start)) for o in offers]
    taking = [(o, p) for o, p in paths if p is not None]
    mains = [o for o, _ in taking] or offers
    main = mains[0] if mains else None
    if main:       # only what every way of asking needs: other differences just change the wording
        for w in main['cond']:
            if all(w in o['cond'] for o in mains) and w not in need and not w.endswith(' is alive'):
                need.append(w)
        for o in talk:          # what you are told when you do not qualify
            if not o['hand_in'] and any(w.startswith('it is NOT true that') for w in o['cond']):
                otherwise = next((n['text'] for n in o['then'] if n['t'] == 'say'), '')
        if taking:
            to_accept = [w for w in taking[0][1] if w not in main['cond'] and w not in need
                         and w != 'depending on how things stand' and all(w in p for _, p in taking)]
    need = list(dict.fromkeys(need))
    return {'need': need, 'accept': to_accept, 'otherwise': otherwise, 'ask': main['text'] if main else ''}
