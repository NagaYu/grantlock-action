"""`exclude-paths` (BUSINESS-PHASE1-DESIGN.md §10, §7.3): glob patterns over the repository-relative paths that the
verdict JSON records. They act on the Action's gate and annotations only; the verdict JSON keeps every finding (I-1).

Pattern syntax (one pattern per line; blank lines and lines starting with '#' are ignored; a leading "./" is
dropped). Matching is per path segment ('/'-separated) and case-sensitive:
  **      zero or more whole segments; a trailing "/**" matches one or more (everything *inside* the directory, as in
          .gitignore), so "**/tests/**" matches "tests/a.yml" and "x/tests/b/c.json" but not a file named "tests"
  *, ?, [..]   within one segment (fnmatch.fnmatchcase)
A pattern that is absolute, contains a backslash or a "." / ".." segment, or is "**" alone, is an input error.
"""
import fnmatch

DEFAULT = tuple("**/%s/**" % d for d in (
    "fixtures", "__fixtures__", "testdata", "examples", "example", "samples", "sample", "test", "tests"))


def parse(text):
    """-> (patterns tuple, problems list)."""
    pats, problems = [], []
    for raw in (text or "").splitlines():
        p = raw.strip()
        if not p or p.startswith("#"):
            continue
        while p.startswith("./"):
            p = p[2:]
        segs = p.split("/")
        if (p.startswith("/") or "\\" in p or any(s in (".", "..") for s in segs) or "" in segs
                or set(segs) == {"**"}):
            problems.append("exclude-paths: %r is not a repository-relative pattern" % raw.strip())
            continue
        pats.append(p)
    return tuple(pats), problems


def _match(psegs, ssegs):
    if not psegs:
        return not ssegs
    head = psegs[0]
    if head == "**":
        rest = psegs[1:]
        least = 1 if not rest else 0          # trailing ** : one or more segments
        for i in range(least, len(ssegs) + 1):
            if _match(rest, ssegs[i:]):
                return True
        return False
    if not ssegs or not fnmatch.fnmatchcase(ssegs[0], head):
        return False
    return _match(psegs[1:], ssegs[1:])


def match(pattern, path):
    return _match(pattern.split("/"), path.split("/"))


def excluded(patterns, path):
    """True when the repository-relative `path` matches one of `patterns`."""
    return bool(path) and any(match(p, path) for p in patterns)
