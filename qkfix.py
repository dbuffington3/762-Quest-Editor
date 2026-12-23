"""Write, check and compile .e1plus quest fixes. Output goes to work/out only - never into the game."""
import contextlib, glob, io, json, os, re, shutil, struct

import qkcore
from qkcore import E1PModule, Decompiler, load_module
from apply_e1plus import (apply_overrides_to_text, extract_phrases, extract_phrase_replaces,
                          extract_phrase_appends, extract_initial_replaces, _find_matching_brace)

FIXES = os.path.join(qkcore.HERE, 'fixes')
OUT = os.path.join(qkcore.WORK, 'out')


def fix_files():
    return sorted(glob.glob(os.path.join(FIXES, '*.e1plus')), key=lambda p: os.path.basename(p).lower())


def save_fix(name, content):
    """Create or overwrite fixes/<name>.e1plus."""
    safe = ''.join(c for c in name if c.isalnum() or c in ' _-').strip()
    if not safe:
        raise ValueError('Fix name needs letters or digits')
    data = content.replace('\r\n', '\n').encode('cp1251')    # fails here, before the old file is touched
    os.makedirs(FIXES, exist_ok=True)
    path = os.path.join(FIXES, safe + '.e1plus')
    with open(path + '.new', 'wb') as f:
        f.write(data)
    os.replace(path + '.new', path)
    return path


def read(path):
    with open(path, encoding='cp1251', errors='surrogateescape') as f:
        return f.read()


def conflicts(files=None):
    """Which fixes touch the same phrase. A whole-phrase replacement silently discards earlier edits."""
    touched = {}
    for path in files or fix_files():
        text, name = read(path), os.path.basename(path)
        for pid in extract_phrases(text):
            touched.setdefault('phrase %d' % pid, []).append((name, 'replaces all of it'))
        for pid, _, _ in extract_phrase_replaces(text):
            touched.setdefault('phrase %d' % pid, []).append((name, 'edits lines'))
        for pid, _ in extract_phrase_appends(text):
            touched.setdefault('phrase %d' % pid, []).append((name, 'appends'))
        if extract_initial_replaces(text):
            touched.setdefault('initial', []).append((name, 'edits lines'))
    out = []
    for target, hits in touched.items():
        if len({h[0] for h in hits}) > 1:
            bad = any(how == 'replaces all of it' for _, how in hits)
            out.append({'target': target, 'files': ['%s (%s)' % h for h in hits],
                        'severity': 'overwrites' if bad else 'stacked in file-name order'})
    return out


NESTED = re.compile(r'(?:^|\n)([ \t]+)(phrase\s+(\d+)(?:\s+"[^"]+")?[^\n]*\{)')


def nested_phrases(text):
    """{id: (start, end, indent)} for steps written inside a location block; the toolkit cannot see these."""
    out = {}
    for m in NESTED.finditer(text):
        end = _find_matching_brace(text, m.end() - 1)
        if end != -1:
            out[int(m[3])] = (m.start(1), end + 1, m[1])
    return out


def split_nested(files, nested, folder):
    """Take whole-step replacements of nested steps out of the fix files.

    Returns (files for the toolkit, {id: new block}); a later file wins, as with other steps.
    """
    rest, blocks = [], {}
    os.makedirs(folder, exist_ok=True)
    for path in files:
        content = read(path)
        mine = {pid: block for pid, block in extract_phrases(content).items() if pid in nested}
        if mine:
            blocks.update(mine)
            for block in mine.values():
                content = content.replace(block, '')
            path = os.path.join(folder, os.path.basename(path))
            with open(path, 'w', encoding='cp1251', errors='surrogateescape') as fh:
                fh.write(content)
        rest.append(path)
    return rest, blocks


def put_nested(text, blocks):
    found = nested_phrases(text)
    for pid in sorted(blocks, key=lambda p: -found[p][0]):
        start, end, indent = found[pid]
        lines = blocks[pid].split('\n')
        text = text[:start] + '\n'.join([indent + lines[0]] + [indent + x if x else x for x in lines[1:]]) + text[end:]
    return text


def compile_module(mod_name, text, outdir):
    """Compile .e1p text with the toolkit, then restore the original module's entry count."""
    from e1p_cli import main as cli
    import sys
    os.makedirs(outdir, exist_ok=True)
    src = os.path.join(outdir, mod_name + '.e1p')
    with open(src, 'w', encoding='cp1251', errors='surrogateescape') as f:
        f.write(text)
    base = os.path.join(outdir, mod_name)
    argv, sys.argv = sys.argv, ['e1p_cli.py', 'compile', src, '--no-lua-hook', '-o', base]
    log = io.StringIO()
    try:
        with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            cli()
    except SystemExit as e:
        if e.code not in (0, None):
            raise RuntimeError('compile failed:\n' + log.getvalue()[-2000:])
    except Exception as e:
        raise RuntimeError('compile failed: %r\n%s' % (e, log.getvalue()[-2000:]))
    finally:
        sys.argv = argv
    if not os.path.exists(base + '.gen'):
        raise RuntimeError('compile produced no .gen:\n' + log.getvalue()[-2000:])
    return base


def header_count_offset(mod):
    """Byte offset of the 16-bit top-level entry count in an addon .gen."""
    return 20 + 4 + len(mod.addon_name.encode('cp1251')) + 4 + len(mod.addon_version.encode('cp1251')) + 2


