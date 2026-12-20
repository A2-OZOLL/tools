"""Find a path in one Git repository's linked worktrees. No shell or checkout."""
import argparse
import difflib
import hashlib
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
from urllib.parse import unquote

LIMIT = 512 * 1024
ENV = {k:v for k,v in os.environ.items() if not k.upper().startswith(("GIT_", "SSH_"))}
ENV.update(GIT_OPTIONAL_LOCKS="0", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
           GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="", GIT_NO_LAZY_FETCH="1",
           GIT_NO_REPLACE_OBJECTS="1", GIT_LITERAL_PATHSPECS="1")
GIT = shutil.which("git.exe" if os.name == "nt" else "git")
SENSITIVE = re.compile(
    r"(?i)(?:^|/)(?:\.env[^/]*|\.git(?:/|$)|\.aws|\.ssh|\.gnupg|\.netrc|\.npmrc|\.pypirc|"
    r"\.gitconfig|\.docker|\.kube|\.azure|\.config|\.gnupg|\.yarnrc|\.vault|\.htpasswd|"
    r"id_(?:rsa|dsa|ecdsa|ed25519)|[^/]*(?:credentials?|secrets?|password|private[-_]?key|tokens?|"
    r"keystore|auth\.json)|[^/]*\.(?:pem|key|p12|pfx|kdbx|jks|crt|der|sqlite3?|db|log|bak))(?=$|[./_-])")
RISK = re.compile(
    rb"(?i)-----BEGIN [^\n]*PRIVATE KEY|(?:password|passwd|secret|api[_-]?key|access[_-]?key|"
    rb"token|authorization|connectionstring|cookie|private[_-]?key|passphrase|client[_-]?id|"
    rb"database[_-]?url|session[_-]?id|pwd)[\w .-]*['\x22]?\s*[:=]|"
    rb"bearer\s+\S+|://[^\s/]*@|(?:gh[pousr]_|github_pat_|sk-|AKIA|ASIA|xox[baprs]-)[\w-]{8,}|"
    rb"[A-Za-z0-9_+/=-]{40,}|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")


class Stop(Exception):
    pass


def require(ok, reason):
    if not ok:
        raise Stop(reason)


def git(root, *args, status_only=False):
    env = ENV
    if args[0] == "check-ignore":
        env = ENV.copy()
        env.pop("GIT_LITERAL_PATHSPECS")
    p = subprocess.run([GIT, "--no-pager", "--no-optional-locks", "-c", "core.fsmonitor=false",
                        "-c", "core.hooksPath=" + os.devnull, "-c", "core.untrackedCache=false",
                        "-c", "maintenance.auto=false", *args], cwd=root, env=env,
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=25)
    if status_only:
        return p.returncode
    require(p.returncode == 0, "Git could not read this checkout or object")
    return p.stdout


def local(p):
    return not str(p).replace("\\", "/").startswith("//")


def worktrees(repo):
    require(local(repo), "Remote root refused")
    regular(repo)
    require((repo / ".git").exists(), "Use a local non-bare worktree root")
    trees = []
    for block in git(repo, "worktree", "list", "--porcelain", "-z").split(b"\0\0"):
        if not block:
            continue
        info = dict(field.partition(" ")[::2] for field in block.decode().split("\0"))
        if "bare" in info:
            continue
        path = Path(info["worktree"])
        require(local(path), "Remote worktree refused")
        branch = info.get("branch", "(detached)").removeprefix("refs/heads/")
        trees.append((path, branch, info.get("HEAD", "").strip("0") != ""))
    return trees


def common_dir(root):
    value = git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").decode().rstrip("\r\n")
    require(local(value), "Remote Git directory refused")
    return Path(value).resolve(strict=True)


