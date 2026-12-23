"""Put a built quest fix into the game as loose files, and take it out again.

The game reads a loose file under Data\\ in preference to the same file inside its zips, so nothing is
rewritten or overwritten. A small manifest beside the files records what questkit put there.
"""
import hashlib, json, os, subprocess

import qkcore

MANIFEST = 'questkit_installed.json'


def md5(path):
    with open(path, 'rb') as f:
        return hashlib.md5(f.read()).hexdigest()


def module_dir(mod_name):
    if mod_name not in dict(qkcore.MODULES):
        raise ValueError('Unknown module %r' % mod_name)
    return os.path.join(qkcore.GAME, 'Data', *dict(qkcore.MODULES)[mod_name].split('/')[:-1])


def manifest(folder):
    try:
        with open(os.path.join(folder, MANIFEST), encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def ours(path):
    """True if path is a file questkit installed and nobody has changed since."""
    entry = manifest(os.path.dirname(path)).get(os.path.basename(path).lower())
    return bool(entry) and os.path.isfile(path) and md5(path) == entry['md5']


def running_game():
    out = subprocess.run(['tasklist', '/fo', 'csv', '/nh'], capture_output=True, text=True, check=True).stdout
    names = (line.split('","')[0].strip('"') for line in out.splitlines())
    return sorted({n for n in names if n.upper().startswith('HLA') and n.lower().endswith('.exe')})


def refuse_if_running():
    running = running_game()
    if running:
        raise RuntimeError('Close the game first (%s is running). Nothing was changed.' % ', '.join(running))


def install(mod_name, built_dir):
    """Copy the files of a fresh build (qkfix.build_fixes' output folder) into the game."""
    refuse_if_running()
    folder = module_dir(mod_name)
    base = dict(qkcore.MODULES)[mod_name].split('/')[-1]
    names = [base + e for e in qkcore.EXTS if os.path.isfile(os.path.join(built_dir, base + e))]
    if base + '.gen' not in names:
        raise RuntimeError('No build found in %s' % built_dir)
    in_the_way = [n for n in names if os.path.exists(os.path.join(folder, n)) and not ours(os.path.join(folder, n))]
    if in_the_way:
        raise RuntimeError('%s already holds files questkit did not put there (%s). Nothing was changed.'
                           % (folder, ', '.join(in_the_way)))
    os.makedirs(folder, exist_ok=True)
    record = manifest(folder)
    for n in names:
        record[n.lower()] = {'module': mod_name, 'md5': md5(os.path.join(built_dir, n))}
    with open(os.path.join(folder, MANIFEST), 'w', encoding='utf-8') as f:     # first, so a partial copy is known
        json.dump(record, f, indent=1)
    for n in names:
        with open(os.path.join(built_dir, n), 'rb') as src, open(os.path.join(folder, n), 'wb') as dst:
            dst.write(src.read())
    return {'installed': names, 'into': folder, 'undo': 'python qk.py uninstall --module %s' % mod_name}


def uninstall(mod_name):
    """Remove what install() added for this module. Files changed since then are left and reported."""
    refuse_if_running()
    folder = module_dir(mod_name)
    record = manifest(folder)
    removed, kept = [], []
    for name, entry in list(record.items()):
        if entry['module'] != mod_name:
            continue
        path = os.path.join(folder, name)
        if os.path.isfile(path):
            if md5(path) != entry['md5']:
                kept.append(name)
                continue
            os.remove(path)
            removed.append(name)
        del record[name]
    at = os.path.join(folder, MANIFEST)
    if record:
        with open(at, 'w', encoding='utf-8') as f:
            json.dump(record, f, indent=1)
    elif os.path.exists(at):
        os.remove(at)
    return {'removed': removed, 'left_alone_because_changed': kept, 'from': folder}
