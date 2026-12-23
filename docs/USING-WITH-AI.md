# Using questkit with an AI assistant

An assistant needs to run on your machine, next to your game. A chat window alone cannot do it.

## MCP

From this folder, with Claude Code:

    claude mcp add questkit -- python "%CD%\qkmcp.py"

(PowerShell: use `"$PWD\qkmcp.py"`.) Other MCP clients: run `python qkmcp.py` as a stdio server.
Run `python qk.py build` first.

Tools: search, get_phrase, trace_effect, where_used, run_checks, diagram, quest_map, list_fixes, save_fix,
build_fixes. None of them installs into the game.

Things to ask:

- "Why does the rebel camp turn hostile when I leave? Find the trigger and draft a fix."
- "Run the checks and tell me which findings look like real quest bugs."
- "Show me every place that fails the quest Old friend."

## Without MCP

Point a coding agent at this folder and have it read `README.md` and `docs\HOW-IT-WORKS.md`. To rewrite the English,
follow `rewrite\GUIDE.md`:

    python -I rewrite\export.py 8        makes rewrite\batch-1..8.json from your game
    (the assistant writes out-N.json for each batch, checked with rewrite\check.py N)
    python -I rewrite\apply.py           applies them all and test-builds once

The batch and output files contain game text. Keep them out of public repositories.
