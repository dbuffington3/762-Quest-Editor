# 762-Quest-Editor

**questkit** is a quest viewer and editor for **7.62 Hard Life** (HLA compatible), based on the decompiler from
[Petra](https://m-petra-fn.github.io/Petra-762-Modding-Docs/quest-decompiler/). It reads the quest scripts your own game loads, indexes them into
SQLite, shows every quest with its conversations in plain terms, lets you reword lines or edit script steps as blocks,
test-builds every change, and offers MCP access for AI assistants.

**No game files are included.** Everything is read from your installed copy.

## Requirements

- Windows and Python 3.10 or newer, from [python.org](https://www.python.org/downloads/). Keep the default options
  (they include the folder picker). No pip installs.
- 7.62 Hard Life, installed.
- [E1PQuestTool](https://m-petra-fn.github.io/Petra-762-Modding-Docs/quest-decompiler/) by Petra, which does the
  decompiling and compiling. Download it yourself and extract it anywhere. It is not part of this project.

## Start

1. Download this project (green **Code** button, **Download ZIP**) and extract it.
2. Open the extracted folder, click the address bar, type `powershell` and press Enter.
3. Run:

        python qk.py web

4. Open <http://127.0.0.1:8762> in your browser. Leave the PowerShell window open while you use it;
   Ctrl+C stops it. The server listens on your own machine only.

### First run: tell it where things are

A Steam copy of the game, and the decompiler in your Downloads folder, are found automatically. If either is
missing, this page appears instead of the quests. It is always available under **Game folder**.

![The folder setup page](docs/images/setup.png)

1. **The game folder**, the one holding `HLA.exe` and `Data`. Works with any drive or Steam library, and with
   copies from elsewhere. In Steam: right-click the game, *Manage*, *Browse local files*.
2. **Browse** opens a normal folder window. If you don't see it, check behind the browser.
3. **Save and read the game** indexes your quests. It takes a minute or so, once. Do it again after adding or
   removing a mod.

Prefer the command line? `python qk.py setup --game "D:\Games\7.62 Hard Life" --tool "D:\tools\Petra-Quest-Decompiler"`.
The `QK_GAME` and `QK_TOOL` environment variables override the saved folders.

## A short tour

### Find a quest

![The quest list](docs/images/home.png)

1. Search by quest title, person, or a line of dialogue you remember.
2. Filter by status, your own notes, or the base game's quests.
3. Pick which save to read progress from. It is empty here because these pictures were taken without saves.
4. Nothing changes in the game until you press this. Close the game first.
5. Change the game or decompiler folder.

### Work out what a quest wants

![A quest page](docs/images/quest.png)

1. **Who is who:** real names, what they do, and where to find them.
2. **How to get this quest:** who to ask and what you need first. Below it is who to talk to, in order.

### Read and reword conversations

![A conversation](docs/images/talk.png)

1. Each person's conversation in order: your choices on the right, their answers on the left.
2. **Edit** rewords a line. It is test-built as soon as you save.
3. **step N** opens that piece of script in the editor.

### Edit a step

![The step editor](docs/images/editor.png)

1. The quest this step belongs to.
2. Each line, choice, condition or action is a block. Arrows move it, the cross deletes it.
3. **Add** puts new blocks in, including inside a choice.
4. **Save and test-build** checks that the game's format accepts your change. It does not prove it plays well.
5. Puts the step back as the game had it.

### Dig into the scripts

![The advanced page](docs/images/advanced.png)

1. Type dialogue text, a step name, a flag or an object, then use one of the buttons.
2. **Search** finds matching lines and steps.
3. **Trace effect** shows who causes something to happen, and under what conditions.
4. **Where used** lists every place a flag, object, event or place appears.
5. **Quest map** draws a diagram (it needs an internet connection).
6. **Checks** lists likely script mistakes, as shown here. Some are harmless.
7. **Fixes** shows your change files.

If you're just starting: pick a quest you're stuck on, read *How to get this quest* and *Who to talk to*, and
only then try rewording a single line. Keep a save from before you put anything into the game.

## Changing the game

Changes are `.e1plus` files in `fixes\`, applied in file-name order. A build first recompiles the untouched module and
stops unless it matches the original byte for byte. Nothing reaches the game until you press **Put my changes into the
game** (or `python qk.py install`): the built files are placed loose under `Data\`, the game's archives are not
rewritten, and `uninstall` takes them out again. Close the game first.

**Be careful:** builds from this tool have not been verified in play. Keep a save from before you install.

## Command line

    python qk.py setup                      show or set the game and decompiler folders
    python qk.py build                      index the game again (after changing mods)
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

They need the game and decompiler set up and `python qk.py build` run; the game folder is only read. A few minutes in total.

    python -I tests\test_toolkit.py
    python -I tests\test_quests.py
    python -I tests\test_edit.py

## Credits and licence

GPL v3, see [LICENSE](LICENSE). The save reader is based on GPL v3 work, (C) 2017 Stanislav Bobovych.
Decompiler and compiler: Petra's E1PQuestTool (not included). 7.62 and Hard Life belong to their owners; this is an
unofficial fan tool.
