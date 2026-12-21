"""Find My Edit discovery checks. Run directly with Python 3.10+ and Git."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CODEX = ROOT / "codex/find-my-edit/skills/find-my-edit/auto.py"
CLAUDE = ROOT / "plugins/find-my-edit/skills/check/auto.py"
NAME = "ui panel/Retry button.py"
OLD = b'LABEL = "Try again"\n\n\n\n\nCOLOR = "blue"\n'
NEW = OLD.replace(b"Try again", b"Resume upload")
LINK_PAIR = (b"[Review](https://example.org/sample-project/illustrative-demo-project/pull/123)\n"
             b'<img src="./assets/github-projects/a-long-file-name-for-a-toolbar.svg">\n')
INTRO = b"# Demos\n\n" + LINK_PAIR + b"\n"
GALLERY = b"<!-- gallery -->\n" + LINK_PAIR * 9
LINKS = INTRO + GALLERY
BANNER = b"![Banner](./sample-banner.png)\n"


def snapshot(root):
    return {p.relative_to(root): (hashlib.sha256(p.read_bytes()).digest(), p.stat().st_mtime_ns)
            for p in root.rglob("*") if p.is_file() and not p.is_symlink()}


class Fixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="clean commit ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("GIT_", "SSH_"))}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_ALLOW_PROTOCOL="",
                        TMP=str(self.root), TEMP=str(self.root), TMPDIR=str(self.root),
                        GIT_AUTHOR_DATE="2026-12-20T12:00:00Z", GIT_COMMITTER_DATE="2026-12-20T12:00:00Z")
        self.home, self.agent = self.root / "my checkout", self.root / "agent copy"

    def git(self, cwd, *args):
        return subprocess.run(["git", "-c", "user.name=Example", "-c", "user.email=demo@example.invalid",
                               "-c", "core.autocrlf=false", "-c", "core.hooksPath=" + os.devnull, *args],
                              cwd=cwd, env=self.env, check=True, capture_output=True, timeout=25).stdout.decode().strip()

    def add_tree(self, folder, branch):
        self.git(self.home, "worktree", "add", "-qb", branch, str(folder))

    def commit(self, folder, data, path=NAME, subject="Change"):
        (folder / path).write_bytes(data)
        self.git(folder, "add", "--", path)
        self.git(folder, "commit", "-qm", subject)
        return self.git(folder, "rev-parse", "HEAD")[:12]

    def lookup(self, text, *opts, client=CODEX, reject=False):
        before = snapshot(self.root)
        result = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(client), *opts],
                                cwd=self.home / "ui panel", env=self.env, input=(text + "\n").encode(),
                                capture_output=True, timeout=120)
        after = snapshot(self.root)
        self.assertEqual([(str(k), before.get(k), after.get(k)) for k in before.keys() | after.keys()
                          if before.get(k) != after.get(k)], [], "Discovery changed files")
        printed = (result.stdout + result.stderr).decode().replace("\r\n", "\n")
        for hidden in ("Traceback", "Resume upload", "synthetic-value", "HIDDEN-TEXT", "api_key",
                       str(self.root), "example.invalid", "untrusted@example", "sk-fakeprivate",
                       "sample-banner.png", "illustrative-demo-project", "a-long-file-name"):
            self.assertNotIn(hidden, printed)
        if reject:
            self.assertNotEqual(result.returncode, 0)
            return
        self.assertEqual(result.returncode, 0, printed)
        return printed if "--brief" in opts else json.loads(printed)


class ShallowLookup(Fixture):
    """Only local file transport for setup. No transports during any lookup."""

    def clone(self, split=False, readme=b"Home\n"):
        seed = self.root / "fixture origin"
        (seed / NAME).parent.mkdir(parents=True)
        self.git(seed, "init", "-qb", "main")
        self.commit(seed, OLD)
        self.commit(seed, readme, "README.md")
        if split:
            self.git(seed, "switch", "-qc", "split")
            self.commit(seed, b"Home\nInherited label\n", "README.md")
            self.cut = self.commit(seed, b"metadata\n", "other.md", "Boundary subject")
            self.git(seed, "switch", "-q", "main")
        self.boundary = self.commit(seed, b"base\n", "base.md", "boundary")
        self.env["GIT_ALLOW_PROTOCOL"] = "file"
        try:
            self.git(self.root, "clone", "-q", "--no-local", "--depth=1", "--no-single-branch",
                     seed.as_uri(), str(self.home))
        finally:
            self.env["GIT_ALLOW_PROTOCOL"] = ""
        self.assertEqual(self.git(self.home, "rev-parse", "--is-shallow-repository"), "true")
        self.commit(self.home, b"step one\n", "step.md")
        self.home_tip = self.commit(self.home, b"step two\n", "step.md", "Home edit")
        self.assertEqual(self.git(self.home, "rev-list", "--count", self.boundary + "..HEAD"), "2")
        if split:
            self.other = self.root / "split worktree"
            self.git(self.home, "worktree", "add", "-qb", "side", str(self.other), "origin/split")
            with self.assertRaises(subprocess.CalledProcessError) as err:
                self.git(self.home, "merge-base", "main", "side")
            self.assertEqual(err.exception.returncode, 1)

    def gallery(self, readme=b"Home\nResume upload\n", note_subject="Change"):
        activity = self.root / "detached activity"
        self.git(self.home, "worktree", "add", "-q", "--detach", str(activity), "HEAD")
        first = self.commit(activity, b"activity\n", "activity.md")
        self.git(self.home, "worktree", "add", "-qb", "gallery", str(self.agent), first)
        self.commit(self.agent, b"layout\n", "layout.md", note_subject)
        self.feature_tip = self.commit(self.agent, readme, "README.md", "Add artwork")
        self.assertEqual(self.git(self.agent, "rev-list", "--count", "main..HEAD"), "3")
        self.assertEqual(self.git(self.home, "merge-base", "gallery", "main")[:12], self.home_tip)
        self.assertEqual(self.git(self.agent, "status", "--porcelain"), "")

    def test_links_in_shallow_readme(self):
        self.clone(readme=LINKS)
        self.gallery(readme=INTRO + BANNER + GALLERY, note_subject="Plan sample-banner.png")
        for client in (CODEX, CLAUDE):
            report = self.lookup("sample-banner.png", "--phrase", client=client)
            self.assertEqual(report["status"], "found", report)
            row, = report["matches"]
            self.assertEqual((row["commit"], row["path"], row["line"], row["basis"]),
                             (self.feature_tip, "README.md", 6, "line"))
            self.assertEqual(row["locations"][0]["branch"], "gallery")
            self.assertFalse(report["skipped"])
            self.assertTrue(report["shallow"])
            # The original whole-file checks must still reject this file.
            strict = self.lookup("README.md", "--file", client=client)
            self.assertFalse(strict["matches"])
            self.assertEqual(strict["status"], "incomplete")
            self.lookup("", "--recover", "--branch", "gallery", "--path", "README.md",
                        client=client, reject=True)

    def test_risky_query_and_risky_matching_line(self):
        self.clone(readme=LINKS)
        self.gallery(readme=LINKS + b"[new](./assets/github-projects/some-long-directory/sample-banner.png)\n")
        report = self.lookup("sample-banner.png", "--phrase")
        self.assertFalse(report["matches"])
        self.assertEqual(report["status"], "incomplete")
        self.lookup("x" * 45, "--phrase", reject=True)
        self.lookup("https://example.org/sample-project/illustrative-demo-project/pull/123",
                    "--phrase", reject=True)

    def test_sensitive_documents_cannot_yield_a_subject_or_origin(self):
        self.clone(readme=LINKS)
        self.gallery(readme=LINKS + BANNER + b'api_key = "synthetic-value"\n',
                     note_subject="Plan sample-banner.png")
        bad = [
            b"[link](https://example.org/sample-project/sk-fakeprivate123456789/icon)",
            b"[link](https://user:synthetic-value@example.org/path/to/page)",
            b'<img src="./assets/gallery/' + b"x" * 45 + b'.svg">',
            b"[link](https://example.org/sample-project/path?token=synthetic-value)",
            b"-----BEGIN EXAMPLE PRIVATE KEY-----",
            b"not text\x00",
            b"<<<<<<< unresolved",
            b"opaque " + b"Z" * 48,
        ]
        for i, risk in enumerate(bad):
            (self.agent / f"guard-{i}.md").write_bytes(LINKS + BANNER + risk + b"\n")
        (self.agent / ".env.local").write_bytes(BANNER)
        for client in (CODEX, CLAUDE):
            report = self.lookup("sample-banner.png", "--phrase", client=client)
            self.assertEqual(report["status"], "incomplete")
            self.assertEqual(report["skipped"]["unavailable or excluded file"], len(bad) + 1)
            self.assertEqual(report["skipped"]["excluded path"], 1)
            self.assertFalse(report["matches"])
            self.assertNotIn("README.md", json.dumps(report))

    def test_same_blob_outside_document_stays_excluded(self):
        self.clone(readme=LINKS)
        self.gallery(readme=LINKS + BANNER)
        self.commit(self.agent, LINKS + BANNER, "same.py")
        report = self.lookup("sample-banner.png", "--phrase")
        self.assertEqual(report["status"], "incomplete")
        self.assertEqual([r["path"] for r in report["matches"]], ["README.md"])
        self.assertEqual(report["skipped"]["unavailable or excluded file"], 1)

    def test_complete_local_range(self):
        self.clone()
        self.gallery()
        for client in (CODEX, CLAUDE):
            answer = self.lookup("Resume upload", "--phrase", client=client)
            self.assertEqual(answer["status"], "found")
            self.assertIn("Shallow", answer["summary"])
            hit, = answer["matches"]
            self.assertEqual((hit["commit"], hit["path"], hit["line"]), (self.feature_tip, "README.md", 2))
            self.assertEqual(hit["locations"][0]["branch"], "gallery")
            self.assertNotIn(self.boundary, answer["summary"])
        self.assertEqual(self.lookup("README.md", "--file")["matches"][0]["commit"], self.feature_tip)

    def test_missing_merge_base_and_mixed_coverage(self):
        self.clone(split=True)
        for option, text in (("--phrase", "Inherited label"), ("--file", "README.md")):
            result = self.lookup(text, option)
            self.assertEqual(result["status"], "incomplete")
            self.assertFalse(result["matches"])
            self.assertIn("shallow range", result["summary"])
            self.assertNotIn(self.cut, json.dumps(result))
        self.gallery()
        mixed = self.lookup("Resume upload", "--phrase", client=CLAUDE)
        self.assertEqual(mixed["status"], "incomplete")
        self.assertEqual([r["commit"] for r in mixed["matches"]], [self.feature_tip])
        self.assertIn("shallow range", mixed["summary"])

    def test_shared_boundary_is_a_base_not_an_origin(self):
        self.clone()
        self.git(self.home, "worktree", "add", "-qb", "from-cut", str(self.agent), self.boundary)
        changed = self.commit(self.agent, b"Home\nResume upload\n", "README.md")
        self.assertEqual(self.git(self.home, "merge-base", "main", "from-cut")[:12], self.boundary)
        answer = self.lookup("Resume upload", "--phrase", "--brief")
        self.assertIn(changed, answer)
        self.assertIn("Shallow clone", answer)
        self.assertNotIn(self.boundary, answer)
        same = self.lookup("Home", "--phrase")
        self.assertEqual(same["status"], "none")
        self.assertFalse(same["matches"])

    def test_visible_base_with_an_extra_shallow_root(self):
        self.clone(split=True)
        # Blame on this merge can point at the cut, even though the label predates it.
        self.git(self.home, "worktree", "add", "-qb", "joined", str(self.agent), "main")
        self.git(self.agent, "merge", "--allow-unrelated-histories", "--no-edit", "-X", "theirs", "side")
        self.assertEqual(self.git(self.home, "merge-base", "main", "joined")[:12], self.home_tip)
        self.assertIn(self.cut, self.git(self.agent, "blame", "--root", "-l", "HEAD", "--", "README.md"))
        for query in ("Inherited label", "Boundary subject"):
            result = self.lookup(query, "--phrase")
            self.assertEqual(result["status"], "incomplete")
            self.assertEqual(result["skipped"]["unverified shallow range"], 2)
            self.assertFalse(result["matches"])
            self.assertNotIn(self.cut, json.dumps(result))


class Lookup(Fixture):
    def setUp(self):
        super().setUp()
        (self.home / NAME).parent.mkdir(parents=True)
        self.git(self.home, "init", "-qb", "main")
        self.commit(self.home, OLD)
        self.add_tree(self.agent, "chat/retry")

    def test_clean_and_merged_and_pending(self):
        # Make an old version a true ancestor of home, then undo the change there.
        stale = self.commit(self.agent, NEW)
        self.git(self.home, "merge", "--ff-only", "chat/retry")
        self.commit(self.home, OLD)
        fresh = self.root / "clean chat"
        self.add_tree(fresh, "new/retry")
        origin = self.commit(fresh, NEW)
        last = self.commit(fresh, NEW.replace(b"blue", b"green"))
        tip = self.commit(fresh, b"Unrelated\n", "note.md", "HIDDEN-TEXT")
        self.assertFalse(self.git(fresh, "status", "--porcelain"))
        draft = self.root / "third chat"
        self.add_tree(draft, "work/pending")
        (draft / NAME).write_bytes(OLD.replace(b"Try again", b"Cancel transfer"))
        match = self.lookup("rESUME Upload", "--phrase")
        self.assertEqual(match["status"], "found")
        row, = match["matches"]
        self.assertEqual((row["path"], row["line"], row["commit"]), (NAME, 1, origin))
        self.assertEqual(row["locations"][0]["tip"], tip)
        self.assertNotIn(stale, json.dumps(match))
        brief = self.lookup("Resume upload", "--phrase", "--brief", client=CLAUDE)
        self.assertEqual(brief.strip(), match["summary"])
        self.assertIn("new/retry", brief)
        self.assertIn("Review", brief)
        self.assertNotIn(tip, brief)
        report = self.lookup("Retry button.py", "--file")
        self.assertEqual(report["status"], "ambiguous")
        self.assertEqual({(r["layer"], r.get("commit")) for r in report["matches"]},
                         {("committed", last), ("unstaged", None)})
        self.assertNotIn(stale, json.dumps(report))

    def test_git_line_numbers_with_unicode_separator(self):
        data = "title\u2028subtitle\nResume upload\nblue\n".encode()
        origin = self.commit(self.agent, data)
        self.commit(self.agent, data.replace(b"blue", b"green"))
        for client in (CODEX, CLAUDE):
            row, = self.lookup("Resume upload", "--phrase", client=client)["matches"]
            self.assertEqual((row["line"], row["commit"]), (2, origin))

    def test_redirected_checkout_ancestor(self):
        folder = self.root / "nested"
        folder.mkdir()
        tree = folder / "checkout"
        self.add_tree(tree, "nested")
        self.commit(tree, NEW)
        moved = self.root / "moved"
        folder.rename(moved)
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(moved), str(folder))
        else:
            folder.symlink_to(moved, target_is_directory=True)
        try:
            for client in (CODEX, CLAUDE):
                result = self.lookup("Resume upload", "--phrase", client=client)
                self.assertEqual(result["status"], "incomplete")
                self.assertFalse(result["matches"])
                self.lookup(NAME, "--file", "--repo", str(tree), client=client, reject=True)
        finally:
            folder.rmdir() if os.name == "nt" else folder.unlink()

    def test_pending_layers_index_only_and_spaces(self):
        path = self.agent / NAME
        path.write_bytes(NEW)
        self.git(self.agent, "add", "--", NAME)
        path.write_bytes(OLD)
        added = self.agent / "new item.py"
        added.write_bytes(b"pending line\n")
        (self.agent / "other").mkdir()
        (self.agent / "other/Retry button.py").write_bytes(b"another match\n")
        self.assertEqual(self.lookup("Resume upload", "--phrase")["matches"][0]["layer"], "staged")
        self.assertEqual(self.lookup("pending line", "--phrase")["matches"][0]["layer"], "untracked")
        self.assertEqual(self.lookup("Retry button.py", "--file")["status"], "ambiguous")
        single = self.lookup(NAME.replace("/", "\\"), "--file")
        self.assertEqual(single["status"], "found")
        self.assertEqual(single["matches"][0]["layer"], "staged")
        path.write_bytes(OLD.replace(b"Try again", b"Background job"))
        self.assertEqual(self.lookup("Background job", "--phrase")["matches"][0]["layer"], "unstaged")

    def test_distinct_commits_and_duplicate_detached_tip(self):
        sha = self.commit(self.agent, NEW)
        self.git(self.home, "worktree", "add", "--detach", str(self.root / "same commit"), sha)
        shared = self.lookup("Resume upload", "--phrase")
        self.assertEqual(shared["status"], "found")
        self.assertEqual(len(shared["matches"][0]["locations"]), 2)
        self.assertIn("(detached)", shared["summary"])
        other = self.root / "different chat"
        self.add_tree(other, "other/retry")
        sha2 = self.commit(other, NEW + b"# different behavior\n")
        ambiguous = self.lookup("Resume upload", "--phrase")
        self.assertEqual(ambiguous["status"], "ambiguous")
        self.assertEqual({r["commit"] for r in ambiguous["matches"]}, {sha, sha2})

    def test_changed_lines_only_and_duplicate_at_home(self):
        self.commit(self.agent, NEW)
        self.assertEqual(self.lookup("blue", "--phrase")["status"], "none")
        self.commit(self.home, NEW, subject="Independent identical result")
        self.assertEqual(self.lookup(NAME, "--file")["status"], "none")
        self.assertEqual(self.lookup("Resume upload", "--phrase")["status"], "none")

    def test_hidden_paths_secrets_and_literal_input(self):
        (self.agent / ".env.local").write_bytes(NEW)
        (self.agent / "config.py").write_bytes(NEW + b'api_key = "synthetic-value"\n')
        (self.agent / "sk-fakeprivate123456.py").write_bytes(NEW)
        (self.agent / NAME).write_bytes(NEW)
        res = self.lookup("Resume upload", "--phrase")
        self.assertEqual(res["status"], "incomplete")
        self.assertNotIn(".env", json.dumps(res))
        self.assertNotIn("config.py", json.dumps(res))
        self.assertEqual(len(res["matches"]), 1)
        self.assertFalse(self.lookup("$(touch HIDDEN-TEXT) .*", "--phrase")["matches"])
        for text, args in [('api_key = "synthetic-value"', ["--phrase"]), ("../file.py", ["--file"]),
                           ("a\nb", ["--phrase"]), ("untrusted@example", ["--phrase", "--recover"]),
                           ("", ["--phrase", "HIDDEN-TEXT"])]:
            self.lookup(text, *args, reject=True)

    def test_link_entries_do_not_yield_metadata(self):
        private = self.root / "outside.txt"
        private.write_bytes(NEW)
        (self.agent / "alias.py").hardlink_to(private)
        oid = self.git(self.agent, "hash-object", "-w", str(private))
        self.git(self.agent, "update-index", "--add", "--cacheinfo", "120000," + oid + ",redirect.py")
        for client in (CODEX, CLAUDE):
            result = self.lookup("Resume upload", "--phrase", client=client)
            self.assertEqual(result["status"], "incomplete")
            self.assertFalse(result["matches"])
            self.assertEqual(result["skipped"]["unavailable or excluded file"], 2)

    def test_unrelated_repo_ignored_and_filter_not_run(self):
        other = self.root / "unrelated"
        (other / NAME).parent.mkdir(parents=True)
        self.git(other, "init", "-qb", "main")
        self.commit(other, NEW)
        self.assertEqual(self.lookup("Resume upload", "--phrase")["status"], "none")
        self.git(self.agent, "config", "filter.demo.clean", "touch should-not-exist")
        (self.agent / ".gitattributes").write_text("*.py filter=demo\n")
        (self.agent / NAME).write_bytes(NEW)
        self.assertEqual(self.lookup("Resume upload", "--phrase")["status"], "incomplete")

    def test_same_code_both_clients(self):
        for name in ("locate.py", "auto.py"):
            self.assertEqual(CODEX.with_name(name).read_bytes(), CLAUDE.with_name(name).read_bytes())

    def test_subject_is_only_a_lead(self):
        commit = self.commit(self.agent, NEW, subject="HIDDEN-TEXT continue interrupted transfer")
        self.commit(self.agent, NEW.replace(b"blue", b"green"))
        result = self.lookup("interrupted transfer", "--phrase")
        self.assertEqual(result["status"], "found")
        self.assertIn("subject only", result["summary"])
        self.assertNotIn("interrupted transfer", result["summary"])
        self.assertEqual(result["matches"][0]["commit"], commit)
        self.assertEqual(result["matches"][0]["basis"], "subject")

    def test_staged_and_working_edits_at_home(self):
        self.commit(self.agent, NEW)
        path = self.home / NAME
        path.write_bytes(OLD.replace(b"Try again", b"My label"))
        self.git(self.home, "add", "--", NAME)
        path.write_bytes(OLD.replace(b"Try again", b"My working label"))
        result = self.lookup("Resume upload", "--phrase")
        self.assertEqual(result["status"], "found")
        self.assertNotIn("clean", result["summary"].lower())
        self.assertIn("index", result["summary"])

    def test_hidden_branch_and_missing_worktree(self):
        self.git(self.agent, "branch", "-m", "sk-fakeprivate123456")
        self.commit(self.agent, NEW)
        result = self.lookup("Resume upload", "--phrase")
        self.assertEqual(result["status"], "incomplete")
        self.assertFalse(result["matches"])
        self.agent.rename(self.root / "moved")
        result = self.lookup(NAME, "--file")
        self.assertEqual(result["status"], "incomplete")
        self.assertFalse(result["matches"])

    def test_many_clean_worktrees_and_detached_match(self):
        for n in range(7):
            self.add_tree(self.root / f"other tree {n}", f"other/{n}")
        self.git(self.agent, "switch", "--detach")
        wanted = self.commit(self.agent, NEW.replace(b"Resume upload", b"Retry [v2].*"))
        result = self.lookup("[v2].*", "--phrase", client=CLAUDE)
        self.assertEqual(result["status"], "found")
        self.assertEqual(result["other_worktrees"], 8)
        self.assertEqual(result["matches"][0]["commit"], wanted)
        self.assertIn("(detached)", result["summary"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
