"""Write fixes/blasts-only-at-base.e1plus from your own game's scripts.

Player26Junction::LoadAndAttack (HardLife:2846) sets seven delayed TNT blasts. They fire even after you have left the
map, at places on whatever map you are on. The fix lets each one fire only while the attacked base is loaded.

    python tools/make_blast_fix.py [folder]
"""
import os, re, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import qkcore, qkfix     # noqa: E402

PID = 2846
BLAST = re.compile(r'(on_event\^\(-\d+, \(event_id\("\w+"\) \+ \d+\), )(MakeExplosion\("[^"]*", "[^"]*"\))(, 0\);)')


def write(folder=None):
    source = qkfix.Decompiler(qkcore.load_module('HardLife', 'en')).decompile()
    block = qkfix.extract_phrases(source)[PID]
    block, count = BLAST.subn(r'\1if (Object^[677:Base].Loaded == 1) { \2; }\3', block)
    if count != 7:
        raise SystemExit('Expected 7 delayed blasts in step %d, found %d: your game has a different version of '
                         'this script.' % (PID, count))
    folder = folder or qkfix.FIXES
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, 'blasts-only-at-base.e1plus')
    with open(path, 'wb') as fh:
        fh.write((block + '\n').encode('cp1251'))
    return path


if __name__ == '__main__':
    print(write(*sys.argv[1:2]))
