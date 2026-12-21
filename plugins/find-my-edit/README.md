# Find My Edit

## Start with a sentence

> Find the missing change from my other chat. Keep my local work intact.

The assistant can start from the current project, with no filename. Discovery reads the other linked checkouts. A request to recover one unambiguous edit can produce a private merged copy outside Git. The original code stays in place. Use the filename lookup below for a more detailed check.

## Find a clean local commit

> My other chat added “Resume upload”. Find the commit across linked worktrees and tell me what to check before copying. Leave everything untouched.

In a disposable project, `chat/retry` was clean. The same file had been edited again and the tip only updated a note. The lookup traced the matching line back to the earlier commit and skipped an already-merged branch. The numbers below belong to that example.

```text
committed 98d219c9e3aa | chat/retry (tree 2) | ui panel/Retry button.py:1
Review this commit for that path against your index and working file before copying.
```

Run from the intended project with the installed script path. These PowerShell examples use fixed sample data. An assistant should pass the query as a separate stdin buffer, never as shell code.

```powershell
'Resume upload' | python -I -B -X utf8 "<plugin folder>\skills\check\auto.py" --phrase --brief
'Retry button.py' | python -I -B -X utf8 "<plugin folder>\skills\check\auto.py" --file --brief
```

- Omit `--brief` for all matches in JSON. The example filename also found an unstaged edit in a different checkout. Branches sharing the same file commit are grouped. Tree numbers follow the current non-bare worktree list.
- File lookup accepts a basename or repo-relative path. Phrase lookup checks case-insensitive literal fragments in new or changed lines. It attributes a committed line at the source revision to the last commit that touched it. If no changed line matches a divergent path, it checks up to 32 unmerged commit subjects for that path. Subject hits need review. Output includes matching path and branch metadata. It omits source text and commit subjects.
- Only surviving linked worktrees in this trusted project are considered. Reverted history, removed text, unchanged line moves, separate clones and stashes are outside the phrase search. Exact versions already at home are skipped. Matches cannot prove authorship or that a change fits your current work.
- Lookup is read-only and cannot be combined with recovery. The search flags partial coverage for skipped worktrees, unsafe data and limits. It checks up to 64 other worktrees and 320 candidate paths, with a 90-second soft budget and Git command timeouts. Files over 512 KiB, more than 48 new matching lines in a committed file, repository-local clean filters and unsupported data can require a narrower check.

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