def query_path(value, trees):
    s = value.strip()
    md = re.fullmatch(r"\[[^\]\n]*\]\((.+)\)", s)
    s = md[1] if md else s
    if len(s) >= 2 and s[0] + s[-1] in ("<>", "''", '""'):
        s = s[1:-1]
    s = unquote(s).replace("\\", "/")
    s = re.sub(r"(?:#L\d+(?:-L?\d+)?|:\d+(?::\d+)?)$", "", s)
    s = re.sub(r"^file://(?=/)", "", s)
    s = re.sub(r"^/(?=[A-Za-z]:/)", "", s).removeprefix("./")
    require(s and s.isprintable() and local(s) and not re.search(r'[;&|<>$!*?"#%\x60]', s),
            "Supply one plain filename, path or Markdown file link")
    require(not re.search(":", re.sub(r"^[A-Za-z]:/", "", s)) and
            not any(p in (".", "..") for p in s.split("/")), "Unsafe path")
    hint = None
    for root, _, _ in sorted(trees, key=lambda x: -len(str(x[0]))):
        prefix = root.as_posix().rstrip("/") + "/"
        if os.path.normcase(s).startswith(os.path.normcase(prefix)):
            hint, s = root, s[len(prefix):]
            break
    if not hint and (s.startswith("/") or re.match("^[A-Za-z]:/", s)):
        print("Unknown root. Showing filename matches only.", file=sys.stderr)
        s = s.rsplit("/", 1)[-1]
    require(s and not SENSITIVE.search(s), "Sensitive or empty path refused")
    return os.path.normcase(s), hint


def matches(root, needle, born):
    found = {}
    def add(path, version, record):
        name = path.decode("utf-8", "surrogateescape")
        if not name.isprintable() or SENSITIVE.search(name):
            return
        match = name if os.path.sep in needle else name.rsplit("/", 1)[-1]
        if os.path.normcase(match) == needle:
            found.setdefault(name, {})[version] = record

    sources = [("index", ("ls-files", "-t", "--stage", "-z"))]
    if born:
        sources.append(("head", ("ls-tree", "-rz", "HEAD")))
    for version, cmd in sources:
        for entry in git(root, *cmd).split(b"\0"):
            if not entry:
                continue
            meta, path = entry.split(b"\t", 1)
            if version == "head":
                mode, _, oid = meta.split()
            else:
                tag, mode, oid, stage = meta.split()
                if stage != b"0" or tag == b"S":
                    mode = b"skip"
            add(path, version, (mode, oid.decode()))
    for path in git(root, "ls-files", "--others", "--exclude-standard", "-z").split(b"\0"):
        if path:
            add(path, "other", True)
    return found


def regular(path):
    info = path.lstat()
    require(not stat.S_ISLNK(info.st_mode) and not (getattr(info, "st_file_attributes", 0) & 1024),
            "Link or junction refused")
    return info


def read_local(root, name):
    p = root
    try:
        for part in name.split("/"):
            require(part not in ("", ".", "..") and "\\" not in part and ":" not in part,
                    "Unsafe filename")
            p = p / part
            info = regular(p)
            if stat.S_ISDIR(info.st_mode):
                require(not (p / ".git").exists(), "Nested repository refused")
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= LIMIT,
                "Nonregular, linked or oversized file")
        with p.open("rb") as f:
            data = f.read(LIMIT + 1)
        require(len(data) <= LIMIT, "File grew during scan")
        return data
    except FileNotFoundError:
        return None


def blob(root, item):
    if not item:
        return None
    mode, oid = item
    require(mode in (b"100644", b"100755"), "Conflict, sparse entry, link or submodule")
    require(int(git(root, "cat-file", "-s", oid)) <= LIMIT, "Oversized Git blob")
    return git(root, "cat-file", "blob", oid)


def previous(root, name):
    commit = git(root, "log", "-1", "--first-parent", "--format=%H", "HEAD", "--", name).strip().decode()
    require(re.fullmatch("[0-9a-f]{40,64}", commit), "No file history")
    parents = git(root, "rev-list", "--parents", "-1", commit).split()
    if len(parents) == 1:
        require(git(root, "rev-parse", "--is-shallow-repository").strip() == b"false",
                "Incomplete history")
        return commit, None
    old = git(root, "ls-tree", "-z", parents[1].decode(), "--", name)
    if not old:
        return commit, None
    mode, _, oid = old.split(b"\t", 1)[0].split()
    return commit, blob(root, (mode, oid.decode()))


