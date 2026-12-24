"""qkcore - load the game's compiled quest modules and index them into SQLite.

Binary parsing and expression printing come from Petra's E1PQuestTool (src/tools), which is
imported from its own folder and not copied here.
"""
import io, json, os, re, shutil, sqlite3, sys, zipfile

sys.dont_write_bytecode = True
import qkconfig                                 # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = qkconfig.get('tool')
GAME = qkconfig.get('game')
if not qkconfig.tool_root(TOOL):
    raise qkconfig.NotSetUp("Petra's quest decompiler was not found%s. Run:  python qk.py setup"
                            % (' at ' + TOOL if TOOL else ''))
WORK = os.path.join(HERE, 'work')
SRC = os.path.join(WORK, 'source')
DB = os.path.join(WORK, 'quests.db')

sys.path.insert(0, os.path.join(TOOL, 'src', 'tools'))
from e1p_format import E1PModule            # noqa: E402
from e1p_decompiler import Decompiler       # noqa: E402

# module name -> path (no extension) below a Data folder. Load order matters: base first.
MODULES = [('e6q', 'Quests/E1P/e6q'), ('patch_1_01', 'Quests/E1P/patch_1_01'), ('HardLife', 'HARDLIFE/Quests/HardLife')]
EXTS = ('.gen', '.pht', '.cht', '.rht', '.rep', '.txt', '.modinfo')


def data_layers(lang='en'):
    """Data sources in the order the later one wins: base zip, language zip, loose Data files, then mods."""
    layers = [os.path.join(GAME, 'Data', 'HardLife.zip')]
    if lang == 'en':
        layers.append(os.path.join(GAME, 'Data', 'HardLife_En.zip'))
    layers.append(os.path.join(GAME, 'Data'))
    mods = os.path.join(GAME, 'Mods')
    if os.path.isdir(mods):
        layers += [os.path.join(mods, m, 'Data') for m in sorted(os.listdir(mods))
                   if os.path.isdir(os.path.join(mods, m, 'Data'))]
    return [p for p in layers if os.path.exists(p)]


def iter_layer(path):
    """Yield (relative/posix/path, reader) for a zip or a folder."""
    if path.lower().endswith('.zip'):
        z = zipfile.ZipFile(path)
        for i in z.infolist():
            if not i.is_dir():
                yield i.filename, (lambda i=i: z.read(i))
    else:
        import qkinstall
        for root, _, files in os.walk(path):
            for f in files:
                p = os.path.join(root, f)
                if qkinstall.MANIFEST in files and qkinstall.ours(p):
                    continue        # our own installed fix is not part of the game we build on
                yield os.path.relpath(p, path).replace('\\', '/'), (lambda p=p: open(p, 'rb').read())


def extract_sources(lang='en'):
    """Copy the quest files the game would load into work/source. Returns {module file: layer}."""
    wanted = {(rel + e).lower(): rel + e for _, rel in MODULES for e in EXTS}
    origin, places = {}, {}
    if not qkconfig.game_root(GAME):
        raise SystemExit('The game was not found at "%s". Run:  python qk.py setup' % GAME)
    shutil.rmtree(SRC, ignore_errors=True)          # a different game folder must not inherit files
    for layer in data_layers(lang):
        for name, read in iter_layer(layer):
            low = name.lower()
            if low in wanted:
                out = os.path.join(SRC, wanted[low])
                os.makedirs(os.path.dirname(out), exist_ok=True)
                with open(out, 'wb') as fh:
                    fh.write(read())
                origin[wanted[low]] = layer
            elif low.startswith('worldini/sectors/') and low.endswith('.places'):
                places[low] = (os.path.basename(name).split('.')[0], read())
    if not origin:
        raise SystemExit('No quest files found under %s. Run:  python qk.py setup' % GAME)
    return origin, list(places.values())


def stale_sources(lang='en'):
    """Quest files whose copy in work/source no longer matches what the game would load now."""
    wanted = {(rel + e).lower(): rel + e for _, rel in MODULES for e in EXTS}
    current = {}
    for layer in data_layers(lang):
        for name, read in iter_layer(layer):
            if name.lower() in wanted:
                current[wanted[name.lower()]] = read
    out = []
    for rel in wanted.values():
        copy = os.path.join(SRC, rel)
        have = open(copy, 'rb').read() if os.path.exists(copy) else None
        now = current[rel]() if rel in current else None
        if have != now and now is not None:
            out.append(rel)
    return sorted(out)


def load_module(name, lang='en', base=None):
    rel = dict(MODULES)[name]
    return E1PModule.load(os.path.join(base or SRC, rel), lang=lang)


