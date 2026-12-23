"""Who the script's character codes really are: in-game name, role and where they are.

A character's object does RegisterMe("X.ini"); ActorsIni/X.ini holds Name and Default_Hint_Name (the role shown
in game). The initial script places them with SetSector, and later steps may move them.
"""
import re

import qkcore

REF = r'Object\^?\[\d+(?::\w+)?\]'


def actor_files(lang='en'):
    """{file name: (name, role)} from the data the game would load."""
    out = {}
    for layer in qkcore.data_layers(lang):
        for path, read in qkcore.iter_layer(layer):
            low = path.lower()
            if low.startswith('actorsini/') and low.endswith('.ini'):
                text = read().decode('cp1251', 'replace')

                def value(key):
                    m = re.search(r'^%s[ \t]+"([^"\r\n]*)"' % key, text, re.M)
                    return m[1].strip() if m else ''
                out[low.split('/')[-1]] = (value('Name'), value('Default_Hint_Name'))
    return out


def place_names(phrases, lang='en'):
    """{sector code: the name the game shows}, e.g. FuerteHos -> Fuerte-Calderon."""
    files = {}
    for layer in qkcore.data_layers(lang):
        for path, read in qkcore.iter_layer(layer):
            low = path.lower()
            if low.startswith('worldini/sectors/') and low.endswith('.ini'):
                m = re.search(r'^Name[ \t]+"([^"\r\n]+)"', read().decode('cp1251', 'replace'), re.M)
                if m:
                    files[low.split('/')[-1]] = m[1].strip()
    out = {}
    for p in phrases:
        for code, ini in re.findall(r'\[\d+:(\w+)\]\.RegisterMe\("([^"]+\.ini)"\)', p['text'], re.I):
            if ini.lower() in files:
                out[code] = files[ini.lower()]
    return out


def people(phrases, names, words):
    """{script words: (name, role, place)}. phrases must list base game before Hard Life."""
    files, registered, start, moved = actor_files(), {}, {}, {}
    for p in phrases:
        for code, ini in re.findall(r'\[\d+:(\w+)\]\.RegisterMe\("([^"]+\.ini)"\)', p['text'], re.I):
            registered[code] = ini.lower()
        for code, sector in re.findall(r':(\w+)\]\.SetSector\((%s), "' % REF, p['text']):
            where = None if re.match(r'Object\^?\[0[\]:]', sector) else names.of(sector, '')
            if p['kind'] == 'initial':
                start[code] = where
            elif where:
                moved.setdefault(code, []).append(where)
    out = {}
    for code, ini in registered.items():
        name, role = files.get(ini, ('', ''))
        if not name:
            continue
        label = words(code)
        if not role and label != name:
            role = label
        later = [w for w in dict.fromkeys(moved.get(code, [])) if w != start.get(code)][:3]
        if start.get(code):
            place = 'at %s' % start[code] + (', later may move to %s' % ' or '.join(later) if later else '')
        elif later:
            place = 'not on the map at first, appears at %s' % ' or '.join(later)
        else:
            place = 'location set by the story'
        out[label] = (name, role, place)
    return out


class Renamer:
    """Swaps script words for real names, in single values and inside sentences."""

    def __init__(self, table):
        self.table = table
        keys = sorted((k for k in table if k != table[k][0]), key=len, reverse=True)
        self.pattern = re.compile(r'(?<![\w])(%s)(?![\w])' % '|'.join(map(re.escape, keys))) if keys else None

    def name(self, label):
        return self.table[label][0] if label in self.table else label

    def sentence(self, text):
        return self.pattern.sub(lambda m: self.table[m[1]][0], text) if self.pattern else text
