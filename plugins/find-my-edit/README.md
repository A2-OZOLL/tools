# Find My Edit

## Start with a sentence

> The other chat finished but the button never changed. Find the edit and leave my work untouched.

Open the intended Git project and ask in your own words. The assistant can run `auto.py` without arguments. It checks linked worktrees and surviving local branches even if the temporary checkout closed. No filename, exact wording or workspace location required.

In a fictional project, a chat closed its checkout but left the local branch `chat/retry`. Automatic discovery found two files.

| File | Latest file change | Branch tip |
| --- | --- | --- |
| `ui panel/Retry button.py` | `6e48f74425ba` | `491bc4ec930c` |
| `note.md` | `491bc4ec930c` | `491bc4ec930c` |

The button file is the place to start. To identify the commit that added a particular label, search for its exact wording.

## Find an edit after the checkout closes

> My other chat added “Resume upload”. Find the commit in this repo even if the checkout closed. Leave everything untouched.

The phrase finds the earlier label edit. The latest change to the button file only changed its color.

```text
committed 042b642e3d00 | chat/retry (no checkout, tip 491bc4ec930c) | ui panel/Retry button.py:1
Review this commit for that path against your index and working file before copying.
```

Run from the intended project with the installed script path. These PowerShell examples use fixed sample data. An assistant should pass the query as a separate stdin buffer, never as shell code.

```powershell
'Resume upload' | python -I -B -X utf8 "<plugin folder>\skills\check\auto.py" --phrase --brief
'Retry button.py' | python -I -B -X utf8 "<plugin folder>\skills\check\auto.py" --file --brief
```

- Omit `--brief` for all matches in JSON. Locations sharing a matching commit and path are grouped. Tree numbers follow the current non-bare worktree list. A location with `tree: null` has no checkout and can only supply committed changes.
- If a folder disappears while Git still lists it as prunable, a verified branch commit can still appear. The result stays incomplete because pending edits are unknown. The lookup leaves the registration untouched.
- File lookup accepts a basename or repo-relative path. Phrase lookup checks case-insensitive literal fragments in new or changed lines. It attributes a committed line at the source revision to the last commit that touched it. If no changed line matches a divergent path, it checks up to 32 unmerged commit subjects for that path. Subject hits need review. Output includes matching path and branch metadata. It omits source text and commit subjects.
- Both hints check linked worktrees and surviving unmerged local branches in this trusted repository. They skip remote refs, separate clones, stashes, deleted branches and exact versions already at home. Removed text, reverted changes and unchanged line moves are outside the line search. Uncommitted files from a removed checkout cannot be found this way.
- Discovery is read-only. In automatic results, `commit` identifies the file change and `source` identifies the branch tip. Check `locations` for shared commits, `competing_paths` for alternatives and `incomplete` for gaps. Rerun after changes.
- A result with `tree: null` is for review only. Conflict previews and private recovery copies require an open linked checkout. A match cannot prove authorship or a clean fit.
- Limits are 64 other worktrees, 256 local branch names, 64 additional distinct tips and 320 candidate paths, with a 90-second soft budget and Git command timeouts. Skipped work, unsafe data or unverified history can make results incomplete. Files over 512 KiB, more than 48 matching new lines in a committed file and local clean filters on a checkout can require a narrower check.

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

The detailed preview covers linked Git worktrees only. Separate clones, stashes, ignored untracked files, custom checkout filters and file mode changes are outside its scope. It skips suspicious paths, links, unsupported content and files over 512 KiB. Detection cannot identify every secret. A successful check provides no evidence of test results.

[Claude Code plugin guide](https://code.claude.com/docs/en/plugins/create) · [MIT license](LICENSE)
