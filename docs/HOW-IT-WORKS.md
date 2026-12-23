# How it works

Game quest files -> decompiled with E1PQuestTool -> SQLite (`work\quests.db`) -> web pages, CLI and MCP.
Your changes -> `fixes\*.e1plus` -> patched script -> compiled into `work\out` -> (optional) copied into the game.

| File | Job |
|---|---|
| `qkcore.py` | finds the files the game loads, builds the database |
| `qkq.py` | search, traces, diagrams, checks |
| `qkfix.py` | applies fixes, compiles, verifies |
| `qkedit.py` | the block editor: script step <-> blocks, safe saving |
| `qkquests.py` | quest pages, wording edits, notes |
| `qktalk.py`, `qkflow.py`, `qkpeople.py` | conversations as dialogue, talking order, character names |
| `qksave.py` | quest status from a save |
| `qkinstall.py` | copy into the game and take out again |
| `qkweb.py`, `*.html` | local web server and pages |
| `qkmcp.py` | MCP server |

## Script steps

Hard Life's quests are thousands of numbered "phrases" (here: steps). A step says lines, offers choices, changes state
and calls other steps (`call Phrase^[-N]()` means this module's step N).

The editor keeps anything it does not understand as a script line, so a step can be opened and saved without loss.
On save it builds, reads the compiled step back and compares it; a difference other than added brackets is refused and
your files are left as they were. Saved steps are `fixes\zz-step-NNNNN.e1plus` and apply after all other fixes.
A wording edit taken over by the editor is kept beside it (`.was`) and returns when you undo.

## Limits

- Nothing built here has been verified in play.
- Whole new quests cannot be created: a quest needs a script object and a title that the step files cannot add. You can
  add branches, choices and new steps to existing conversations.
- Base game (`e6q`) dialogue lives in a text table that the compiler cannot rewrite safely; its code can be changed,
  its wording cannot.
- Stage summaries and checks cover common cases; checks report candidates, not proven bugs.
- A mod with its own copy of the quest file wins over an installed fix.
- Saves hold variables and scheduled events, not scripts: a changed script applies the next time that step runs.
- The addon compiler writes a different top-level entry count than the original; `qkfix.py` restores it.
