# Find My Edit

## Start with a sentence

> Find the missing change from my other chat. Keep my local work intact.

The assistant can start from the current project, with no filename. Discovery reads the other linked checkouts. A request to recover one unambiguous edit can produce a private merged copy outside Git. The original code stays in place. Use the filename lookup below for a more detailed check.

## Specific files

An agent says the change is done. Your file looks the same. Run one check from the checkout where you expected to see the edit.

```text
/find-my-edit:check ui/Score board.py
```

A filename alone also works. If several files share that name, compare their paths and branches. In a project with two linked worktrees, a typical answer might be

> The edit is on agent/demo in ui/Score board.py. Your staged edit on main overlaps the same lines. Leave both copies in place until you review the conflict.

## Install from the GitHub marketplace

When the repository is available, enter this in Claude Code.

```text
/plugin install find-my-edit --marketplace A2-OZOLL/tools
```

## Try it for one session

Use a current Claude Code CLI, Git and Python 3.10+ on PATH. Run this from the intended Git root, replacing the example path with this unpacked plugin directory.

```powershell
claude --plugin-dir "C:\Tools\find-my-edit"
```

Then enter the slash command above. The plugin has no automatic hooks, tool grants, network service or installation step. Claude Code's normal permissions and usage apply. Paths, branch names and verdicts may enter the Claude conversation. Only use trusted local repositories.

## Run without Claude

Extract the plugin ZIP outside the project. From your project root run the helper directly and paste one filename when prompted.

```powershell
python -I -B -X utf8 "C:\Tools\find-my-edit\skills\check\find_my_edit.py" --check all
```

The filename helper uses Git and the Python standard library. It reads local Git data and matching files. It has no export or apply command. The staged view compares HEAD with the index. The unstaged view compares the index with disk. Combined covers both. Committed refers to the last first-parent change to that path.

A clean preview checks the base file and three lines of surrounding context against the index and working file. Edits outside that context can coexist. Shifted lines, duplicate context and line endings can require manual review. Results are snapshots. Rerun after changes.

The tool covers linked Git worktrees only. Separate clones, stashes, ignored untracked files, custom checkout filters and file mode changes are outside its scope. It skips suspicious paths, links, unsupported content and files over 512 KiB. Detection cannot identify every secret. A successful check provides no evidence of test results.

[Claude Code plugin guide](https://code.claude.com/docs/en/plugins/create) · [MIT license](LICENSE)
