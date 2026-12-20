# Find My Edit

## Start with a sentence

> Find the missing change from my other chat. Keep my local work intact.

The assistant can start from the current project, with no filename. Discovery reads the other linked checkouts. A request to recover one unambiguous edit can produce a private merged copy outside Git. The original code stays in place. Use the filename lookup below for a more detailed check.

## Specific files

An agent linked the clean copy. Where did the edit go?

## One paste for Codex or Claude Code

Extract the ZIP outside your project and give the local agent the extracted [SKILL.md](SKILL.md) path. Open your intended checkout, then paste the following line with the filename or link. No account, plugin or installation is required by the script.

> Use Find My Edit to locate [filename] across this repo's worktrees. Treat my current checkout as home. Dry-run the likely patch against my staged and unstaged edits. Report the source, ID and any collision. Don't export or change anything.

## Windows quick start

Unzip outside your repository. From that folder, use Python 3.10+ and a recent Git on PATH. Only the Python standard library is used.

```powershell
python -I -B -X utf8 .\find_my_edit.py --repo 'C:\Projects\My App' --check all
```

At the prompt, paste a **single** filename, path or Markdown file link. The prompt treats the line as data. Never paste an agent response into PowerShell. With a known literal name you can also run

```powershell
python -I -B -X utf8 .\find_my_edit.py --repo 'C:\Projects\My App' --check all 'widget demo.py'
```

This lists matching paths in all registered local worktrees of that repository. A recognized absolute link searches the same relative path across branches. The pasted location is marked even if its content is clean. An unknown absolute root falls back to filename matches with a warning. No unrelated clones or directories are searched.

## Pick the right change

Read the worktree path, branch and relative file together. Each eligible change has a distinct ID in brackets.

| Label | Patch starts from | Patch ends at |
| --- | --- | --- |
| committed | First parent of the last first-parent commit touching this path | File at that commit |
| staged | HEAD | Index |
| unstaged | Index | File on disk |
| combined | HEAD | File on disk, including both edits |
| untracked | Absent | New file on disk |

For staged and unstaged edits together, pick **combined** to recover both in one patch. Committed history can appear beside pending edits. A clean file can have a committed change. A path or commit alone cannot prove who made an edit or where tests ran.

## Dry-run one ID

Replace the ID below with one from the other checkout. Use the same home root and query.

```powershell
python -I -B -X utf8 .\find_my_edit.py --repo 'C:\Projects\My App' --check 0123456789abcdef 'widget demo.py'
```

The preview compares the patch's starting file with the home HEAD file, then verifies the three-line unified diff context separately against the home index and working file. The checks run in memory. They create no patch files and run no apply command.

| Result | Meaning |
| --- | --- |
| CLEAN | Both layers fit. Other edits can coexist outside the patch context. |
| COLLISION | An edit overlaps or shifts the required lines, or a creation or deletion conflicts. |
| WRONG BASE | The source expects a different starting file. This includes an unstaged patch that needs a staged change first. |
| ALREADY PRESENT | The result is already at home. |
| STALE | The selected change is no longer available under that ID. Scan again. |
| BLOCKED, REVIEW or a skipped path | No clearance. Check links, permissions, file type, duplicate context or line endings. |

Exit 0 means every checked candidate passed. Exit 2 means at least one needs attention. Exit 1 indicates a failed selection or scan. Read the specific ID's result. The preview can decline changes that a manual merge could resolve. It cannot guarantee a successful build, test or semantic merge. Rerun it after either checkout changes.

## Optional export

Inspect the selected change in its own worktree first. Confirm it contains no secrets or private data, including removed lines and context. Run the same search with its actual ID, without brackets, and a new filename outside every worktree. Paste the same query at the prompt.

```powershell
python -I -B .\find_my_edit.py --repo 'C:\Projects\My App' --export 0123456789abcdef --out '.\rescued.patch' --reviewed
```

The ID is an example. A changed selection, incomplete worktree scan or existing output file stops export. The tool creates a unified text patch only. It never stages, applies, checks out, installs or runs the input.

## Boundaries

- Only use trusted local repos with local Git storage. Keep worktrees stable during the scan. Git indexes are read without refreshing or modifying them. No online lookup, shell, external diff, text conversion or checkout filter is used.
- Only nonignored untracked files and paths in HEAD or the index are considered. No stashes, old deletions absent from HEAD and the index, nested submodule contents or other clones. Renames appear as separate paths. History is path-based.
- Text content only. The tool compares raw bytes, ignores checkout-only CRLF differences in the unstaged view and does not model permissions or custom Git filters. Expect context or line-ending differences when using a patch elsewhere.
- Sensitive paths, common credential patterns, hardlinks, symlinks, junctions, oversized files and unsupported content are skipped or blocked from export. Detection is conservative and cannot identify every secret. Never authorize export of unreviewed content. Empty, binary, non-UTF-8 and large files have no patch. Limit 512 KiB and 12,000 line breaks per version.

## Verify offline

Run `python -I -B test_find.py` in a writable unzipped folder outside a repo. It builds and removes its own temporary two-worktree fixture, checks the files and Git data before and after each search and tests patches on separate copies. No real project is needed. See [Windows test evidence](EVIDENCE.md).

[MIT license](LICENSE)