def report(root, branch, name, versions, selected, outputs):
    print(f"  {name}")
    h = blob(root, versions.get("head"))
    i = blob(root, versions.get("index"))
    w = read_local(root, name) if "index" in versions or "other" in versions else None

    def change(label, before, after, ref=""):
        if before == after:
            return
        kind = "added" if before is None else "deleted" if after is None else "modified"
        print(f"    {label} {kind} {ref}", end="")
        data = [v for v in (before, after) if v is not None]
        if (not re.fullmatch(r"[\w./ ()+-]+", name) or
                any(not v or b"\0" in v or RISK.search(v) or v.count(b"\n") > 12000 for v in data)):
            print(" [no export: sensitive, empty, binary or unsupported]")
            return
        try:
            for v in data:
                v.decode("utf-8")
        except UnicodeError:
            print(" [no export: not UTF-8]")
            return
        digest = hashlib.sha256()
        for value in (str(root).encode(), branch.encode(), name.encode(), label.encode(), ref.encode(), before, after):
            digest.update(hashlib.sha256(value).digest() if value is not None else bytes(32))
        key = digest.hexdigest()[:16]
        print(f"  [{key}]")
        if selected in (key, "all"):
            outputs.append((key, root, label, (name, before, after)))

    if h is not None:
        try:
            commit, base = previous(root, name)
            change("committed", base, h, commit[:12])
        except Stop:
            print("    tracked at HEAD, history unavailable")
    change("staged", h, i)
    if "other" in versions:
        change("untracked", None, w)
    elif "index" in versions:
        if i and w and i != w and i.replace(b"\r\n", b"\n") == w.replace(b"\r\n", b"\n"):
            print("    line endings differ only (possible checkout conversion)")
        else:
            change("unstaged", i, w)
            if h != i and i != w:
                change("combined", h, w, "(HEAD to disk)")
    if h is not None and h == i == w:
        print("    clean content")


def lines(data):
    return re.findall(rb"[^\n]*\n|[^\n]+$", data or b"")


def check_context(before, after, target, layer):
    """Require all Git-style three-line contexts to be unique and in place."""
    if target == before:
        return
    require(target is not None and before is not None and after is not None,
            f"COLLISION: {layer} has a different creation or deletion")
    require(target and b"\0" not in target and not RISK.search(target)
            and target.count(b"\n") <= 12000, f"BLOCKED: unsupported {layer} content")
    target.decode("utf-8")
    a, b, t = lines(before), lines(after), lines(target)
    if target.replace(b"\r\n", b"\n") == before.replace(b"\r\n", b"\n"):
        raise Stop(f"REVIEW: {layer} has different line endings")
    for group in difflib.SequenceMatcher(None, a, b).get_grouped_opcodes(3):
        start, end = group[0][1], group[-1][2]
        span = a[start:end]
        require(span and t[start:end] == span and (end != len(a) or end == len(t)),
                f"COLLISION: {layer} overlaps or shifts patch context at base lines {start+1}-{end}")
        # A repeated block might match a different occurrence after a local edit.
        block = b"\n" + b"".join(span)
        for raw in (before, target):
            body = b"\n" + raw
            require(body.find(block) == body.rfind(block), f"REVIEW: ambiguous {layer} context")


def preview(home, item, records):
    name, before, after = item
    versions = records.get(name, {})
    require(not any(k != name and os.path.normcase(k) == os.path.normcase(name) for k in records),
            "BLOCKED: path case differs")
    h = blob(home, versions.get("head"))
    i = blob(home, versions.get("index"))
    if not versions:
        require(git(home, "check-ignore", "-q", "--", name, status_only=True) == 1,
                "BLOCKED: ignored or inaccessible home path")
    w = read_local(home, name)
    print("    home index " + ("unchanged" if h == i else "edited") +
          ", disk " + ("unchanged" if i == w else "edited"))
    require(not (h == i == w == after), "ALREADY PRESENT: identical result at home")
    require(h == before, "WRONG BASE: home HEAD differs from the patch's starting file")
    require(not (w == after and i in (before, after)), "ALREADY PRESENT: result on disk")
    check_context(before, after, i, "staged edit")
    check_context(before, after, w, "working file")
    return "CLEAN: base and patch context match both index and disk"


