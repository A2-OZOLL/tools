"""Read-only discovery and file/phrase lookup. Only metadata goes to stdout."""
from collections import Counter
import os
from pathlib import Path
import re
import stat
import subprocess
import time


MAX_TREES = 64
MAX_REFS = 256
MAX_BRANCH_TIPS = 64
MAX_PATHS = 320
MAX_LINES = 48
SUBJECT_DEPTH = 32
SECONDS = 90

# For phrase validation only. Keep the scheme, host and every token intact.
# The only separators we change are slashes within ordinary documentation paths.
DOC_PATH = re.compile(
    rb"""(?i)(?<![^\s("'<=])"""
    rb"""(https?://[a-z0-9.-]+\.[a-z]{2,63}|\.\.?|/?assets|/?images)"""
    rb"""((?:/[a-z0-9._~-]+){2,}/?)(?=$|[\s"')>?#])"""
)


def object_id(f, value, length=None):
    f.require(len(value) in (40, 64) and (length is None or len(value) == length)
              and re.fullmatch("[a-f0-9]+", value) and value.strip("0"), "Invalid object ID")
    return value


def local_refs(f, home):
    # --no-merged can silently omit missing tips. Read only local names and IDs,
    # keep warnings about broken refs private and verify ancestry separately.
    command = [f.GIT, "--no-pager", "--no-optional-locks", "-c", "core.fsmonitor=false",
               "-c", "core.hooksPath=" + os.devnull, "-c", "maintenance.auto=false",
               "for-each-ref", "--sort=refname", "--count=" + str(MAX_REFS + 1),
               "--format=%(refname)%00%(objectname)%00%(symref)", "refs/heads/"]
    result = subprocess.run(command, cwd=home, env=f.ENV, stdin=subprocess.DEVNULL,
                            capture_output=True, timeout=25)
    f.require(result.returncode == 0, "Cannot verify local branches")
    return result.stdout.splitlines(), bool(result.stderr)


def registrations(f, home):
    # Keep the full record for the final stability check, including HEAD,
    # lock/prune flags and their reasons. Count non-bare entries in Git order.
    trees = []
    for block in f.git(home, "worktree", "list", "--porcelain", "-z").split(b"\0\0"):
        if not block:
            continue
        fields = block.decode().split("\0")
        info = dict(field.partition(" ")[::2] for field in fields)
        f.require(len(info) == len(fields) and info.get("worktree"), "Invalid worktree registration")
        if "bare" in info:
            continue
        path = Path(info["worktree"])
        f.require(path.is_absolute() and f.local(path), "Use direct local worktrees")
        branch = info.get("branch", "(detached)").removeprefix("refs/heads/")
        trees.append((path, branch, info))
    return trees


def missing_leaf(a, path):
    # Only absence of the final directory qualifies. Never descend through a
    # missing or redirected ancestor, or inspect anything inside this path.
    if path == path.parent or ".." in path.parts:
        return False
    a.check_root(path.parent)
    if not stat.S_ISDIR(a.f.regular(path.parent).st_mode):
        return False
    try:
        path.lstat()
    except FileNotFoundError:
        return True
    return False


def branch_tips(a, snapshot, trees, missing, here, gaps):
    refs, warnings = snapshot
    if warnings:
        gaps["local reference warning"] += 1
    if len(refs) > MAX_REFS:
        gaps["limit"] += 1
    checked = {branch for _, branch, _ in trees}
    groups = {}
    for row in refs[:MAX_REFS]:
        try:
            ref, raw_id, symbolic = row.split(b"\0")
            a.f.require(ref.startswith(b"refs/heads/") and not symbolic, "Unsupported reference")
            branch = ref[len(b"refs/heads/"):].decode("utf-8")
            a.f.require(branch != "(detached)", "Ambiguous branch name")
            if branch in checked and branch not in missing:
                continue
            a.f.require(len(branch) <= 256 and not branch.startswith("-") and a.safe_path(branch)
                        and not a.f.RISK.search(branch.encode()), "Excluded reference")
            tip = object_id(a.f, raw_id.decode("ascii"), len(here))
        except (ValueError, a.f.Stop):
            gaps["excluded local reference"] += 1
            continue
        a.f.require(branch not in missing or missing[branch][1] == tip,
                    "Local branch and registration disagree. Run the search again.")
        if tip != here:
            groups.setdefault(tip, []).append(branch)
    return groups


