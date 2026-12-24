"""Where the game and Petra's E1PQuestTool are on this computer.

Order of preference: the QK_GAME / QK_TOOL environment variables, then config.json beside this file
(written by the setup page or `python qk.py setup`), then a search of the usual places.
Imports nothing from the rest of questkit, so it works before anything else can.
"""
import glob, json, os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.join(HERE, 'config.json')
ENV = {'game': 'QK_GAME', 'tool': 'QK_TOOL'}
GAME_NAME = '7.62 Hard Life'
NEEDS = ('e1p_format.py', 'e1p_decompiler.py', 'apply_e1plus.py')


class NotSetUp(RuntimeError):
    pass


def load():
    try:
        with open(FILE, encoding='utf-8-sig') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def clean(path):
    """A path as a person pastes it: quotes and stray spaces off, variables expanded."""
    path = str(path or '').strip().strip('"').strip()
    return os.path.normpath(os.path.expandvars(os.path.expanduser(path))) if path else ''


def game_root(path):
    """The game folder meant by path (the folder, its Data folder, or a file in it), else ''."""
    path = clean(path)
    if os.path.isfile(path):
        path = os.path.dirname(path)
    if os.path.basename(path).lower() == 'data':
        path = os.path.dirname(path)
    return path if path and os.path.isfile(os.path.join(path, 'Data', 'HardLife.zip')) else ''


def tool_root(path):
    """The E1PQuestTool folder meant by path (also src, src\\tools, or a folder one or two above), else ''."""
    path = clean(path)
    if os.path.isfile(path):
        path = os.path.dirname(path)
    if not os.path.isdir(path):
        return ''
    above = [path, os.path.dirname(path), os.path.dirname(os.path.dirname(path))]
    below = [p for depth in ('*', os.path.join('*', '*')) for p in sorted(glob.glob(os.path.join(glob.escape(path), depth)))]
    for root in above + below:
        if all(os.path.isfile(os.path.join(root, 'src', 'tools', n)) for n in NEEDS):
            return root
    return ''


def steam_libraries():
    """Every folder Steam installs games into."""
    roots = []
    try:
        import winreg
        for hive, key, value in ((winreg.HKEY_CURRENT_USER, r'Software\Valve\Steam', 'SteamPath'),
                                 (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\WOW6432Node\Valve\Steam', 'InstallPath')):
            try:
                with winreg.OpenKey(hive, key) as k:
                    roots.append(winreg.QueryValueEx(k, value)[0])
            except OSError:
                pass
    except ImportError:
        pass
    roots.append(os.path.join(os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)'), 'Steam'))
    libraries = []
    for root in roots:
        libraries.append(root)
        try:
            with open(os.path.join(root, 'steamapps', 'libraryfolders.vdf'), encoding='utf-8', errors='replace') as f:
                libraries += [m.replace('\\\\', '\\') for m in re.findall(r'"path"\s+"([^"]*)"', f.read())]
        except OSError:
            pass
    return list({os.path.normcase(os.path.normpath(p)): os.path.normpath(p) for p in libraries}.values())


def find_games():
    found = [os.path.join(lib, 'steamapps', 'common', GAME_NAME) for lib in steam_libraries()]
    return [p for p in found if game_root(p)]


def find_tools():
    places = [os.path.dirname(HERE), os.path.expanduser('~\\Downloads')]
    found = []
    for place in places:
        for p in sorted(glob.glob(os.path.join(glob.escape(place), '*Quest*Decompiler*'))):
            root = tool_root(p)
            if root and root not in found:
                found.append(root)
    return found


ROOT = {'game': game_root, 'tool': tool_root}
FIND = {'game': find_games, 'tool': find_tools}


def get(kind):
    """The folder to use for 'game' or 'tool'. Falls back to what was asked for, so messages can name it."""
    asked = os.environ.get(ENV[kind]) or load().get(kind)
    if asked:
        return ROOT[kind](asked) or clean(asked)
    found = FIND[kind]()
    return found[0] if found else ''


def save(game, tool):
    """Check both folders and remember them. Raises ValueError saying which one is wrong."""
    roots = {'game': game_root(game), 'tool': tool_root(tool)}
    problems = []
    if not roots['game']:
        problems.append('That is not the game folder: it should hold Data\\HardLife.zip.')
    if not roots['tool']:
        problems.append('That is not E1PQuestTool: it should hold src\\tools\\e1p_format.py.')
    if problems:
        raise ValueError(' '.join(problems))
    with open(FILE, 'w', encoding='utf-8') as f:
        json.dump(roots, f, indent=1)
    for name in ENV.values():
        os.environ.pop(name, None)      # what was just chosen wins for the rest of this run
    return roots


def status():
    game, tool = get('game'), get('tool')
    return {'game': game, 'tool': tool, 'game_ok': bool(game_root(game)), 'tool_ok': bool(tool_root(tool)),
            'found_games': find_games(), 'found_tools': find_tools(),
            'from_env': [n for n in ENV.values() if os.environ.get(n)]}


def browse(title, start=''):
    """Show the Windows folder picker and return the choice ('' if cancelled).

    Runs in its own process: Tk must own a main thread, and the web server answers on other threads."""
    script = ('import sys, tkinter\n'
              'from tkinter import filedialog\n'
              'sys.stdout.reconfigure(encoding="utf-8")\n'
              'w = tkinter.Tk(); w.withdraw(); w.attributes("-topmost", True)\n'
              'print(filedialog.askdirectory(parent=w, title=sys.argv[1], initialdir=sys.argv[2] or None, mustexist=True))')
    start = clean(start)
    done = subprocess.run([sys.executable, '-I', '-c', script, title, start if os.path.isdir(start) else ''],
                          capture_output=True, encoding='utf-8', errors='replace')
    if done.returncode:
        raise RuntimeError('Could not open a folder window. Paste the folder path instead.')
    return clean(done.stdout.strip())
