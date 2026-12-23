"""Does a save carry quest script text?  python -I tests/save_probe.py <extracted QUESTS.E1P>"""
import sys, os, collections
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import qkfix

def walk(n):
    st = [n]
    while st:
        x = st.pop()
        if x is None: continue
        yield x
        st += list(x.children)

def strings(n):
    for x in walk(n):
        for v in vars(x).values():
            if isinstance(v, (str, bytes)) and len(v) >= 14:
                yield v.encode('cp1251', 'replace') if isinstance(v, str) else v.rstrip(b'\0')

q = open(sys.argv[1], 'rb').read()
m = qkfix.load_module('HardLife', 'en')
timed, every = set(), set()
for t in m.top_nodes:
    every.update(strings(t))
    for x in walk(t):
        if x.op == 0x48: timed.update(strings(x))
for label, s in (('text used by timed events', timed), ('text used only elsewhere', every - timed)):
    hit = [v for v in s if v in q]
    print('%-28s %6d distinct, in save: %d' % (label, len(s), len(hit)), hit[:4])