def committed_paths(f, home, base, tip):
    raw = f.git(home, "diff-tree", "--no-commit-id", "-r", "-z", "--name-only",
                "--no-ext-diff", "--no-textconv", "--no-renames", base, tip, "--")
    return {os.fsdecode(p) for p in raw.split(b"\0") if p}


def validate(a, data, doc_query):
    """Check every byte for sensitive data, keeping original lines for attribution."""
    if not doc_query or not data or not a.f.RISK.search(data):
        return a.usable(data)

    def probe(line):
        # No exception on a matching line. Leave opaque strings, assignments,
        # credentials and long individual segments subject to the full filter.
        if len(line) < 40 or doc_query in line.decode("utf-8").casefold():
            return line
        return DOC_PATH.sub(lambda m: m[1] + m[2].replace(b"/", b"."), line)

    a.usable(b"\n".join(probe(line) for line in data.split(b"\n")))


def new_lines(data, references, needle):
    """Return matching lines with extra occurrences relative to every reference."""
    def lines(buf):
        # Git blame counts LF only. Unicode separators belong to the same line.
        return (buf or b"").decode("utf-8").split("\n")
    known = Counter()
    for ref in references:
        known |= Counter(lines(ref))
    positions = []
    for number, line in enumerate(lines(data), 1):
        if known[line]:
            known[line] -= 1
        elif needle in line.casefold():
            positions.append(number)
    return positions


def origins(f, repo, here, tip, name, lines):
    # A tip may include later unrelated commits. Attribute the surviving line,
    # or the last file edit for a filename lookup. No user text in Git options.
    if lines is None:
        commit = f.git(repo, "log", "--no-ext-diff", "--no-textconv", "--no-show-signature",
                       "-1", "--format=%H", here + ".." + tip, "--", name).strip().decode()
        return [(object_id(f, commit, len(here)), None)]
    f.require(len(lines) <= MAX_LINES, "Narrow the phrase")
    ranges = [f"-L{n},{n}" for n in lines]
    # Ignore lists can hide the exact edit or point outside this checkout.
    raw = f.git(repo, "blame", "--no-ignore-revs-file", "--root", "--no-textconv", "--line-porcelain",
                *ranges, tip, "--", name)
    ids = {int(n): sha.decode() for sha, n in
           re.findall(rb"^([a-f0-9]{40,64}) \d+ (\d+)(?: \d+)?$", raw, re.M)}
    f.require(set(ids) == set(lines), "Line history unavailable")
    found = {}
    for n in lines:
        found.setdefault(object_id(f, ids[n], len(here)), n)
    result = []
    for commit, n in found.items():
        code = f.git(repo, "merge-base", "--is-ancestor", commit, here, status_only=True)
        f.require(code in (0, 1), "Unknown ancestry")
        if code == 1:
            result.append((commit, n))
    return result


def subject_hits(f, repo, here, tip, name, query):
    # Only search local commits touching an outstanding path. Never pass the
    # query to Git or return subjects. A subject match alone is a lead.
    raw = f.git(repo, "log", "--no-show-signature", "--no-textconv", "--no-ext-diff",
                "--no-notes", "-z", "--format=%H%x00%s", "-n", str(SUBJECT_DEPTH),
                here + ".." + tip, "--", name)
    pairs = raw.split(b"\0")
    f.require(len(pairs) % 2 == 1 and pairs[-1] == b"", "Unexpected history")
    for sha, subject in zip(pairs[::2], pairs[1::2]):
        commit = object_id(f, sha.decode("ascii"), len(here))
        if query in subject.decode("utf-8").casefold():
            f.require(not f.RISK.search(subject), "Excluded subject")
            yield commit