# ---------------------------------------------------------------- indexing
SCHEMA = """
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE phrase(module TEXT, id INTEGER, kind TEXT, name TEXT, object TEXT, method TEXT, text TEXT,
                    PRIMARY KEY(module, kind, id));
CREATE TABLE stmt(sid INTEGER PRIMARY KEY, module TEXT, pid INTEGER, pkind TEXT, seq INTEGER, depth INTEGER,
                  kind TEXT, text TEXT, say TEXT, strid INTEGER, guard TEXT);
CREATE TABLE ref(sid INTEGER, module TEXT, pid INTEGER, kind TEXT, tmodule TEXT, key TEXT, mode TEXT);
CREATE TABLE obj(module TEXT, id INTEGER, name TEXT, PRIMARY KEY(module, id));
CREATE TABLE bind(tmodule TEXT, obj INTEGER, method TEXT, pmodule TEXT, pid INTEGER);
CREATE TABLE rep(module TEXT, old INTEGER, new INTEGER);
CREATE TABLE place(name TEXT, sector TEXT);
CREATE INDEX ix_ref ON ref(kind, key);
CREATE INDEX ix_ref_sid ON ref(sid);
CREATE INDEX ix_stmt_p ON stmt(module, pid);
"""

PLACE_CALLS = ('MakeExplosion', 'GoToPlace')


