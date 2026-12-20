"""Self-contained Git fixture. Run from the unzipped folder with Python 3.10+."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
TOOL = HERE / "find_my_edit.py"
GIT = shutil.which("git.exe" if os.name == "nt" else "git")
FILE = "client code/widget demo.py"
HOME_FILE = "ui layout/Score board.py"
BASE = b"".join(f"row_{n} = {n}\n".encode() for n in range(20))
AGENT = BASE.replace(b"row_10 = 10", b"row_10 = 42")
ENV = {k:v for k,v in os.environ.items() if not k.upper().startswith(("GIT_", "SSH_"))}
ENV.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0",
           GIT_ALLOW_PROTOCOL="", PYTHONIOENCODING="utf-8", GIT_CEILING_DIRECTORIES=str(HERE))


def git(cwd, *args, data=None):
    cmd = [GIT, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
           "-c", "core.hooksPath=" + os.devnull, "-c", "core.autocrlf=false", *args]
    return subprocess.run(cmd, cwd=cwd, env=ENV, input=data, capture_output=True,
                          timeout=20, check=True).stdout


def snap(base):
    return {p.relative_to(base): (hashlib.sha256(p.read_bytes()).digest(), p.stat().st_mtime_ns)
            for p in base.rglob("*") if p.is_file() and not p.is_symlink()}


class Fixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(dir=HERE, prefix="two trees ")
        cls.addClassCleanup(cls.temp.cleanup)
        cls.base = Path(cls.temp.name)
        cls.main = cls.base / "original project"
        cls.second = cls.base / "agent changes"
        cls.main.mkdir()
        git(cls.main, "init", "-b", "main")
        (cls.main / FILE).parent.mkdir()
        (cls.main / FILE).write_bytes(b"base\n")
        (cls.main / HOME_FILE).parent.mkdir()
        (cls.main / HOME_FILE).write_bytes(BASE)
        (cls.main / ".gitignore").write_bytes(b"ignored.txt\n")
        git(cls.main, "add", ".")
        git(cls.main, "commit", "-m", "base")
        git(cls.main, "worktree", "add", "-b", "agent/demo", str(cls.second))
        (cls.second / HOME_FILE).write_bytes(AGENT)
        (cls.second / FILE).write_bytes(b"committed\n")
        git(cls.second, "commit", "-m", "edit", "--", FILE)
        cls.last = git(cls.second, "rev-parse", "HEAD").decode().strip()[:12]
        (cls.second / "unrelated.md").write_bytes(b"later commit\n")
        git(cls.second, "add", "unrelated.md")
        git(cls.second, "commit", "-m", "later")
        (cls.second / FILE).write_bytes(b"staged\n")
        git(cls.second, "add", FILE)
        (cls.second / FILE).write_bytes(b"work in progress")
        (cls.main / "widget demo.py").write_bytes(b"third candidate\n")
        (cls.second / "ignored.txt").write_bytes(b"ignored")
        (cls.second / ".env.local").write_bytes(b"restricted")
        (cls.second / "notes.py").write_bytes(b"api_key = 'synthetic-example'\n")
        (cls.second / "picture.bin").write_bytes(b"\x00xyz")
        (cls.second / "brand new.py").write_bytes(b"created\n")
        (cls.second / "removed.md").write_bytes(b"remove me\n")
        git(cls.second, "add", "removed.md")
        (cls.second / "removed.md").unlink()

    def run_tool(self, *args, ok=True, paste=""):
        before = snap(self.main), snap(self.second)
        p = subprocess.run([sys.executable, "-I", "-B", str(TOOL), "--repo", str(self.main), *args],
                           env=ENV, cwd=self.base, capture_output=True, timeout=25, input=paste.encode())
        self.assertEqual(before, (snap(self.main), snap(self.second)), "A worktree or its Git data changed")
        text = (p.stdout + p.stderr).decode()
        self.assertNotIn("Traceback", text)
        self.assertEqual(p.returncode == 0, ok, text)
        return text

    def select(self, name, label):
        result = self.run_tool(name)
        ids = re.findall(r"    " + label + r" [^\n]*?\[([0-9a-f]{16})\]", result)
        self.assertEqual(len(ids), 1, result)
        return ids[0]

    def test_duplicate_names_and_true_branch(self):
        text = self.run_tool("widget demo.py")
        self.assertIn(str(self.main) + "  |  main", text)
        self.assertIn(str(self.second) + "  |  agent/demo", text)
        self.assertEqual(text.count("widget demo.py"), 3)
        self.assertIn("untracked added", text)
        self.assertIn("committed modified " + self.last, text)
        self.assertIn("staged modified", text)
        self.assertIn("unstaged modified", text)
        self.assertIn("clean content", text)
        self.assertEqual(len(set(re.findall(r"\[([a-f0-9]{16})\]",text))),6)

    def test_direct_paste_is_data(self):
        text = self.run_tool(paste=FILE+"\n")
        self.assertIn("combined modified", text)
        self.run_tool(paste="widget demo.py; echo ignored > sentinel\n", ok=False)
        self.assertFalse((self.base / "sentinel").exists())

    def test_pasted_link_points_to_clean_copy(self):
        pasted = (self.main / FILE).as_posix().replace(" ", "%20")
        for value in [f"[file](<{pasted}#L10>)", str(self.main / FILE)+":12:3", FILE]:
            text = self.run_tool(value)
            self.assertEqual(text.count("widget demo.py"), 2)
            self.assertIn("agent/demo", text)
            if value != FILE:
                self.assertIn("main  (pasted location)", text)

    def test_each_export_applies_to_its_own_base(self):
        for label, name, old, new in [
            ("committed modified",FILE,b"base\n",b"committed\n"),
            ("staged",FILE,b"committed\n",b"staged\n"),
            ("unstaged",FILE,b"staged\n",b"work in progress"),
            ("combined",FILE,b"committed\n",b"work in progress"),
            ("untracked","widget demo.py",None,b"third candidate\n"),
            ("unstaged","removed.md",b"remove me\n",None),
        ]:
            with self.subTest(label=label, name=name):
                key = self.select(name,label)
                with tempfile.TemporaryDirectory(dir=self.base) as tmp:
                    patch = Path(tmp) / "saved edit.patch"
                    self.run_tool(name,"--export",key,"--out",str(patch),"--reviewed")
                    target = Path(tmp) / name
                    target.parent.mkdir(exist_ok=True)
                    if old is not None:
                        target.write_bytes(old)
                    git(tmp, "apply", "--check", "-", data=patch.read_bytes())
                    git(tmp, "apply", "-", data=patch.read_bytes())
                    self.assertEqual(target.read_bytes() if target.exists() else None, new)

    def test_export_guardrails(self):
        key = self.select(FILE,"unstaged")
        out = self.base / "exists.patch"
        out.write_bytes(b"keep")
        args = [FILE,"--export",key,"--out"]
        self.run_tool(*args,str(out),"--reviewed",ok=False)
        self.assertEqual(out.read_bytes(),b"keep")
        self.run_tool(*args,str(self.second / "bad.patch"),"--reviewed",ok=False)
        self.run_tool(*args,"wrong.txt","--reviewed",ok=False)
        self.run_tool(*args,"no-review.patch",ok=False)
        current = self.second / FILE
        original = current.read_bytes()
        try:
            current.write_bytes(b"later edits")
            self.run_tool(*args,"stale.patch","--reviewed",ok=False)
        finally:
            current.write_bytes(original)
        for name in ["wrong.txt","no-review.patch","stale.patch"]:
            self.assertFalse((self.base / name).exists())

    def test_private_binary_and_ignored(self):
        for name in [".env.local","ignored.txt","../outside","thing; echo unsafe > sentinel","$(touch sentinel)"]:
            self.run_tool(name,ok=False)
        self.assertFalse((self.base / "sentinel").exists())
        for name in ["notes.py","picture.bin"]:
            result = self.run_tool(name)
            self.assertIn("no export", result)
            self.assertNotIn("synthetic-example", result)
            self.assertNotRegex(result,r"\[[0-9a-f]{16}\]")

    def test_hardlink_refused(self):
        original = self.base / "outside.txt"
        original.write_bytes(b"never read")
        os.link(original,self.second / "linked.txt")
        result = self.run_tool("linked.txt")
        self.assertIn("skipped",result)
        self.assertNotIn("never read",result)

    def test_home_checks_and_actual_preservation(self):
        key = self.select(HOME_FILE, "unstaged")
        target = self.main / HOME_FILE
        source = self.second / HOME_FILE
        def check(msg, ok=False):
            result = self.run_tool("--check", key, paste=str(target)+":11\n", ok=ok)
            self.assertIn(msg, result)
        try:
            check("CLEAN:", True)
            staged = BASE.replace(b"row_0 = 0", b"row_0 = 90")
            target.write_bytes(staged)
            git(self.main, "add", HOME_FILE)
            user = staged.replace(b"row_19 = 19", b"row_19 = 91")
            target.write_bytes(user)
            check("CLEAN:", True)
            patch = self.base / "verified.patch"
            self.run_tool(HOME_FILE,"--export",key,"--reviewed","--out",str(patch))
            with tempfile.TemporaryDirectory(dir=self.base) as tmp:
                copy = Path(tmp) / HOME_FILE
                copy.parent.mkdir()
                copy.write_bytes(user)
                git(tmp, "apply", "--check", "-", data=patch.read_bytes())
                git(tmp, "apply", "-", data=patch.read_bytes())
                self.assertEqual(copy.read_bytes(),user.replace(b"row_10 = 10",b"row_10 = 42"))
            target.write_bytes(user.replace(b"row_10 = 10", b"row_10 = 55"))
            check("COLLISION: working file")
            git(self.main, "add", HOME_FILE)
            target.write_bytes(BASE)
            check("COLLISION: staged edit")
            source.write_bytes(AGENT + b"newer\n")
            check("STALE:")
        finally:
            source.write_bytes(AGENT)
            target.write_bytes(BASE)
            git(self.main, "add", HOME_FILE)

    def test_wrong_base_even_when_a_hunk_might_fit(self):
        src = self.second / HOME_FILE
        try:
            divergent = BASE.replace(b"row_0 = 0", b"row_0 = 888")
            src.write_bytes(divergent)
            git(self.second, "add", HOME_FILE)
            src.write_bytes(divergent.replace(b"row_10 = 10", b"row_10 = 42"))
            key = self.select(HOME_FILE,"unstaged")
            self.assertIn("WRONG BASE:",self.run_tool(HOME_FILE,"--check",key,ok=False))
        finally:
            src.write_bytes(BASE)
            git(self.second, "add", HOME_FILE)
            src.write_bytes(AGENT)

    def test_new_file_and_user_collision(self):
        name = "brand new.py"
        text = self.run_tool(name,"--check","all")
        self.assertIn("CLEAN:",text)
        path = self.main / name
        try:
            path.write_bytes(b"local work\n")
            self.assertIn("COLLISION:",self.run_tool(name,"--check","all",ok=False))
        finally:
            path.unlink(missing_ok=True)

    def test_check_never_writes_or_interprets_shell_input(self):
        key = self.select(HOME_FILE,"unstaged")
        self.run_tool(HOME_FILE,"--check",key,"--out","forbidden.patch",ok=False)
        self.run_tool("--check",key,paste="x%3B echo injected > sentinel\n",ok=False)
        self.run_tool("--check",key,paste="%2e%2e/outside\n",ok=False)
        self.run_tool("--check",key,paste="file://host/shared/path\n",ok=False)
        self.assertFalse((self.base / "sentinel").exists())
        self.assertFalse((self.base / "forbidden.patch").exists())

    def test_symlink_or_junction_home_ancestor(self):
        name = "redirect/demo.py"
        src = self.second / name
        src.parent.mkdir()
        src.write_bytes(b"agent sample\n")
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "demo.py").write_bytes(b"external marker\n")
        link = self.main / "redirect"
        try:
            if os.name == "nt":
                import _winapi
                _winapi.CreateJunction(str(outside), str(link))
            else:
                link.symlink_to(outside, target_is_directory=True)
            result = self.run_tool(name,"--check","all",ok=False)
            self.assertIn("Link or junction refused", result)
            self.assertNotIn("external marker",result)
        finally:
            if os.name == "nt":
                os.rmdir(link)
            else:
                link.unlink()

    def test_git_symlink_mode(self):
        oid = git(self.main,"hash-object","-w","--stdin",data=b"../../elsewhere").decode().strip()
        git(self.main,"update-index","--add","--cacheinfo",f"120000,{oid},pointer.py")
        (self.second / "pointer.py").write_bytes(b"should not be added\n")
        result = self.run_tool("pointer.py","--check","all",ok=False)
        self.assertIn("link or submodule",result)
        self.assertNotIn("CLEAN:",result)


if __name__ == "__main__":
    unittest.main(verbosity=2)