def describe(hits, partial):
    if not hits:
        return ("Incomplete search. Check skipped branches, worktrees or files before drawing conclusions." if partial
                else "No new match in the checked paths. Try another filename or a phrase from the changed code.")
    parts = []
    for hit in hits[:4]:
        ref = " " + hit["commit"] if hit.get("commit") else ""
        suffix = ":" + str(hit["line"]) if hit.get("line") else ""
        if hit["basis"] == "subject":
            suffix = " (commit subject only)"
        places = ", ".join(f'{r["branch"]} (tree {r["tree"]})' if r["tree"] is not None
                           else f'{r["branch"]} (no checkout, tip {r["tip"]})' for r in hit["locations"][:3])
        if len(hit["locations"]) > 3:
            places += ", ..."
        parts.append(f'{hit["layer"]}{ref} | {places} | {hit["path"]}{suffix}')
    if len(hits) > 4:
        parts.append(f"{len(hits)-4} more matches.")
    if len(hits) > 1:
        parts.append("Multiple matches. Compare the paths and changes before choosing.")
    if partial:
        parts.append("Incomplete search. Review skipped branches, paths or worktrees before choosing.")
    if partial or len(hits) > 1:
        return "\n".join(parts)
    if hits[0]["basis"] == "subject":
        parts.append("Inspect this commit's diff. The subject alone cannot confirm the edit.")
    elif hits[0]["layer"] == "committed":
        parts.append("Review this commit for that path against your index and working file before copying.")
    else:
        parts.append("Review this pending change in its worktree before copying.")
    return "\n".join(parts)


def lookup(a, home, phrase, raw):
    f = a.f
    text = raw.decode("utf-8").removesuffix("\n").removesuffix("\r")
    f.require(0 < len(raw) <= 1024 and text.strip() and text.isprintable()
              and not f.RISK.search(raw), "Use one short, non-sensitive query on stdin")
    if phrase:
        query = text.casefold()
    else:
        text = text.replace("\\", "/").removeprefix("./")
        f.require(a.safe_path(text), "Use a plain filename or a repo-relative path")
        query = os.path.normcase(text)
    return _search(a, home, phrase=phrase, query=query, text=text)


def discover(a, home, selected=None, branch_filter=None):
    """Use the same bounded source list even when there is no literal hint."""
    return _search(a, home, automatic=True, selected=selected, branch_filter=branch_filter)


def discovery_report(here, active, hits, gaps, shallow):
    # Keep live previews separate from historical leads. Group branch aliases by
    # full file commit, never by a short ID, tip, date or number of changed files.
    candidates = []
    sources = {}
    for row, identity in active:
        candidates.append(row)
        sources.setdefault(row["path"], set()).add(identity)
    for (name, _, commit, _), hit in hits.items():
        locations = hit["locations"]
        first = locations[0]
        candidates.append({**hit, "branch": first["branch"], "source": first["tip"], "tree": None,
                           "status": "review", "recoverable": False,
                           "reason": "No checkout. Review this file commit against your index and working file."})
        sources.setdefault(name, set()).add(commit)
    incomplete = [f"{reason} ({count})" for reason, count in gaps.items()]
    if gaps["missing checkout"]:
        incomplete.append("Pending edits in a missing checkout are unknown.")
    report = {"home": here[:12], "incomplete": incomplete, "candidates": candidates}
    competing = sorted(name for name, edits in sources.items() if len(edits) > 1)
    if competing:
        report["competing_paths"] = competing
    if shallow:
        report["shallow"] = True
    return report