class Indexer:
    def __init__(self, con, name, mod):
        self.con, self.name, self.mod = con, name, mod
        self.dec = Decompiler(mod)
        self.sid = con.execute('SELECT IFNULL(MAX(sid),0) FROM stmt').fetchone()[0]

    def tmod(self, node):
        """Which module a symbol index belongs to: relocated = this addon, otherwise the base game."""
        return self.name if (node.reloc or self.mod.is_main_module) else 'e6q'

    def expr(self, n):
        return self.dec.decompile_expr(n)

    def collect(self, n, sid, pid, write=False):
        """Record every symbol an expression touches."""
        op, refs = n.op, []
        add = lambda kind, tm, key, mode='r': refs.append((sid, self.name, pid, kind, tm, str(key), mode))
        if op == 0x3D and n.val >= 0:
            add('object', self.tmod(n), n.val)
        elif op in (0x03, 0x05) and n.val >= 0:
            add('flag' if op == 0x03 else 'strflag', self.tmod(n), n.val, 'w' if write else 'r')
        elif op == 0x40 and n.name:
            add('attr', '', n.name.lower())
        elif op == 0x41 and n.name:
            add('attr', '', n.name.lower(), 'has')
        elif op in (0x3E, 0x3F, 0x70) and n.name:
            add('attr', '', n.name.lower(), 'w')
        elif op == 0x42 and n.name:
            add('attr', '', n.name.lower(), 'del')
        elif op == 0x1B:
            add('phrase', self.tmod(n), abs(n.val) if isinstance(n.val, int) else n.val, 'call')     # -N = own phrase N
        elif op == 0x5A and n.name:
            add('method', '', n.name, 'call')
        elif op == 0x31:
            add('func', '', self.dec.sym.get_name(0x31, n.val) or 'UserFunc%d' % n.val, 'call')
        elif op == 0x47 and n.name is not None and not n.children:
            add('event', '', n.name.strip('"').lower(), 'ref')
        if refs:
            self.con.executemany('INSERT INTO ref VALUES(?,?,?,?,?,?,?)', refs)
        lhs_write = op in (0x1A, 0x6F)
        for i, c in enumerate(n.children):
            self.collect(c, sid, pid, write=lhs_write and i == 0)

    def add(self, pid, pkind, kind, text, guard, depth, say=None, strid=None):
        self.sid += 1
        self.seq += 1
        self.con.execute('INSERT INTO stmt VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                         (self.sid, self.name, pid, pkind, self.seq, depth, kind, text,
                          say, strid, json.dumps(guard)))
        return self.sid

    def literal(self, n):
        """Spoken text of a string expression: inline string, .txt id, or concatenation."""
        if n.op == 0x23:
            return n.str_val or '', None
        if n.op == 0x6A:
            t = self.mod.txt_file.strings.get(n.val, '') if self.mod.txt_file else ''
            return t, n.val
        if n.op in (0x24, 0x21) and len(n.children) == 2:
            a, i = self.literal(n.children[0])
            b, j = self.literal(n.children[1])
            return a + b, i if i is not None else j
        return '{%s}' % self.expr(n), None

    def is_method(self, n):
        return n.op == 0x2F and len(n.children) == 3 and [c.op for c in n.children] == [0x67, 0x5A, 0x68]

    def walk(self, n, pid, pkind, guard, depth):
        op, ch = n.op, n.children
        if op == 0x2F and not self.is_method(n):
            for c in ch:
                self.walk(c, pid, pkind, guard, depth)
            return
        if op == 0x0C and ch:                                   # if / else
            cond = self.expr(ch[0])
            sid = self.add(pid, pkind, 'if', cond, guard, depth)
            self.collect(ch[0], sid, pid)
            if len(ch) > 1:
                self.walk(ch[1], pid, pkind, guard + [cond], depth + 1)
            if len(ch) > 2 and ch[2].children:
                self.walk(ch[2], pid, pkind, guard + ['not ' + cond], depth + 1)
            return
        if op == 0x0D and len(ch) == 3:                         # switch
            sw = self.expr(ch[0])
            sid = self.add(pid, pkind, 'switch', sw, guard, depth)
            self.collect(ch[0], sid, pid)
            for w in ch[1].children:
                if len(w.children) >= 2:
                    seq = w.children[0]
                    items = ', '.join(self.expr(c) for c in (seq.children if seq.op == 0x2F else [seq]))
                    self.walk(w.children[1], pid, pkind, guard + ['%s is %s' % (sw, items)], depth + 1)
            self.walk(ch[2], pid, pkind, guard + ['%s is anything else' % sw], depth + 1)
            return
        if op == 0x33 and len(ch) in (3, 5):                    # loop
            cond = self.expr(ch[2] if len(ch) == 5 else ch[0])
            sid = self.add(pid, pkind, 'loop', cond, guard, depth)
            for c in ch[:-1]:
                self.collect(c, sid, pid)
            self.walk(ch[-1], pid, pkind, guard + ['while ' + cond], depth + 1)
            return
        if op == 0x17 and len(ch) >= 2:                         # player dialogue choice
            say, strid = self.literal(ch[0])
            code = self.expr(ch[1])
            sid = self.add(pid, pkind, 'answer', 'answer (%s)' % code, guard, depth, say, strid)
            self.collect(ch[0], sid, pid)
            self.collect(ch[1], sid, pid)
            if len(ch) > 2:
                self.walk(ch[2], pid, pkind, guard + ['player picks "%s"' % say[:80]], depth + 1)
            return
        if op == 0x16 and ch:                                   # NPC line
            say, strid = self.literal(ch[0])
            sid = self.add(pid, pkind, 'say', 'say', guard, depth, say, strid)
            self.collect(ch[0], sid, pid)
            return
        if op == 0x48:                                          # deferred action
            head = [self.expr(c) for i, c in enumerate(ch) if i != 1]
            trigger = head[0] if head else '?'
            sid = self.add(pid, pkind, 'event', 'when %s' % trigger, guard, depth)
            for i, c in enumerate(ch):
                if i != 1:
                    self.collect(c, sid, pid)
            if len(ch) > 1:
                self.walk(ch[1], pid, pkind, guard + ['later, when ' + trigger], depth + 1)
            return

        text = self.dec.decompile_statement(n)
        kind = {0x1B: 'call', 0x58: 'bind', 0x46: 'throw', 0x1A: 'set', 0x6F: 'set', 0x3F: 'set',
                0x70: 'set', 0x3E: 'set'}.get(op, 'cmd')
        sid = self.add(pid, pkind, kind, text, guard, depth)
        self.collect(n, sid, pid)
        if op == 0x58 and ch and ch[0].op == 0x3D:
            self.con.execute('INSERT INTO bind VALUES(?,?,?,?,?)',
                             (self.tmod(ch[0]), ch[0].val, n.name, self.tmod(n), n.val))
        if op == 0x46 and ch:
            for name in re.findall(r'event_id\("(.*?)"\)', text):
                self.con.execute('INSERT INTO ref VALUES(?,?,?,?,?,?,?)',
                                 (sid, self.name, pid, 'event', '', name.strip('\\"').lower(), 'throw'))
        for call in PLACE_CALLS:
            for place in re.findall(call + r'\("([^"\\]*)"', text):
                self.con.execute('INSERT INTO ref VALUES(?,?,?,?,?,?,?)',
                                 (sid, self.name, pid, 'place', '', place, 'r'))

    def phrase(self, pid, pkind, name, text, body):
        obj, _, method = name.partition('::') if '::' in name else ('', '', name)
        self.con.execute('INSERT OR REPLACE INTO phrase VALUES(?,?,?,?,?,?,?)',
                         (self.name, pid, pkind, name, obj, method, text))
        self.seq = 0
        if body is not None:
            self.walk(body, pid, pkind, [], 0)

    def run(self):
        d, mod = self.dec, self.mod
        other = 0

        def visit(node, check):
            nonlocal other
            body = node.children[0] if node.children else None
            if node.op == 0x09:
                pid = d.offset_to_phrase_id.get(node.file_offset, 0)
                name = (d.sym.get_name(0x09, pid, reloc=not mod.is_main_module) or node.name or '') if pid else ''
                self.phrase(pid, 'phrase', name, d.decompile_phrase(node), body)
            elif node.op in (0x08, 0x0A, 0x0B):
                other += 1
                kind = {0x08: 'conv', 0x0A: 'initial', 0x0B: 'error'}[node.op]
                cht = d.cht_by_pos.get(node.file_offset)
                cid = (cht.conv_id if cht and cht.conv_id > 0 else other)
                name = (d.sym.get_name(0x08, cid, reloc=not mod.is_main_module) if node.op == 0x08 else kind) or kind
                self.phrase(cid, kind, name, d.decompile_top_node(node), body)
                for sub in (node.children[1].children if len(node.children) > 1 else []):
                    visit(sub, check)
            elif node.op == 0x2F:
                for c in node.children:
                    visit(c, check)

        d._cht_sec_cursor = 0
        for node in mod.top_nodes:
            visit(node, None)
        for old, new in mod.rep_pairs:
            self.con.execute('INSERT INTO rep VALUES(?,?,?)', (self.name, old, new))


