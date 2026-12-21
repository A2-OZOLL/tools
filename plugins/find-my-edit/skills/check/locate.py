"""Read-only file/phrase lookup used by auto.py. Only metadata goes to stdout."""
from collections import Counter
import os
import re
import subprocess
import time


MAX_TREES = 64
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
        f.require(re.fullmatch(r"[0-9a-f]{40,64}", commit), "No unique history")
        return [(commit, None)]
    f.require(len(lines) <= MAX_LINES, "Narrow the phrase")
    ranges = [f"-L{n},{n}" for n in lines]
    raw = f.git(repo, "blame", "--root", "--no-textconv", "--line-porcelain",
                *ranges, tip, "--", name)
    ids = {int(n): sha.decode() for sha, n in
           re.findall(rb"^([a-f0-9]{40,64}) \d+ (\d+)(?: \d+)?$", raw, re.M)}
    f.require(set(ids) == set(lines), "Line history unavailable")
    found = {}
    for n in lines:
        found.setdefault(ids[n], n)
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
        f.require(re.fullmatch(rb"[0-9a-f]{40,64}", sha), "Unknown commit")
        if query in subject.decode("utf-8").casefold():
            f.require(not f.RISK.search(subject), "Excluded subject")
            yield sha.decode()


def describe(hits, partial):
    if not hits:
        return ("Incomplete search. Check skipped worktrees or files before drawing conclusions." if partial
                else "No new match in the checked paths. Try another filename or a phrase from the changed code.")
    parts = []
    for hit in hits[:4]:
        ref = " " + hit["commit"] if hit.get("commit") else ""
        suffix = ":" + str(hit["line"]) if hit.get("line") else ""
        if hit["basis"] == "subject":
            suffix = " (commit subject only)"
        places = ", ".join(f'{r["branch"]} (tree {r["tree"]})' for r in hit["locations"][:3])
        if len(hit["locations"]) > 3:
            places += ", ..."
        parts.append(f'{hit["layer"]}{ref} | {places} | {hit["path"]}{suffix}')
    if len(hits) > 4:
        parts.append(f"{len(hits)-4} more matches.")
    if partial:
        parts.append("Incomplete search. Review skipped paths or worktrees before choosing.")
    elif len(hits) > 1:
        parts.append("Multiple matches. Compare the paths and changes before choosing.")
    elif hits[0]["basis"] == "subject":
        parts.append("Inspect this commit's diff. The subject alone cannot confirm the edit.")
    elif hits[0]["layer"] == "committed":
        parts.append("Review this commit for that path against your index and working file before copying.")
    else:
        parts.append("Review this pending change in its worktree before copying.")
    return "\n".join(parts)


