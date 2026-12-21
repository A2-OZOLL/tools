"""Find My Edit discovery checks. Run directly with Python 3.10+ and Git."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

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


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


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

    def close(self, folder):
        self.git(self.home, "worktree", "remove", str(folder))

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

    def test_closed_shallow_ranges_and_pending_on_unverified_tree(self):
        self.clone(split=True)
        self.gallery()
        self.close(self.agent)
        (self.other / NAME).write_bytes(NEW)
        mixed = self.lookup("Resume upload", "--phrase")
        self.assertEqual(mixed["status"], "incomplete")
        self.assertIn("Multiple matches", mixed["summary"])
        self.assertEqual({m["layer"] for m in mixed["matches"]}, {"committed", "unstaged"})
        (self.other / NAME).write_bytes(OLD)
        self.close(self.other)
        for client in (CODEX, CLAUDE):
            result = self.lookup("Resume upload", "--phrase", client=client)
            self.assertEqual(result["status"], "incomplete")
            self.assertEqual(result["skipped"]["unverified shallow range"], 1)
            hit, = result["matches"]
            self.assertEqual(hit["commit"], self.feature_tip)
            self.assertIsNone(hit["locations"][0]["tree"])
            self.assertNotIn(self.cut, json.dumps(result))
        self.assertFalse(self.lookup("Inherited label", "--phrase")["matches"])
        auto = self.lookup("")
        self.assertTrue(auto["shallow"])
        self.assertIn("unverified shallow range", " ".join(auto["incomplete"]))
        self.assertNotIn(self.cut, json.dumps(auto))
        self.assertIn(self.feature_tip, [r.get("commit") for r in auto["candidates"]])
        self.git(self.home, "branch", "-D", "side")
        complete = self.lookup("README.md", "--file")
        self.assertEqual(complete["status"], "found")
        self.assertEqual(complete["matches"][0]["commit"], self.feature_tip)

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

    def test_folder_closed_but_branch_survives(self):
        source = self.commit(self.agent, NEW, subject="HIDDEN-TEXT")
        latest = self.commit(self.agent, NEW.replace(b"blue", b"green"))
        tip = self.commit(self.agent, b"note\n", "note.md")
        (self.home / NAME).write_bytes(OLD.replace(b"blue", b"red"))
        self.git(self.home, "add", "--", NAME)
        (self.home / NAME).write_bytes(OLD.replace(b"blue", b"white"))
        opened = self.lookup("Resume upload", "--phrase")
        self.assertEqual(opened["matches"][0]["locations"][0]["tree"], 2)
        self.assertEqual(opened["branch_tips_checked"], 0)
        self.close(self.agent)
        self.git(self.home, "pack-refs", "--all")
        for client in (CODEX, CLAUDE):
            for mode, text, expected in (("--phrase", "Resume upload", source),
                                         ("--file", "Retry button.py", latest),
                                         ("--file", NAME.replace("/", "\\"), latest)):
                result = self.lookup(text, mode, client=client)
                self.assertEqual(result["status"], "found")
                self.assertIn("no checkout", result["summary"])
                self.assertNotIn("tree ", result["summary"])
                self.assertEqual(result["other_worktrees"], 0)
                row, = result["matches"]
                place, = row["locations"]
                self.assertEqual((row["layer"], row["path"], row["commit"]), ("committed", NAME, expected))
                self.assertEqual((place["branch"], place["tree"], place["tip"]), ("chat/retry", None, tip))
                self.assertEqual(row.get("line"), 1 if mode == "--phrase" else None)
            discovery = self.lookup("", client=client)
            self.assertFalse(discovery["incomplete"])
            self.assertNotIn("competing_paths", discovery)
            self.assertEqual({r["path"]:r["commit"] for r in discovery["candidates"]},
                             {NAME:latest, "note.md":tip})
            for row in discovery["candidates"]:
                self.assertEqual((row["branch"], row["source"], row["layer"]), ("chat/retry", tip, "committed"))
                self.assertEqual((row["status"], row["tree"], row["recoverable"]), ("review", None, False))
                self.assertIn("No checkout", row["reason"])
                self.assertNotIn("result_sha256", row)
            exact = self.lookup("", "--branch", "chat/retry", "--path", NAME, client=client)
            self.assertEqual([r["commit"] for r in exact["candidates"]], [latest])
            self.assertFalse(self.lookup("", "--branch", "missing", client=client)["candidates"])
            self.lookup("", "--recover", "--branch", "chat/retry", client=client, reject=True)
            self.lookup("Retry button.py", "--file", "--recover", client=client, reject=True)

    def test_automatic_competition_groups_aliases_and_keeps_active_edits(self):
        original = self.commit(self.agent, NEW)
        self.git(self.home, "branch", "alias", original)
        self.git(self.home, "branch", "saved", original)
        tip = self.commit(self.agent, b"mode\n", "note.md")
        self.close(self.agent)
        self.add_tree(self.agent, "second")
        competing = self.commit(self.agent, NEW.replace(b"blue", b"yellow"))
        (self.agent / "draft.py").write_bytes(b"untracked draft\n")
        for client in (CODEX, CLAUDE):
            result = self.lookup("", client=client)
            self.assertEqual(result["competing_paths"], [NAME])
            self.assertFalse(result["incomplete"])
            self.assertEqual(len(result["candidates"]), 4)
            by_commit = {r.get("commit"):r for r in result["candidates"]}
            self.assertEqual(set(by_commit), {original, competing, tip, None})
            self.assertEqual(by_commit[None]["layer"], "pending")
            self.assertEqual(by_commit[None]["status"], "ready")
            self.assertEqual(by_commit[competing]["branch"], "second")
            self.assertEqual({(p["branch"],p["tip"]) for p in by_commit[original]["locations"]},
                             {("alias",original), ("saved",original), ("chat/retry",tip)})
            filtered = self.lookup("", "--branch", "saved", client=client)
            one, = filtered["candidates"]
            self.assertEqual(one["locations"], [{"branch":"saved", "tree":None, "tip":original}])
            self.assertNotIn("competing_paths", filtered)
        (self.agent / "draft.py").unlink()
        self.close(self.agent)
        result = self.lookup("")
        self.assertEqual(result["competing_paths"], [NAME])
        self.assertEqual(len(result["candidates"]), 3)
        self.assertTrue(all(not r["recoverable"] for r in result["candidates"]))
        self.lookup("", "--recover", reject=True)

    def test_automatic_skips_reverts_and_versions_already_at_home(self):
        self.commit(self.agent, NEW)
        self.commit(self.agent, OLD)
        self.close(self.agent)
        self.assertEqual(self.lookup("")["candidates"], [])
        self.add_tree(self.agent, "saved")
        self.commit(self.agent, NEW)
        self.close(self.agent)
        (self.home / NAME).write_bytes(NEW)
        self.assertEqual(self.lookup("")["candidates"], [])
        self.git(self.home, "add", "--", NAME)
        (self.home / NAME).write_bytes(OLD)
        self.assertEqual(self.lookup("")["candidates"], [])
        self.git(self.home, "commit", "-qm", "Independent local change")
        self.assertEqual(self.lookup("")["candidates"], [])

    def test_automatic_without_checkout_never_merges_or_opens_a_source(self):
        self.commit(self.agent, NEW)
        self.close(self.agent)
        (self.home / NAME).write_bytes(OLD.replace(b"blue",b"gray"))
        locator, auto = load(CODEX.with_name("locate.py")), load(CODEX)
        original = auto.f.read_local
        def only_home(root, path):
            self.assertEqual(root, self.home)
            return original(root, path)
        before = snapshot(self.root)
        with patch.object(auto, "preview", side_effect=AssertionError("preview")), \
             patch.object(auto, "combine", side_effect=AssertionError("merge")), \
             patch.object(auto.f, "read_local", side_effect=only_home):
            result = locator.discover(auto, self.home)
        self.assertEqual(snapshot(self.root), before)
        row, = result["candidates"]
        self.assertIsNone(row["tree"])
        self.assertFalse(row["recoverable"])

    def test_missing_registered_checkout_commit_only_and_preserve_numbering(self):
        source = self.commit(self.agent, NEW)
        latest = self.commit(self.agent, NEW.replace(b"blue", b"green"))
        tip = self.commit(self.agent, b"other\n", "other.md")
        (self.agent / NAME).write_bytes(NEW + b"# unique draft\n")
        self.git(self.agent, "add", "--", NAME)
        (self.agent / "extra.py").write_bytes(b"unique draft\n")
        live = self.root / "z remaining"
        self.add_tree(live, "live")
        (live / "open.py").write_bytes(b"open work\n")
        self.agent.rename(self.root / "elsewhere")
        listing = self.git(self.home, "worktree", "list", "--porcelain", "-z")
        self.assertIn("\0prunable ", listing)
        self.assertFalse(self.agent.exists())
        for client in (CODEX, CLAUDE):
            for mode, hint, expected in (("--phrase", "Resume upload", source), ("--file", NAME, latest)):
                report = self.lookup(hint, mode, client=client)
                self.assertEqual(report["status"], "incomplete")
                self.assertIn("pending edits are unknown", report["summary"])
                self.assertEqual(report["skipped"], {"missing checkout": 1})
                hit, = report["matches"]
                place, = hit["locations"]
                self.assertEqual((hit["layer"], hit["commit"], hit["path"]), ("committed", expected, NAME))
                self.assertEqual((place["tree"], place["branch"], place["tip"]), (None, "chat/retry", tip))
                self.assertEqual(hit.get("line"), 1 if mode == "--phrase" else None)
        self.assertFalse(self.lookup("unique draft", "--phrase")["matches"])
        for client in (CODEX, CLAUDE):
            auto = self.lookup("", client=client)
            self.assertIn("missing checkout", " ".join(auto["incomplete"]))
            self.assertIn("unknown", " ".join(auto["incomplete"]))
            candidates = {r["path"]: r for r in auto["candidates"]}
            self.assertEqual(set(candidates), {NAME, "other.md", "open.py"})
            self.assertEqual(candidates[NAME]["commit"], latest)
            self.assertIsNone(candidates[NAME]["tree"])
            self.assertFalse(candidates[NAME]["recoverable"])
            self.assertEqual(candidates["open.py"]["layer"], "pending")
            self.lookup("", "--branch", "chat/retry", "--recover", client=client, reject=True)
        other, = self.lookup("open.py", "--file")["matches"]
        self.assertEqual((other["layer"], other["locations"][0]["tree"]), ("untracked", 3))
        self.assertEqual(self.git(self.home, "worktree", "list", "--porcelain", "-z"), listing)

    def test_missing_locked_or_detached_registration_stays_excluded(self):
        self.commit(self.agent, NEW)
        self.git(self.home, "worktree", "lock", "--reason", "HIDDEN-TEXT", str(self.agent))
        self.git(self.home, "worktree", "add", "-q", "--detach", str(self.root/"offline"), "HEAD")
        self.commit(self.root/"offline", NEW + b"# detached\n")
        self.agent.rename(self.root/"locked copy")
        (self.root/"offline").rename(self.root/"detached copy")
        report = self.lookup("Resume upload", "--phrase")
        self.assertEqual(report["status"], "incomplete")
        self.assertFalse(report["matches"])
        self.assertEqual(report["branch_tips_checked"], 0)

    def test_recreated_directory_or_missing_parent_is_not_a_missing_leaf(self):
        self.commit(self.agent, NEW)
        self.agent.rename(self.root/"original")
        self.agent.mkdir()
        (self.agent / "replacement.py").write_bytes(NEW)
        parent = self.root / "nested"
        parent.mkdir()
        self.add_tree(parent/"peer", "nested")
        self.commit(parent/"peer", NEW + b"# nested\n")
        parent.rename(self.root/"renamed")
        report = self.lookup("Resume upload", "--phrase")
        self.assertEqual(report["status"], "incomplete")
        self.assertFalse(report["matches"])
        self.assertEqual(report["branch_tips_checked"], 0)

    def test_prunable_under_redirected_parent_stays_excluded(self):
        folder = self.root / "nested"
        folder.mkdir()
        self.add_tree(folder/"checkout", "nested")
        self.commit(folder/"checkout", NEW)
        folder.rename(self.root / "moved")
        empty = self.root/"empty"
        empty.mkdir()
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(empty), str(folder))
        else:
            folder.symlink_to(empty, target_is_directory=True)
        try:
            self.assertIn("prunable ", self.git(self.home, "worktree", "list", "--porcelain"))
            discovery = self.lookup("")
            self.assertTrue(discovery["incomplete"])
            self.assertFalse(discovery["candidates"])
            report = self.lookup("Resume upload", "--phrase")
            self.assertEqual(report["status"], "incomplete")
            self.assertFalse(report["matches"])
            self.assertEqual(report["branch_tips_checked"], 0)
        finally:
            folder.rmdir() if os.name == "nt" else folder.unlink()

    def test_changed_registration_invalidates_a_missing_checkout_match(self):
        self.commit(self.agent, NEW)
        moved = self.root / "temporarily away"
        self.agent.rename(moved)
        locator, auto = load(CODEX.with_name("locate.py")), load(CODEX)
        paths = locator.committed_paths
        def restore(*args):
            # Same branch, tip and registered path. Only the prune flag changes.
            moved.rename(self.agent)
            return paths(*args)
        with patch.object(locator, "committed_paths", side_effect=restore):
            with self.assertRaisesRegex(auto.f.Stop, "Worktree changed"):
                locator.lookup(auto, self.home, True, b"Resume upload")

    def test_shared_commit_aliases_and_distinct_edits(self):
        origin = self.commit(self.agent, NEW)
        self.git(self.home, "branch", "saved", origin)
        self.git(self.home, "branch", "alias", origin)
        second = self.commit(self.agent, b"# header\n" + NEW)
        self.close(self.agent)
        result = self.lookup("Resume upload", "--phrase")
        self.assertEqual((result["status"], result["branch_tips_checked"], result["paths_checked"]),
                         ("found", 2, 2))
        hit, = result["matches"]
        self.assertNotIn("line", hit)
        self.assertEqual(hit["commit"], origin)
        self.assertEqual({(r["branch"], r["tip"], r["line"]) for r in hit["locations"]},
                         {("alias", origin, 1), ("saved", origin, 1), ("chat/retry", second, 2)})
        self.add_tree(self.agent, "another")
        other = self.commit(self.agent, NEW.replace(b"blue", b"yellow"))
        self.close(self.agent)
        result = self.lookup("Resume upload", "--phrase", client=CLAUDE)
        self.assertEqual(result["status"], "ambiguous")
        self.assertEqual({h["commit"] for h in result["matches"]}, {origin, other})
        self.assertIn("Multiple matches", result["summary"])

    def test_closed_and_open_at_same_tip_keep_pending_separate(self):
        source = self.commit(self.agent, NEW)
        self.git(self.home, "branch", "closed", source)
        (self.agent / NAME).write_bytes(NEW.replace(b"blue", b"green"))
        self.git(self.agent, "add", "--", NAME)
        (self.agent / NAME).write_bytes(NEW.replace(b"blue", b"red"))
        (self.agent / "extra.py").write_bytes(NEW)
        report = self.lookup("Retry button.py", "--file")
        self.assertEqual(report["status"], "ambiguous")
        layers = {h["layer"]: [r["tree"] for r in h["locations"]] for h in report["matches"]}
        self.assertEqual(layers, {"committed": [2, None], "staged": [2], "unstaged": [2]})
        extra, = self.lookup("extra.py", "--file")["matches"]
        self.assertEqual((extra["layer"], extra["locations"][0]["tree"]), ("untracked", 2))

    def test_no_merged_remote_stash_tag_or_deleted_branch(self):
        old = self.commit(self.agent, NEW)
        self.git(self.home, "merge", "--ff-only", "chat/retry")
        self.close(self.agent)
        self.commit(self.home, OLD)
        self.add_tree(self.agent, "gone")
        deleted = self.commit(self.agent, NEW + b"# elsewhere\n")
        self.close(self.agent)
        for ref in ("refs/stash", "refs/remotes/origin/saved", "refs/tags/sample"):
            self.git(self.home, "update-ref", ref, deleted)
        self.git(self.home, "branch", "-D", "gone")
        discovery = self.lookup("")
        self.assertFalse(discovery["incomplete"])
        self.assertFalse(discovery["candidates"])
        for mode, text in (("--phrase", "Resume upload"), ("--file", NAME)):
            result = self.lookup(text, mode)
            self.assertEqual((result["status"], result["matches"]), ("none", []))
            for sha in (old, deleted):
                self.assertNotIn(sha, json.dumps(result))

    def test_ref_moved_during_scan_is_not_reported(self):
        self.commit(self.agent, NEW)
        self.close(self.agent)
        locator, auto = load(CODEX.with_name("locate.py")), load(CODEX)
        paths = locator.committed_paths
        def move(*args):
            # Simulate another process moving the branch after discovery.
            self.git(self.home, "update-ref", "refs/heads/chat/retry", "HEAD")
            return paths(*args)
        with patch.object(locator, "committed_paths", side_effect=move):
            with self.assertRaisesRegex(auto.f.Stop, "branches changed"):
                locator.lookup(auto, self.home, True, b"Resume upload")
        self.assertEqual(self.lookup("Resume upload", "--phrase")["status"], "none")

    def test_unsafe_and_indirect_refs_sensitive_paths_and_git_links(self):
        self.commit(self.agent, NEW)
        self.close(self.agent)
        self.git(self.home, "branch", "-m", "chat/retry", "sk-fakeprivate123456")
        self.git(self.home, "update-ref", "refs/remotes/origin/test", "sk-fakeprivate123456")
        self.git(self.home, "symbolic-ref", "refs/heads/alias", "refs/remotes/origin/test")
        self.add_tree(self.agent, "excluded")
        self.commit(self.agent, NEW, ".env.local")
        self.commit(self.agent, NEW + b'api_key = "synthetic-value"\n', "config.py")
        # Match the Git link blob on disk without creating an OS symlink.
        self.git(self.agent, "config", "core.symlinks", "false")
        (self.agent / "redirect.py").write_bytes(NEW)
        sha = self.git(self.agent, "hash-object", "-w", str(self.agent / ".env.local"))
        self.git(self.agent, "update-index", "--add", "--cacheinfo", "120000," + sha + ",redirect.py")
        self.git(self.agent, "commit", "-qm", "link")
        self.close(self.agent)
        result = self.lookup("Resume upload", "--phrase")
        self.assertEqual(result["status"], "incomplete")
        self.assertFalse(result["matches"])
        self.assertEqual(result["skipped"]["excluded local reference"], 2)
        self.assertEqual(result["skipped"]["excluded path"], 1)
        self.assertEqual(result["skipped"]["unavailable or excluded file"], 2)
        for value in ("alias", "config.py", ".env", "redirect.py"):
            self.assertNotIn(value, json.dumps(result))
        discovery = self.lookup("")
        self.assertTrue(discovery["incomplete"])
        self.assertFalse(discovery["candidates"])
        for value in ("alias", "config.py", ".env", "redirect.py"):
            self.assertNotIn(value, json.dumps(discovery))

    def test_limits_preserve_open_work_and_flag_unknown_branches(self):
        self.commit(self.agent, NEW)
        self.git(self.home, "branch", "alias", "chat/retry")
        (self.agent / "draft.py").write_bytes(NEW)
        locator, auto = load(CODEX.with_name("locate.py")), load(CODEX)
        for limit in ("MAX_REFS", "MAX_BRANCH_TIPS", "MAX_PATHS"):
            with patch.object(locator, limit, 0 if limit != "MAX_PATHS" else 1):
                result = locator.lookup(auto, self.home, True, b"Resume upload")
                self.assertEqual(result["status"], "incomplete")
                self.assertIn("limit", result["skipped"])
                self.assertIn("untracked", {m["layer"] for m in result["matches"]})
                discovery = locator.discover(auto, self.home)
                self.assertIn("limit", " ".join(discovery["incomplete"]))
                self.assertIn("draft.py", [r["path"] for r in discovery["candidates"]])

    def test_missing_tip_does_not_hide_good_branch_or_leak_ref(self):
        self.commit(self.agent, NEW)
        self.close(self.agent)
        self.add_tree(self.agent, "missing")
        self.commit(self.agent, b"elsewhere\n", "lost.py")
        oid = self.git(self.agent, "rev-parse", "HEAD")
        self.close(self.agent)
        (self.home / ".git/objects" / oid[:2] / oid[2:]).rename(self.root / "missing-object")
        result = self.lookup("Resume upload", "--phrase")
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(result["skipped"]["unavailable branch tip"], 1)
        self.assertEqual(result["matches"][0]["locations"][0]["branch"], "chat/retry")
        self.assertNotIn(oid[:12], json.dumps(result))

    def test_only_full_local_commit_ids_can_reach_git(self):
        source = self.commit(self.agent, NEW)
        self.close(self.agent)
        locator, auto = load(CODEX.with_name("locate.py")), load(CODEX)
        refs, _ = locator.local_refs(auto.f, self.home)
        sha = self.git(self.home, "rev-parse", "chat/retry").encode()
        refs += [b"refs/heads/test\0" + invalid + b"\0" for invalid in
                 (sha[:12], sha+b"f", b"0"*len(sha), b"--help", b"HEAD", b"$(touch HIDDEN-TEXT)")]
        refs += [b"refs/remotes/origin/not-local\0"+sha+b"\0",
                 b"refs/heads/unsafe;HIDDEN-TEXT\0"+sha+b"\0"]
        before = snapshot(self.root)
        with patch.object(locator, "local_refs", return_value=(refs, True)):
            result = locator.lookup(auto, self.home, True, b"Resume upload")
        self.assertEqual(before, snapshot(self.root))
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(result["branch_tips_checked"], 1)
        self.assertEqual(result["skipped"]["excluded local reference"], 8)
        self.assertEqual(result["skipped"]["local reference warning"], 1)
        self.assertEqual(result["matches"][0]["commit"], source)
        self.assertNotIn("HIDDEN-TEXT", json.dumps(result))

    def test_branch_has_no_checkout_filters_or_text_conversion(self):
        source = self.commit(self.agent, NEW)
        self.close(self.agent)
        (self.home / "ignore.list").write_text(self.git(self.home, "rev-parse", source) + "\n", encoding="ascii")
        self.git(self.home, "config", "blame.ignoreRevsFile", "ignore.list")
        (self.home / ".gitattributes").write_bytes(b"*.py filter=test diff=test\n")
        for key in ("filter.test.clean", "filter.test.process", "diff.test.textconv",
                    "diff.test.command", "core.fsmonitor"):
            self.git(self.home, "config", key, "touch HIDDEN-TEXT")
        result = self.lookup("Resume upload", "--phrase")
        self.assertEqual(result["status"], "found")
        self.assertEqual(result["matches"][0]["commit"], source)
        self.assertFalse(self.lookup("$(touch HIDDEN-TEXT)", "--phrase")["matches"])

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