def write_patch(path, trees, common, item):
    require(local(path) and path.suffix == ".patch" and re.fullmatch(r"[\w .()-]+", path.name)
            and not (os.name == "nt" and path.is_reserved()),
            "Choose a new local .patch file")
    parent = path.parent.resolve(strict=True)
    require(not parent.is_relative_to(common), "Cannot export inside Git data")
    require(not any(parent.is_relative_to(root.resolve()) for root, _, _ in trees),
            "Save outside the repository and its worktrees")
    require(local(parent) and ".git" not in (p.lower() for p in parent.parts), "Unsafe destination")
    name, before, after = item
    def header(prefix, data):
        return (prefix + name + "\t").encode() if data is not None else b"/dev/null"
    diff = difflib.diff_bytes(difflib.unified_diff, lines(before), lines(after),
                              header("a/", before), header("b/", after))
    patch = b"".join(line if line.endswith(b"\n") else line+b"\n\\ No newline at end of file\n"
                     for line in diff)
    require(patch, "No textual change")
    with (parent / path.name).open("xb") as f:
        f.write(patch)
    print("Created one new patch.")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("path", nargs="?", help="filename or path (omit for safe paste prompt)")
    parser.add_argument("--repo", type=Path, required=True, help="one local Git worktree root")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--export", metavar="ID")
    action.add_argument("--check", metavar="ID|all", help="read-only preview against --repo")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--reviewed", action="store_true", help="I checked the selected change for private data")
    args = parser.parse_args()
    require(not args.check or re.fullmatch("[0-9a-f]{16}|all", args.check), "Invalid patch ID")
    require(GIT and Path(GIT).name.lower() in ("git", "git.exe"), "Git not found")
    require((args.export is None and args.out is None and not args.reviewed) or
            (args.export and re.fullmatch("[0-9a-f]{16}", args.export) and args.out and args.reviewed),
            "Export needs --export ID --out NEW.patch --reviewed")
    trees = worktrees(args.repo)
    common = common_dir(args.repo)
    home = args.repo.resolve(strict=True)
    require(any(p.resolve() == home for p, _, _ in trees), "Use the exact home worktree root")
    if args.path is None:
        print("Paste a filename, path or Markdown link: ", file=sys.stderr, end="", flush=True)
        args.path = sys.stdin.readline().rstrip("\r\n")
    needle, hint = query_path(args.path, trees)
    outputs, count, incomplete = [], 0, False
    home_files = None
    for root, branch, born in trees:
        try:
            regular(root)
            require(root.is_dir() and (root / ".git").exists() and common_dir(root) == common,
                    "Unavailable worktree")
            files = matches(root, needle, born)
            if root.resolve() == home:
                home_files = files
                if args.check:
                    print(f"Home: {root} | {branch}")
            if not files:
                continue
            print(f"{root}  |  {branch}" + ("  (pasted location)" if root == hint else ""))
            for name, versions in sorted(files.items()):
                count += 1
                try:
                    report(root, branch, name, versions, args.check or args.export, outputs)
                except (Stop, OSError) as error:
                    print("    skipped:", str(error) if isinstance(error, Stop) else "unreadable file")
        except (Stop, OSError, subprocess.TimeoutExpired):
            print("Incomplete scan: unavailable worktree", file=sys.stderr)
            incomplete = True
    if args.check:
        require(not incomplete and home_files is not None, "BLOCKED: incomplete worktree scan")
        if args.check != "all":
            require(len(outputs) == 1, "STALE: selection changed, unavailable or ambiguous")
        candidates = [row for row in outputs if row[1].resolve() != home]
        require(candidates, "No eligible change in another worktree")
        failed = False
        for key, root, label, item in candidates:
            print(f"Check [{key}] {label} from {root} | {item[0]}")
            try:
                print("    " + preview(home, item, home_files))
            except Stop as exc:
                print("    " + str(exc))
                failed = True
        return 2 if failed else 0
    require(count, "No eligible matches")
    if args.export:
        require(not incomplete and len(outputs) == 1, "Stale, unavailable or ambiguous selection")
        write_patch(args.out, trees, common, outputs[0][3])
    return int(incomplete)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Stop as exc:
        sys.exit(str(exc))
    except (OSError, UnicodeError, subprocess.TimeoutExpired):
        sys.exit("Could not read Git or create a new file. Check paths, permissions and timeouts.")
