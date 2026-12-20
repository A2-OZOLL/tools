# Find My Edit · Windows verification

Tested locally with Python 3.12.10 and Git 2.55.0.windows.3. Run `python -I -B test_find.py` to repeat the 13 cases. All test data is synthetic. No real project, remote, installed agent or API is used.

## The recovery case

The main checkout and the linked branch `agent/demo` both have `ui layout/Score board.py`. The agent changed `row_10` from 10 to 42. The user staged `row_0 = 90` and edited `row_19 = 91` on disk.

The preview reported **CLEAN**. On a separate disposable copy, Git accepted the exported patch and the complete resulting bytes matched the expected file with all three values. The helper itself performed no apply operation. The fixture compares file hashes and modification times across both worktrees and their Git data before and after each helper invocation.

| Change to the fixture | Observed result |
| --- | --- |
| User changed row 10 on disk | COLLISION on the working file |
| User staged a conflicting row 10, then restored the file on disk | COLLISION on the staged edit |
| Source changed after its ID was selected | STALE |
| Source expected a different base, even outside the hunk | WRONG BASE |
| New file absent at home, then a user file at the same path | CLEAN, then COLLISION |
| Git symlink entry or Windows junction in the home path | Refused |
| Shell text, encoded traversal or remote file URI | Refused |
| Attempt to combine preview with a file output | Refused |

The suite also checks Windows paths with spaces and line numbers, encoded Markdown links, duplicate filenames, ignored and sensitive paths, binary data, hardlinks, stale exports, overwrite protection and six patch round trips.

The Windows machine did not permit creation of native filesystem symlinks. The tests exercised a real NTFS junction and Git mode 120000. The non-Windows symlink branch remains untested here. The skill instructions were structurally validated. No live Codex or Claude interaction was used to test invocation.