def index_objects(con, loaded):
    """Name every object we can: from the decompiler's symbol table and from method-bound phrase names."""
    for name, mod in loaded.items():
        dec = Decompiler(mod)
        ids = {int(r[0]) for r in con.execute("SELECT DISTINCT key FROM ref WHERE kind='object' AND tmodule=?", (name,))}
        for i in ids:
            n = dec.sym.get_name(0x3D, i, reloc=not mod.is_main_module)
            if n:
                con.execute('INSERT OR IGNORE INTO obj VALUES(?,?,?)', (name, i, n))
    # fall back to "Name::Method" of the phrases bound to an object
    con.execute("""INSERT OR IGNORE INTO obj SELECT b.tmodule, b.obj, p.object FROM bind b
                   JOIN phrase p ON p.module=b.pmodule AND p.id=b.pid AND p.kind='phrase' WHERE p.object<>''""")


def build(lang='en', log=print):
    os.makedirs(WORK, exist_ok=True)
    origin, places = extract_sources(lang)
    tmp = DB + '.new'
    if os.path.exists(tmp):
        os.remove(tmp)
    con = sqlite3.connect(tmp)
    con.executescript(SCHEMA)
    loaded = {}
    for name, rel in MODULES:
        if rel + '.gen' not in origin:
            continue
        loaded[name] = load_module(name, lang)
        Indexer(con, name, loaded[name]).run()
        log('indexed %-11s %6d phrases  (from %s)' % (
            name, con.execute('SELECT COUNT(*) FROM phrase WHERE module=?', (name,)).fetchone()[0],
            os.path.basename(origin[rel + '.gen'])))
    # a phrase swapped in over a base one is the same phrase to the game: give it the same name
    con.execute("""UPDATE phrase SET (name,object,method) = (SELECT o.name,o.object,o.method FROM rep r JOIN phrase o
                   ON o.module='e6q' AND o.kind='phrase' AND o.id=r.old WHERE r.module=phrase.module AND r.new=phrase.id LIMIT 1)
                   WHERE kind='phrase' AND name='' AND EXISTS (SELECT 1 FROM rep r JOIN phrase o ON o.module='e6q'
                   AND o.kind='phrase' AND o.id=r.old AND o.name<>'' WHERE r.module=phrase.module AND r.new=phrase.id)""")
    index_objects(con, loaded)
    for sector, raw in places:
        text = raw.decode('cp1251', errors='replace')
        for m in re.finditer(r'^\s*Place\s+"([^"]*)"', text, re.M):
            con.execute('INSERT INTO place VALUES(?,?)', (m.group(1), sector))
    import qkquests
    qkquests.index(con)
    con.execute('INSERT INTO meta VALUES(?,?)', ('origin', json.dumps(origin)))
    con.execute('INSERT INTO meta VALUES(?,?)', ('lang', lang))
    con.execute('INSERT INTO meta VALUES(?,?)', ('game', GAME))
    con.commit()
    con.close()
    # copy into place through SQLite: Windows cannot rename over a database a running editor has open
    src, dst = sqlite3.connect(tmp), sqlite3.connect(DB)
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()
    os.remove(tmp)
    return DB


def built_from():
    """The game folder the database was indexed from, or None if there is no database."""
    if not os.path.exists(DB):
        return None
    con = sqlite3.connect(DB)
    try:
        row = con.execute("SELECT value FROM meta WHERE key='game'").fetchone()
    except sqlite3.DatabaseError:
        return None
    finally:
        con.close()
    return row[0] if row else None


def connect():
    if not os.path.exists(DB):
        raise SystemExit('No database yet. Run:  python qk.py build')
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    return con
