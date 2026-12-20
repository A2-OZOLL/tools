# A2-OZOLL tools

| What happened? | Try this | Runs in |
|---|---|---|
| The agent finished, but the file I opened looks unchanged. | [Find My Edit](codex/find-my-edit/skills/find-my-edit/README.md) locates the change across Git worktrees and checks for conflicts with staged and unstaged edits. | Codex, Claude Code or Python |
| The clip shows a fight in seconds. A new player waits minutes. | [First Five](codex/roblox-first-five/skills/roblox-first-five/SKILL.md) compares the wait with the first five minutes of Roblox retention. | Codex, Claude Code, Python or a local browser |

The tools run locally. They require no API key. Your assistant may still use its usual model credits and process the input or output you share with it.

[Install in Codex](#install-in-codex) · [Install in Claude Code](#install-in-claude-code) · [Download the source ZIP](https://github.com/A2-OZOLL/tools/archive/refs/heads/main.zip)

## Try First Five with fictional players

Download and open [first-five.html](codex/roblox-first-five/skills/roblox-first-five/assets/first-five.html) in your browser. Change the first playable moment from 165 seconds to 45. Or run this from the repository root.

```sh
python codex/roblox-first-five/skills/roblox-first-five/scripts/first_five.py --demo --at 165
```

At 150 seconds the sample has 69% still playing. At 180 seconds it has 50%. The tool gives you those two readings. It can't tell you exactly who saw the fight or why someone left.

## Install in Codex

Run the first command once. Then install whichever tools you want.

```sh
codex plugin marketplace add https://github.com/A2-OZOLL/tools.git
codex plugin add roblox-first-five@a2-ozoll-tools
codex plugin add find-my-edit@a2-ozoll-tools
```

Open a fresh session in your project. Give it a filename or tell it what the player expects to do.

> Use Find My Edit to find Scoreboard.lua in this repo's linked worktrees. Show which branch changed it and whether it conflicts with my own edits. Only run the dry run.

> Use First Five for Roblox. My thumbnail shows a floor dropping. Trace the fastest route from joining to choosing a side, then to seeing the floor drop. Show the waits in seconds and the code behind them. Separate fresh and running servers.

## Install in Claude Code

In your terminal, add this repository as a marketplace, then choose either or both installs.

```sh
claude plugin marketplace add https://github.com/A2-OZOLL/tools.git
claude plugin install find-my-edit@a2-ozoll-tools
claude plugin install roblox-first-five@a2-ozoll-tools
```

Start a fresh session at the Git root where you expected the edit. Replace the example path with your file.

```text
/find-my-edit:check ui/Score board.py
```

The [Claude skill](plugins/find-my-edit/skills/check/SKILL.md) is explicit and read-only. The [Codex version](codex/find-my-edit/skills/find-my-edit/SKILL.md) also supports a separately requested local patch export. Neither applies a change automatically. A clean preview alone can't establish that a patch works.

Try [First Five in Claude Code](plugins/roblox-first-five/skills/compare/SKILL.md) with the fictional curve. Replace `demo` with a local total export path when ready.

```text
/roblox-first-five:compare demo 165
```

## Local installation

If you downloaded the ZIP, extract it and open the folder containing this README. Replace the GitHub URL in the appropriate marketplace command with a single dot (`.`). Then run the same plugin install commands.

## Requirements and checks

The scripts use Python 3.10+ and the standard library. Find My Edit also needs a recent Git and a trusted local repository. It searches linked worktrees of one repository, excluding separate clones and stashes. Run these tests from a writable copy. They create temporary Git fixtures.

```sh
python -I -B codex/find-my-edit/skills/find-my-edit/test_find.py
python -I -B tests/test_plugin.py
```

Keep personal recordings and analytics exports local. Only share data you intend your assistant to process.
