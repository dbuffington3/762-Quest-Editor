# 762-Quest-Editor

**questkit** is a quest viewer and editor for **7.62 Hard Life** (HLA compatible), based on the decompiler from
[Petra](https://m-petra-fn.github.io/Petra-762-Modding-Docs/quest-decompiler/). It reads the quest scripts your own game loads, indexes them into
SQLite, shows every quest with its conversations in plain terms, lets you reword lines or edit script steps as blocks,
test-builds every change, and offers MCP access for AI assistants.

**No game files are included.** Everything is read from your installed copy.

## Requirements

- Windows, Python 3.10+. No pip installs.
- 7.62 Hard Life. Set `QK_GAME` if it is not in the default Steam folder.
- [E1PQuestTool](https://m-petra-fn.github.io/Petra-762-Modding-Docs/quest-decompiler/) by Petra, which does the
  decompiling and compiling. Download it yourself and extract it to
  `%USERPROFILE%\Downloads\Petra-Quest-Decompiler` (or set `QK_TOOL`). It is not part of this project.

## Start

    python qk.py build      index the game (again after changing mods)
    python qk.py web        then open http://127.0.0.1:8762

The server listens on your own machine only.

| Page | What it does |
|---|---|
| `/` | Quests by title, with status from your save: how to get each one, who to talk to in order, conversations, journal, notes. Edit wording in place. |
| `/editor` | One script step as blocks: lines, your choices, conditions, actions. Add, move, delete, new steps. |
| `/advanced` | Search, traces, "where used", Mermaid diagrams, consistency checks, raw fix files. |

Click `step N` under any line to open it in the editor, or `strID N` (base game only; Hard Life keeps its text in
the scripts and has no strIDs) to see everywhere that text is used.

## Changing the game

Changes are `.e1plus` files in `fixes\`, applied in file-name order. A build first recompiles the untouched module and
stops unless it matches the original byte for byte. Nothing reaches the game until you press **Put my changes into the
game** (or `python qk.py install`): the built files are placed loose under `Data\`, the game's archives are not
rewritten, and `uninstall` takes them out again. Close the game first.

**Be careful:** builds from this tool have not been verified in play. Keep a save from before you install.

## Command line

    python qk.py search "open an account"   dialogue text, step name or strID
    python qk.py trace BecomeHostile        who does it, under what conditions
    python qk.py symbol AskedAboutAlgeira   where a flag, object, event or place is used
    python qk.py check                      consistency checks
    python qk.py show 4212                  one step (Hard Life); e6q:306 for the base game
    python qk.py diagram 4196               Mermaid flowchart
    python qk.py conflicts                  fixes that touch the same step
    python qk.py fix [--dry-run]            build into work\out without installing

## More

- [docs/HOW-IT-WORKS.md](docs/HOW-IT-WORKS.md): design, files, limits.
- [docs/USING-WITH-AI.md](docs/USING-WITH-AI.md): connect Claude or another assistant.
- [rewrite/GUIDE.md](rewrite/GUIDE.md): rewrite the awkward English with an AI's help.

## Tests

They need the game and `qk.py build`; the game folder is only read. A few minutes in total.

    python -I tests\test_toolkit.py
    python -I tests\test_quests.py
    python -I tests\test_edit.py

## Credits and licence

GPL v3, see [LICENSE](LICENSE). The save reader is based on GPL v3 work, (C) 2017 Stanislav Bobovych.
Decompiler and compiler: Petra's E1PQuestTool (not included). 7.62 and Hard Life belong to their owners; this is an
unofficial fan tool.
