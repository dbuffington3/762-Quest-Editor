"""List timed quest actions that act on a named place or spawn something, with any map check around them.
python -I tests/timed_places.py"""
import os, re, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import qkfix, qkcore

PLACE = re.compile(r'MakeExplosion|GoToPlace|Spawn|AddGroup|AddSquad|Teleport|SetPlace|CreateNPC|AddNPC|PlaceAt', re.I)

for mod, _ in qkcore.MODULES:
    text = qkfix.Decompiler(qkfix.load_module(mod)).decompile()
    for pid, body in sorted(qkfix.extract_phrases(text).items()):
        hits = [l.strip() for l in body.split('\n') if 'on_event^' in l and PLACE.search(l)]
        if hits:
            name = re.search(r'phrase \d+ "([^"]*)"', body)
            print('%s:%d %s  (%d timed, %s)' % (mod, pid, name.group(1) if name else '', len(hits),
                  'checks the map' if 'Loaded' in body else 'no map check'))
            for h in hits[:2]:
                print('     ', h[:190])
