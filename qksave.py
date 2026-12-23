"""Read the quest journal out of a save game. Saves are only ever opened for reading.

The .azp directory cipher is reduced from sbobovyc/GameTools 762_HighCalibre/azp.py
(GPL v3, (C) 2017 Stanislav Bobovych).
"""
import glob, os, re, struct, zlib

import qkcore

STATES = {1: 'active', 2: 'done', 3: 'failed'}      # high word of a journal record type; low word 1 = a quest
_cache = {}


def saves():
    """Save files, newest first."""
    return sorted(glob.glob(os.path.join(qkcore.GAME, 'Saves', '*.azp')), key=os.path.getmtime, reverse=True)


def _decrypt(data, key):
    dx, ax = key & 0xFFFF, (key >> 16) & 0xFFFF
    out = bytearray(len(data))
    for i, b in enumerate(data):
        t = ax * dx
        ax, dx = t & 0xFFFF, (t >> 16) & 0xFFFF
        ax = (ax - 1) ^ dx
        low = ax & 0xFF
        ax = (ax & 0xFF00) | b
        dx = low ^ ax
        out[i] = dx & 0xFF
    return bytes(out), (ax << 16) | dx


def member(path, wanted):
    """Contents of one file inside an .azp."""
    with open(path, 'rb') as f:
        if f.read(3) != b'AZP':
            raise ValueError('%s is not a save file' % os.path.basename(path))
        f.seek(12)
        count, = struct.unpack('<I', f.read(4))
        key = 0xF69DA025

        def take(n):
            nonlocal key
            data, key = _decrypt(f.read(n), key)
            return data

        for _ in range(min(count, 100000)):
            name = take(struct.unpack('<I', take(4))[0]).decode('latin-1')
            off, packed, size = (struct.unpack('<I', take(4))[0] for _ in range(3))
            if name.replace('\\', '/').lower().endswith(wanted.lower()):
                f.seek(off)
                raw = f.read(packed)
                return raw if packed == size else zlib.decompress(raw)
    raise ValueError('%s has no %s' % (os.path.basename(path), wanted))


def journal(data):
    """[{title, state, entries: [{text, day, time}]}] for the quest records in MAIN.SAV."""
    start = data.find(b'START_JOURNAL_RECORDS')
    if start < 0:
        return []
    text = data[start:].decode('cp1251', errors='replace')
    heads = list(re.finditer(r'(\d{1,7}) ~([^~]{1,120})~(\d{1,4}) ~', text))
    out = []
    for i, h in enumerate(heads):
        kind = int(h.group(1))
        if kind & 0xFFFF != 1 or kind >> 16 not in STATES:
            continue
        body = text[h.end():heads[i + 1].start() if i + 1 < len(heads) else h.end() + 40000]
        entries = []
        for m in re.finditer(r'(.*?)~~Day (\d+), (\d\d:\d\d)~', body, re.S):
            entries.append({'text': m.group(1).strip(' ~\r\n'), 'day': int(m.group(2)), 'time': m.group(3)})
            if len(entries) >= int(h.group(3)):
                break
        out.append({'title': h.group(2).strip(), 'state': STATES[kind >> 16], 'entries': entries})
    return out


def read(name=None):
    """Journal of the newest save, or of the named one (a file name from saves())."""
    found = saves()
    if name:
        found = [p for p in found if os.path.basename(p) == name]
    if not found:
        return {'save': None, 'quests': []}
    path = found[0]
    stamp = (path, os.path.getmtime(path))
    if stamp not in _cache:
        _cache.clear()
        _cache[stamp] = journal(member(path, 'MAIN.SAV'))
    return {'save': os.path.basename(path), 'quests': _cache[stamp]}