def baseline(mod_name, lang, work):
    """Recompile the untouched module. Returns (module, source text, count adjustment, byte-identical?)."""
    mod = load_module(mod_name, lang)
    text = Decompiler(mod).decompile()
    out = compile_module(mod_name, text, os.path.join(work, 'baseline'))
    rel = os.path.join(qkcore.SRC, dict(qkcore.MODULES)[mod_name])
    adjust = 0
    orig = open(rel + '.gen', 'rb').read()
    new = bytearray(open(out + '.gen', 'rb').read())
    if not mod.is_main_module:
        at = header_count_offset(mod)
        adjust = struct.unpack_from('<H', orig, at)[0] - struct.unpack_from('<H', new, at)[0]
        struct.pack_into('<H', new, at, struct.unpack_from('<H', orig, at)[0])
    same = bytes(new) == orig
    for ext in ('.pht', '.cht', '.rht', '.rep'):
        if os.path.exists(rel + ext):
            same = same and os.path.exists(out + ext) and open(out + ext, 'rb').read() == open(rel + ext, 'rb').read()
    return mod, text, adjust, same


def build_fixes(mod_name='HardLife', files=None, lang=None, dry_run=False):
    """Apply fixes to the installed version of a module and compile it. Refuses unless the round trip is exact."""
    if mod_name not in dict(qkcore.MODULES):        # also keeps the rmtree below inside OUT
        raise ValueError('Unknown module %r. Choose one of: %s' % (mod_name, ', '.join(dict(qkcore.MODULES))))
    con = qkcore.connect()
    lang = lang or con.execute("SELECT value FROM meta WHERE key='lang'").fetchone()[0]
    files = files or fix_files()
    if not files:
        raise ValueError('No .e1plus files in %s' % FIXES)
    work = os.path.join(OUT, mod_name)
    shutil.rmtree(work, ignore_errors=True)
    changed_files = qkcore.stale_sources(lang)
    if changed_files:
        raise RuntimeError('The game\'s quest files changed since they were indexed (%s). '
                           'Run "python qk.py build" first.' % ', '.join(changed_files))
    mod, text, adjust, exact = baseline(mod_name, lang, work)
    if not exact:
        raise RuntimeError('%s does not recompile byte-for-byte without changes, so a patched build '
                           'cannot be trusted. Nothing built.' % mod_name)

    before = extract_phrases(text)
    nested = nested_phrases(text)
    plain_files, blocks = split_nested(files, nested, os.path.join(work, 'fixes'))
    log = io.StringIO()
    with contextlib.redirect_stdout(log):
        patched, _, _ = apply_overrides_to_text(text, plain_files, inject_lua_hook=False)
    warnings = [l.strip() for l in log.getvalue().splitlines() if '[!]' in l or 'arning' in l]
    after = extract_phrases(patched)
    changed = [p for p in after if before.get(p) != after[p]]
    if blocks:
        was = patched
        patched = put_nested(patched, blocks)
        now = nested_phrases(patched)
        old = nested_phrases(was)
        changed += [p for p in blocks if patched[now[p][0]:now[p][1]] != was[old[p][0]:old[p][1]]]
    changed = sorted(changed)
    # the toolkit only warns when a target is missing; treat every requested edit that did not land as an error
    for path in files:
        t = read(path)
        asked = [p for p, _, _ in extract_phrase_replaces(t)] + [p for p, _ in extract_phrase_appends(t)]
        warnings += ['%s: phrase %d was not changed' % (os.path.basename(path), p) for p in asked if p not in changed]
    if re.findall(r'@str\(.*', text) != re.findall(r'@str\(.*', patched):
        warnings.append('This module keeps dialogue in a separate .txt table that cannot be rewritten safely; '
                        'do not add or change @str(...) lines.')
    # a whole "phrase N {}" block for an N that does not exist adds a phrase: only the next free numbers make sense
    added = sorted(p for p in after if p not in before)
    expected = list(range(max(before) + 1, max(before) + 1 + len(added)))
    if added != expected:
        warnings.append('There is no phrase %s in %s. A new phrase must use the next free number (%d).'
                        % (', '.join(str(p) for p in added if p not in expected), mod_name, max(before) + 1))
    result = {'module': mod_name, 'fixes': [os.path.basename(f) for f in files], 'changed_phrases': changed,
              'warnings': warnings, 'conflicts': conflicts(files)}
    if warnings:
        result['built'] = False
        return result
    if dry_run or patched == text:
        result['built'] = False
        result['note'] = 'dry run' if dry_run else 'fixes made no difference'
        return result

    out = compile_module(mod_name, patched, os.path.join(work, 'patched'))
    if not mod.is_main_module:
        data = bytearray(open(out + '.gen', 'rb').read())
        at = header_count_offset(mod)
        struct.pack_into('<H', data, at, struct.unpack_from('<H', data, at)[0] + adjust)
        open(out + '.gen', 'wb').write(bytes(data))
    reread = E1PModule.load(out, lang=lang)          # the output must at least parse again
    dest = os.path.join(work, 'Data', os.path.dirname(dict(qkcore.MODULES)[mod_name]))
    os.makedirs(dest, exist_ok=True)
    rel = os.path.join(qkcore.SRC, dict(qkcore.MODULES)[mod_name])
    for ext in qkcore.EXTS:
        src = rel + ext if ext in ('.txt', '.modinfo') else out + ext     # text table: always the original
        if os.path.exists(src):
            shutil.copy2(src, dest)
    result.update(built=True, output=dest, entries=len(reread.top_nodes))
    return result
