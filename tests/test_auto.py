"""Black-box tests with real Git worktrees, run in an isolated temporary directory."""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
import unittest

repo = Path(__file__).resolve().parent.parent
codex = repo / "codex/find-my-edit/skills/find-my-edit/auto.py"
claude = repo / "plugins/find-my-edit/skills/check/auto.py"
original = b"".join(("row %d\n" % i).encode() for i in range(30))
updated = original.replace(b"row 10\n", b"button restored\n")


class Rescue(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="edits ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.here = self.root / "main"
        self.there = self.root / "AI draft"
        self.here.mkdir()
        self.env = {k:v for k,v in os.environ.items() if not k.upper().startswith("GIT_")}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                        TMPDIR=str(self.root), TEMP=str(self.root), TMP=str(self.root))
        self.git(self.here, "init", "-b", "main")
        self.file = "ui/Retry button.lua"
        self.local = self.here/self.file
        self.remote = self.there/self.file
        self.local.parent.mkdir()
        self.local.write_bytes(original)
        self.commit(self.here)
        self.git(self.here,"worktree","add","-b","agent",str(self.there))

    def git(self,cwd,*args):
        return subprocess.check_output(["git","-c","user.name=Test","-c","user.email=offline@example.test",
                   "-c","core.autocrlf=false","-c","core.hooksPath="+os.devnull,*args],cwd=cwd,env=self.env,stderr=subprocess.PIPE)

    def commit(self,cwd):
        self.git(cwd,"add","-A")
        self.git(cwd,"commit","-qm","Edit")

    def launch(self,*opts,tool=codex,ok=True):
        p=subprocess.run([sys.executable,"-I","-B",str(tool),*opts],cwd=self.here/"ui",
                         env=self.env,capture_output=True,timeout=60)
        if not ok:
            self.assertNotEqual(p.returncode,0)
            return
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertNotIn(b"button restored",p.stdout)
        return json.loads(p.stdout)

    def test_one_request(self):
        self.remote.write_bytes(updated)
        self.commit(self.there)
        staged=original.replace(b"row 0\n",b"my staged change\n")
        self.local.write_bytes(staged)
        self.git(self.here,"add","--",self.file)
        working=staged.replace(b"row 25\n",b"my local change\n")
        self.local.write_bytes(working)
        for client in (codex,claude):
            result=self.launch("--recover",tool=client)
            self.assertEqual(result["candidates"][0]["layer"],"committed")
            self.assertEqual(Path(result["copy"]).read_bytes(),working.replace(b"row 10\n", b"button restored\n"))
            self.assertEqual(self.local.read_bytes(),working)
            self.assertEqual(self.git(self.here,"show",":"+self.file),staged)
            self.assertEqual(self.remote.read_bytes(),updated)

    def test_pending(self):
        self.remote.write_bytes(updated)
        result=self.launch("--recover")
        self.assertEqual(result['candidates'][0]["layer"],"pending")
        self.assertEqual(Path(result["copy"]).read_bytes(),updated)
        self.local.write_bytes(updated)
        self.assertFalse(self.launch()['candidates'])

    def test_overlap(self):
        self.remote.write_bytes(updated)
        self.local.write_bytes(original.replace(b"row 10\n",b"keep me\n"))
        self.assertEqual(self.launch()['candidates'][0]['status'],'review')
        self.launch("--recover",ok=False)
        self.assertEqual(list(self.root.glob("a2-recovered-*")),[])

    def test_staged_conflict(self):
        self.remote.write_bytes(updated)
        self.local.write_bytes(original.replace(b"row 10\n",b"staged\n"))
        self.git(self.here,'add','--',self.file)
        self.local.write_bytes(original)
        self.launch("--recover",ok=False)

    def test_ambiguous(self):
        self.remote.write_bytes(updated)
        (self.there/"new.py").write_text("print(123)")
        self.launch("--recover",ok=False)
        result=self.launch("--recover","--path","new.py","--branch","agent")
        self.assertEqual(Path(result["copy"]).read_text(),"print(123)")
        self.assertFalse((self.here/'new.py').exists())

    def test_secret(self):
        (self.there/'.env').write_text("blank")
        self.remote.write_bytes(b'api_key = "demo"\n')
        result=self.launch()
        self.assertTrue(result["incomplete"])
        self.assertNotIn(".env",json.dumps(result))
        self.launch("--recover",ok=False)
        self.launch("--path","../secret.txt",ok=False)

    def test_deleted_and_binary(self):
        self.remote.unlink()
        (self.there/"image.png").write_bytes(b"\0foo")
        self.assertEqual([x["status"] for x in self.launch()["candidates"]],["review","review"])

    def test_crlf(self):
        self.local.write_bytes(original.replace(b"\n",b"\r\n"))
        self.remote.write_bytes(updated)
        self.assertEqual(Path(self.launch("--recover")["copy"]).read_bytes(),updated.replace(b"\n",b"\r\n"))

    def test_disjoint_local_commit(self):
        self.remote.write_bytes(updated)
        self.commit(self.there)
        self.local.write_bytes(original + b"after\n")
        self.commit(self.here)
        self.assertEqual(Path(self.launch("--recover")["copy"]).read_bytes(),updated+b"after\n")

    def test_identical_clients(self):
        self.assertEqual(codex.read_bytes(),claude.read_bytes())


if __name__=="__main__":
    unittest.main()