def _search(a, home, *, phrase=False, query=None, text=None, automatic=False,
            selected=None, branch_filter=None):
    f = a.f
    errors = (f.Stop, OSError, UnicodeError, subprocess.TimeoutExpired)

    a.check_root(home)
    f.regular(home / ".git")
    common = f.common_dir(home)
    trees = registrations(f, home)
    f.require(any(r == home for r, _, _ in trees), "Unknown checkout")
    depth = f.git(home, "rev-parse", "--is-shallow-repository").strip()
    f.require(depth in (b"true", b"false"), "Unknown history coverage")
    shallow = depth == b"true"
    here = object_id(f, a.oid(home))
    end = time.monotonic() + SECONDS
    hits, gaps, cache = {}, Counter(), {}
    active = []
    home_index = None
    examined = paths_seen = tips_checked = 0
    missing = {}
    branch_counts = Counter(branch for _, branch, _ in trees)
    try:
        snapshot = local_refs(f, home)
    except errors:
        snapshot = None
        gaps["local branches unavailable"] += 1

    def sources():
        # Always check pending layers first. Aliases of an unchecked tip share
        # one history walk and never acquire a disk file or an index.
        for number, (repo, branch, info) in enumerate(trees, 1):
            if repo != home and (branch_filter is None or branch == branch_filter):
                yield number, repo, [branch], info, None
        if snapshot is not None:
            for tip, branches in branch_tips(a, snapshot, trees, missing, here, gaps).items():
                if branch_filter is not None:
                    if branch_filter not in branches:
                        continue
                    branches = [branch_filter]
                yield None, home, branches, None, tip

    def read(item, doc_query):
        if item is None:
            return None
        f.require(item[0] in (b"100644", b"100755"), "Non-regular path")
        key = (item[1], bool(doc_query))
        if key not in cache:
            data = f.blob(home, item)
            validate(a, data, doc_query)
            if len(cache) >= 32:
                cache.clear()
            cache[key] = a.clean(data)
        return cache[key]

    def record(name, layer, commit=None, line=None, basis=None):
        key = (name, layer, commit or number, basis)
        entry = hits.setdefault(key, {"path": name, "layer": layer, "locations": [],
                                      "basis": basis or ("line" if line else "file")})
        if commit:
            entry["commit"] = commit[:12]
        for branch in branches:
            place = {"branch": branch, "tree": number, "tip": tip[:12]}
            if line:
                place["line"] = line
            entry["locations"].append(place)
        positions = {r.get("line") for r in entry["locations"]}
        if line and len(positions) == 1:
            entry["line"] = line
        else:
            entry.pop("line", None)

    def inspect(name, tables):
        doc = name.casefold().endswith((".md", ".markdown", ".mdx", ".htm", ".html"))
        doc_query = query if phrase and doc else None
        base, head, index, local, staged = [read(t.get(name), doc_query) for t in tables]
        if local is None and staged is None:
            f.require(f.git(home, "check-ignore", "-q", "--", name, status_only=True) == 1,
                      "Ignored local destination")
        disk = f.read_local(repo, name) if number is not None else None
        working = f.read_local(home, name)
        for data in (disk, working):
            validate(a, data, doc_query)
        disk, working = a.clean(disk), a.clean(working)
        home_versions = (local, staged, working)
        if head != base and head not in home_versions:
            lines = new_lines(head, (base, *home_versions), query) if phrase else None
            if lines is None or lines:
                for commit, line in origins(f, repo, here, tip, name, lines):
                    record(name, "committed", commit, line)
            elif phrase:
                for commit in subject_hits(f, repo, here, tip, name, query):
                    record(name, "committed", commit, basis="subject")
        if number is None:
            return
        for label, before, after in (("staged", head, index),
                                     ("untracked" if head is None and index is None else "unstaged", index, disk)):
            if after == before or after in home_versions or (label == "unstaged" and after == head):
                continue
            positions = new_lines(after, (before, head, *home_versions), query) if phrase else None
            if positions is None or positions:
                record(name, label, line=positions[0] if positions else None)

    for number, repo, branches, info, tip in sources():
        if (paths_seen >= MAX_PATHS or time.monotonic() >= end
                or (number is None and tips_checked >= MAX_BRANCH_TIPS)):
            gaps["limit"] += 1
            break
        if number is not None and examined >= MAX_TREES:
            gaps["limit"] += 1
            continue
        try:
            if number is not None:
                examined += 1
                branch = branches[0]
                f.require(len(branch) <= 256 and a.safe_path(branch) and not f.RISK.search(branch.encode()),
                          "Excluded reference")
                if "prunable" in info:
                    f.require(set(info) == {"worktree", "HEAD", "branch", "prunable"}
                              and info["branch"] == "refs/heads/" + branch
                              and branch_counts[branch] == 1 and missing_leaf(a, repo),
                              "Unverified checkout")
                    missing[branch] = (repo, object_id(f, info["HEAD"], len(here)))
                    gaps["missing checkout"] += 1
                    continue
                a.check_root(repo)
                f.require(info.get("HEAD", "").strip("0") and f.regular(repo / ".git")
                          and f.common_dir(repo) == common, "Unavailable worktree")
                tip = object_id(f, a.oid(repo), len(here))
            else:
                tips_checked += 1
                f.require(f.git(home, "cat-file", "-t", tip).strip() == b"commit", "Missing branch commit")
            verified_base = True
            try:
                bases = f.git(home, "merge-base", "--all", here, tip).decode().split()
                f.require(len(bases) == 1, "Check common history")
                base = object_id(f, bases[0], len(here))
                if number is None and base == tip:
                    continue
                # A shallow cut appears as a root. Cuts shared below the base
                # cannot supply an unmerged origin. A root on either exclusive
                # side (including a merged side branch) makes the range unsafe.
                if shallow:
                    roots = f.git(home, "rev-list", "--max-parents=0", "-n1",
                                  here, tip, "^" + base, "--")
                    f.require(not roots.strip(), "Truncated side history")
            except errors:
                gaps["unverified shallow range" if shallow else "unverified history"] += 1
                if number is None:
                    continue
                verified_base = False
                base = tip  # Still check pending work, without attributing any history.
            if number is None:
                pending, committed = set(), committed_paths(f, home, base, tip)
            else:
                # Never let a repository-defined clean filter run during a worktree diff.
                settings = f.git(repo, "config", "--name-only", "--list", "-z").lower().split(b"\0")
                f.require(not any(k.startswith(b"filter.") and k.endswith((b".clean", b".process"))
                                  for k in settings), "Local filter requires review")
                pending, committed = a.changed(repo, base, skip_submodules=True)
            names = []
            for name in sorted(pending | committed):
                if automatic:
                    if selected is not None and name != selected:
                        continue
                elif not phrase and os.path.normcase(name if "/" in text else name.rsplit("/", 1)[-1]) != query:
                    continue
                if not a.safe_path(name) or f.RISK.search(os.fsencode(name)) or len(name) > 512:
                    gaps["excluded path"] += 1
                    continue
                if paths_seen >= MAX_PATHS:
                    gaps["limit"] += 1
                    break
                paths_seen += 1
                names.append(name)
            # Live previews retain the existing case-collision check against the
            # home index. A branch without a checkout never enters preview().
            preview = automatic and number is not None
            if preview and names and home_index is None:
                home_index = a.files(home, here, True)
                home_names = {n.casefold(): n for n in home_index}
            # Restrict tree reads to changed paths, in short batches even on Windows.
            for start in range(0, len(names), 24):
                batch = names[start:start+24]
                baseline = a.files(repo, base, False, batch)
                source_index = a.files(repo, tip, True, batch) if number is not None else {}
                if not preview:
                    tables = (baseline, a.files(repo, tip, False, batch), source_index,
                              a.files(home, here, False, batch), a.files(home, here, True, batch))
                for name in batch:
                    if time.monotonic() >= end:
                        gaps["limit"] += 1
                        break
                    try:
                        if not preview:
                            inspect(name, tables)
                            continue
                        row, _ = a.preview(home, repo, branch, tip, name, pending, committed,
                                           baseline, source_index, home_index, home_names)
                        if row is None:
                            continue
                        identity = number
                        if not verified_base:
                            row.update(status="review", reason="Unverified history. Review pending work locally.")
                        elif row["layer"] == "committed":
                            try:
                                identity = origins(f, repo, here, tip, name, None)[0][0]
                                row["commit"] = identity[:12]
                            except errors:
                                gaps["unverified file history"] += 1
                        active.append((row, identity))
                    except errors:
                        gaps["unavailable or excluded file"] += 1
                if time.monotonic() >= end:
                    if start + len(batch) < len(names):
                        gaps["limit"] += 1
                    break
            if number is not None:
                f.require(a.oid(repo) == tip, "Source moved")
        except errors:
            gaps["unavailable or excluded worktree" if number is not None else "unavailable branch tip"] += 1
    if snapshot is not None:
        f.require(local_refs(f, home) == snapshot, "Local branches changed. Run the search again.")
    f.require(a.oid(home) == here and registrations(f, home) == trees
              and all(missing_leaf(a, path) for path, _ in missing.values()),
              "Worktree changed. Run the search again.")
    if automatic:
        return discovery_report(here, active, hits, gaps, shallow)
    # Commit subjects are leads only. Never let a message masquerade as the
    # origin when there is line evidence or an incomplete content search.
    rows = [row for row in hits.values() if row["basis"] != "subject"]
    if not rows and not gaps:
        rows = list(hits.values())
    status = "incomplete" if gaps else "ambiguous" if len(rows) > 1 else "found" if rows else "none"
    summary = describe(rows, gaps)
    if missing:
        summary += "\nA registered checkout is missing. Its pending edits are unknown."
    if shallow:
        summary += "\nShallow clone. Only verified local ranges were searched."
        if gaps["unverified shallow range"]:
            summary += " At least one shallow range could not be verified."
    return {"status": status, "summary": summary, "matches": rows, "skipped": dict(gaps),
            "other_worktrees": examined, "branch_tips_checked": tips_checked,
            "paths_checked": paths_seen, "shallow": shallow}
