"""Discover missing edits from this checkout. No branch switch or network calls."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

spec = importlib.util.spec_from_file_location("local_find", Path(__file__).with_name("find_my_edit.py"))
f = importlib.util.module_from_spec(spec)
spec.loader.exec_module(f)


def safe_path(name):
    if not re.fullmatch(r"[\w./ ()+-]+", name) or f.SENSITIVE.search(name):
        return False
    for component in name.split("/"):
        if component in ("", ".", "..") or component.rstrip(" .") != component or component.lower() == ".git":
            return False
        if os.name == "nt" and Path(component).is_reserved():
            return False
    return True


def check_root(root):
    """Reject redirected checkout ancestors before Git or resolve follows them."""
    f.require(f.local(root) and ".." not in root.parts, "Use a direct local checkout path")
    path = root.absolute()
    for parent in reversed(path.parents):
        f.regular(parent)
    f.regular(path)


def oid(repo):
    return f.git(repo, "rev-parse", "--verify", "HEAD").decode().strip()


def files(repo, rev, index=False, paths=()):
    # Never use ls-files -m, external diff drivers or text conversion.
    rows = (f.git(repo, "ls-files", "--stage", "-t", "-z", "--", *paths) if index else
            f.git(repo, "ls-tree", "-rz", rev, "--", *paths))
    out = {}
    for item in rows.split(b"\0"):
        if not item:
            continue
        meta, path = item.split(b"\t", 1)
        if index:
            tag, mode, sha, stage = meta.split()
            if tag != b"H" or stage != b"0":
                mode = b"skip"
        else:
            mode, _, sha = meta.split()
        out[os.fsdecode(path)] = (mode, sha.decode())
    return out


def changed(repo, base, *, skip_submodules=False):
    # --no-ext-diff and --no-textconv keep changes as names. No checkout filters
    # are executed when reading blob bytes. Only use on trusted repositories.
    # A staged change restored on disk can make git diff refresh index timestamps.
    diff = ("-c", "diff.autoRefreshIndex=false", "diff", "--no-ext-diff", "--no-textconv",
            "--no-renames", "--name-only", "-z")
    if skip_submodules:
        diff += ("--ignore-submodules=all",)
    pending = f.git(repo, *diff, "HEAD", "--")
    staged = f.git(repo, *diff, "--cached", "HEAD", "--")
    commits = f.git(repo, "diff-tree", "--no-commit-id", "-r", "-z", "--name-only",
                    "--no-ext-diff", "--no-textconv", "--no-renames", base, "HEAD", "--")
    new = f.git(repo, "ls-files", "--others", "--exclude-standard", "-z")
    def paths(raw):
        return {os.fsdecode(p) for p in raw.split(b"\0") if p}
    return paths(pending) | paths(staged) | paths(new), paths(commits)


def clean(data):
    return data.replace(b"\r\n", b"\n") if data is not None else None


def usable(data):
    if data is None:
        return
    f.require(b"\x00" not in data and not f.RISK.search(data) and data.count(b"\n") <= 12000,
              "Sensitive, binary or large file")
    f.require(not re.search(rb"^(?:<{7,}|>{7,}|\|{7,})(?:\s|$)", data, re.M), "Unresolved conflict")
    data.decode("utf-8")


def combine(base, incoming, current):
    if clean(current) == clean(incoming):
        return current
    if clean(current) == clean(base):
        value = clean(incoming)
    else:
        f.require(None not in (current, base, incoming), "Conflicting creation or deletion")
        # Use Git's merge engine on data files in a private directory. Never use
        # a repository's merge driver, touch the index or print file contents.
        with tempfile.TemporaryDirectory(prefix="a2-merge-") as tmp:
            for name, data in zip(["here", "base", "other"], [current, base, incoming]):
                (Path(tmp)/name).write_bytes(clean(data))
            result = subprocess.run([f.GIT, "--no-pager", "merge-file", "-p", "--", "here", "base", "other"],
                cwd=tmp, env={**f.ENV, "GIT_CEILING_DIRECTORIES": str(Path(tmp).parent)},
                stdin=subprocess.DEVNULL, capture_output=True, timeout=20)
            f.require(result.returncode == 0, "Overlapping lines or merge failed")
            value = result.stdout
    f.require(value is not None and len(value) <= f.LIMIT, "Empty destination or large result")
    eol = current if current is not None else incoming
    if b"\r\n" in eol:
        f.require(b"\n" not in eol.replace(b"\r\n", b""), "Mixed line endings")
        value = value.replace(b"\n", b"\r\n")
    return value


def preview(home, repo, branch, tip, name, pending, committed, baseline, source_index, index, names):
    """Evaluate a file in a verified, open worktree. Only recovery keeps the bytes."""
    row = {"branch": branch, "path": name, "source": tip[:12],
           "layer": "mixed" if name in pending and name in committed else
                    "pending" if name in pending else "committed"}
    try:
        f.require(names.get(name.casefold(), name) == name, "Case mismatch")
        for tree in (index, source_index, baseline):
            f.require(name not in tree or tree[name][0] in (b"100644", b"100755"),
                      "Link, conflict, submodule or sparse entry")
        if name not in index:
            f.require(f.git(home, "check-ignore", "-q", "--", name, status_only=True) == 1,
                      "Ignored destination")
        before = f.blob(repo, baseline.get(name))
        incoming = f.read_local(repo, name)
        working = f.read_local(home, name)
        staged = f.blob(home, index.get(name))
        for data in (before, incoming, working, staged):
            usable(data)
        f.require(incoming is not None, "Deletion or absent source")
        if clean(incoming) == clean(before):
            if name in pending and clean(f.blob(repo,source_index.get(name))) != clean(incoming):
                raise f.Stop("Staged change is absent on source disk")
            return None, None
        if clean(incoming) == clean(working):
            return None, None
        f.require(not (name in index and working is None), "Deleted in current checkout")
        f.require(not (name not in index and (working is not None or before is not None)),
                  "Untracked destination or local deletion")
        f.require(not (name in baseline and name in source_index and
                       baseline[name][0] != source_index[name][0]), "File mode changed")
        f.require(name in baseline or source_index.get(name,(None,))[0] != b"100755",
                  "Executable addition")
        combine(before, incoming, staged)
        merged = combine(before, incoming, working)
        if merged == working:
            return None, None
        if not merged:
            raise f.Stop("Empty result requires review")
        usable(merged)
        row["status"] = "ready"
        row["goal"] = "new" if working is None else "update"
        row["home_sha256"] = hashlib.sha256(working).hexdigest() if working is not None else None
        row["result_sha256"] = hashlib.sha256(merged).hexdigest()
        return row, merged
    except (f.Stop, OSError, UnicodeError, subprocess.TimeoutExpired) as err:
        row["status"] = "review"
        row["reason"] = str(err) if isinstance(err, f.Stop) else "Cannot read or combine"
    return row, None


def scan(home, selected=None, branch_filter=None):
    """Recovery eligibility only. Branches without a checkout never enter this path."""
    f.require(f.GIT and f.local(home), "Use local Git")
    home = home.resolve(strict=True)
    trees = f.worktrees(home)
    common = f.common_dir(home)
    f.require(any(r.resolve() == home for r, _, _ in trees), "Use the project worktree root")
    here = oid(home)
    index = files(home, here, True)
    names = {n.casefold(): n for n in index}
    results, copies, incomplete = [], [], []
    for repo, branch, born in trees:
        if repo.resolve() == home:
            continue
        if branch_filter is not None and branch_filter != branch:
            continue
        try:
            f.require(born and f.regular(repo) and f.common_dir(repo) == common, "Incomplete tree")
            tip = oid(repo)
            base = f.git(home, "merge-base", "--all", here, tip).decode().split()
            f.require(len(base) == 1, "Missing or ambiguous base")
            base = base[0]
            pending, committed = changed(repo, base)
            paths = pending | committed
            if selected:
                paths &= {selected}
            if not paths:
                continue
            baseline = files(repo, base)
            source_index = files(repo, tip, True)
            for name in sorted(paths):
                if not safe_path(name):
                    incomplete.append("path excluded")
                    continue
                row, data = preview(home, repo, branch, tip, name, pending, committed,
                                    baseline, source_index, index, names)
                if row is not None:
                    results.append(row)
                    if data is not None:
                        copies.append((row, data))
            f.require(tip == oid(repo), "Source moved")
        except (f.Stop, OSError, UnicodeError, subprocess.TimeoutExpired):
            incomplete.append("worktree unavailable or changed")
    f.require(oid(home) == here, "Home moved. Retry.")
    return {"home": here[:12], "incomplete": incomplete, "candidates": results}, copies


def recover(home, path=None, branch=None):
    f.require(path is None or safe_path(path), "Unsupported or sensitive path")
    result, copies = scan(home, path, branch)
    f.require(not result["incomplete"] and len(result["candidates"]) == len(copies) == 1,
              "Need exactly one unambiguous, eligible edit. Check the scan first.")
    row, data = copies[0]
    check, verified = scan(home, row["path"], row["branch"])
    f.require(not check["incomplete"] and result == check and verified == copies, "Source or destination changed")
    # The tool itself never writes inside a checkout or replaces an existing file.
    temp = Path(tempfile.gettempdir()).resolve()
    f.require(not temp.is_relative_to(f.common_dir(home)) and
              not any(temp.is_relative_to(r.resolve()) for r, _, _ in f.worktrees(home)), "Choose an external temp folder")
    folder = Path(tempfile.mkdtemp(prefix="a2-recovered-",dir=temp))
    dest = folder / "recovered.txt"
    with dest.open("xb") as output:
        output.write(data)
    result["copy"] = str(dest)
    return result


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # Avoid reflecting untrusted arguments in error messages.
        self.exit(2, "Invalid arguments. Use --help. Supply file or phrase queries on stdin.\n")


def main():
    ap = Parser(description=__doc__, allow_abbrev=False)
    ap.add_argument("--repo", type=Path, default=Path.cwd())
    ap.add_argument("--branch", help="Exact source branch for disambiguation")
    ap.add_argument("--path", help="Exact path relative to the checkout")
    ap.add_argument("--recover", action="store_true", help="Create a single merged copy outside Git")
    query = ap.add_mutually_exclusive_group()
    query.add_argument("--file", action="store_true", help="Read a basename or relative path from stdin")
    query.add_argument("--phrase", action="store_true", help="Read a literal line fragment from stdin")
    ap.add_argument("--brief", action="store_true", help="Plain-text result for --file or --phrase")
    args = ap.parse_args()
    lookup = args.file or args.phrase
    if (lookup and (args.recover or args.branch is not None or args.path is not None)) or (args.brief and not lookup):
        ap.error("Separate discovery from recovery")
    if args.path is not None:
        f.require(safe_path(args.path), "Unsupported or sensitive path")
    f.require(f.local(args.repo), "Use local Git")
    if not args.recover:
        check_root(args.repo)
    home = Path(f.git(args.repo, "rev-parse", "--show-toplevel").decode().rstrip("\r\n"))
    if args.recover:
        result = recover(home, args.path, args.branch)
    else:
        location = Path(__file__).with_name("locate.py")
        module = importlib.util.spec_from_file_location("local_lookup", location)
        finder = importlib.util.module_from_spec(module)
        module.loader.exec_module(finder)
        api = sys.modules[__name__]
        if lookup:
            result = finder.lookup(api, home, args.phrase, sys.stdin.buffer.read(1025))
        else:
            result = finder.discover(api, home, args.path, args.branch)
    print(result["summary"] if args.brief else json.dumps(result, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (f.Stop, OSError, UnicodeError, subprocess.TimeoutExpired) as e:
        sys.exit(str(e) if isinstance(e, f.Stop) else "Unable to read Git or prepare a private copy.")