def lookup(a, home, phrase, raw):
    f = a.f
    errors = (f.Stop, OSError, UnicodeError, subprocess.TimeoutExpired)
    text = raw.decode("utf-8").removesuffix("\n").removesuffix("\r")
    f.require(0 < len(raw) <= 1024 and text.strip() and text.isprintable()
              and not f.RISK.search(raw), "Use one short, non-sensitive query on stdin")
    if phrase:
        query = text.casefold()
    else:
        text = text.replace("\\", "/").removeprefix("./")
        f.require(a.safe_path(text), "Use a plain filename or a repo-relative path")
        query = os.path.normcase(text)

    a.check_root(home)
    f.regular(home / ".git")
    common = f.common_dir(home)
    trees = f.worktrees(home)
    f.require(any(r == home for r, _, _ in trees), "Unknown checkout")
    depth = f.git(home, "rev-parse", "--is-shallow-repository").strip()
    f.require(depth in (b"true", b"false"), "Unknown history coverage")
    shallow = depth == b"true"
    here = a.oid(home)
    end = time.monotonic() + SECONDS
    hits, gaps, cache = {}, Counter(), {}
    examined = paths_seen = 0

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
        place = {"branch": branch, "tree": number, "tip": tip[:12]}
        if line:
            place["line"] = line
            entry["basis"] = "line"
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
        disk = f.read_local(repo, name)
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
        for label, before, after in (("staged", head, index),
                                     ("untracked" if head is None and index is None else "unstaged", index, disk)):
            if after == before or after in home_versions or (label == "unstaged" and after == head):
                continue
            positions = new_lines(after, (before, head, *home_versions), query) if phrase else None
            if positions is None or positions:
                record(name, label, line=positions[0] if positions else None)

    for number, (repo, branch, born) in enumerate(trees, 1):
        if repo == home:
            continue
        if examined >= MAX_TREES or paths_seen >= MAX_PATHS or time.monotonic() >= end:
            gaps["limit"] += 1
            break
        examined += 1
        try:
            a.check_root(repo)
            f.require(born and f.regular(repo / ".git")
                      and f.common_dir(repo) == common, "Unavailable worktree")
            f.require(len(branch) <= 256 and a.safe_path(branch) and not f.RISK.search(branch.encode()),
                      "Excluded reference")
            tip = a.oid(repo)
            try:
                bases = f.git(home, "merge-base", "--all", here, tip).decode().split()
                f.require(len(bases) == 1, "Check common history")
                base = bases[0]
                # A shallow cut appears as a root. Cuts shared below the base
                # cannot supply an unmerged origin. A root on either exclusive
                # side (including a merged side branch) makes the range unsafe.
                if shallow:
                    roots = f.git(home, "rev-list", "--max-parents=0", "-n1",
                                  here, tip, "^" + base, "--")
                    f.require(not roots.strip(), "Truncated side history")
            except errors:
                gaps["unverified shallow range" if shallow else "unverified history"] += 1
                continue
            # Do not let a repository-defined clean filter run during a worktree diff.
            settings = f.git(repo, "config", "--name-only", "--list", "-z").lower().split(b"\0")
            f.require(not any(k.startswith(b"filter.") and k.endswith((b".clean", b".process"))
                              for k in settings), "Local filter requires review")
            pending, committed = a.changed(repo, base, skip_submodules=True)
            names = []
            for name in sorted(pending | committed):
                if not phrase and os.path.normcase(name if "/" in text else name.rsplit("/", 1)[-1]) != query:
                    continue
                if not a.safe_path(name) or f.RISK.search(os.fsencode(name)) or len(name) > 512:
                    gaps["excluded path"] += 1
                    continue
                if paths_seen >= MAX_PATHS:
                    gaps["limit"] += 1
                    break
                paths_seen += 1
                names.append(name)
            # Restrict tree reads to changed paths, in short batches even on Windows.
            for start in range(0, len(names), 24):
                batch = names[start:start+24]
                tables = [a.files(root, rev, is_index, batch) for root, rev, is_index in
                          ((repo, base, False), (repo, tip, False), (repo, tip, True),
                           (home, here, False), (home, here, True))]
                for name in batch:
                    if time.monotonic() >= end:
                        gaps["limit"] += 1
                        break
                    try:
                        inspect(name, tables)
                    except errors:
                        gaps["unavailable or excluded file"] += 1
                if time.monotonic() >= end:
                    break
            f.require(a.oid(repo) == tip, "Source moved")
        except errors:
            gaps["unavailable or excluded worktree"] += 1
    f.require(a.oid(home) == here and f.worktrees(home) == trees, "Worktree changed. Run the search again.")
    # Commit subjects are leads only. Never let a message masquerade as the
    # origin when there is line evidence or an incomplete content search.
    rows = [row for row in hits.values() if row["basis"] != "subject"]
    if not rows and not gaps:
        rows = list(hits.values())
    status = "incomplete" if gaps else "ambiguous" if len(rows) > 1 else "found" if rows else "none"
    summary = describe(rows, gaps)
    if shallow:
        summary += "\nShallow clone. Only verified local ranges were searched."
        if gaps["unverified shallow range"]:
            summary += " At least one shallow range could not be verified."
    return {"status": status, "summary": summary, "matches": rows, "skipped": dict(gaps),
            "other_worktrees": examined, "paths_checked": paths_seen, "shallow": shallow}
