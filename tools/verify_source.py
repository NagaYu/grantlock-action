"""Check 2 of BUSINESS-PHASE1-DESIGN.md §3.5, run in the development repository (development tool):

  python3 -I -B action/tools/verify_source.py [--vendor <dir>] [--dev-repo <GrantLock>] [--public-clone <dir>]
  -> exit 0 (OK) or 1 (mismatch; every mismatch is printed)

What it checks (blob and tree SHA-1s are recomputed from the vendored bytes, not read from MANIFEST):
  1. MANIFEST agrees with the design's fixed values (pins.py): schema, baseline commit and tree, the exceptions
     (E-1 to E-4: ids, paths, before / after blobs), source tree, surfaces, the vendored LICENSE blob, the
     third-party names and versions. A MANIFEST edited consistently with tampered files still fails here.
  2. vendor/grantlock/ is the exception commit's grantlock/ tree: the recomputed tree equals the pinned source tree,
     and every blob equals git's entry (git ls-tree of source.commit:grantlock when committed; before the commit,
     the tracked files of the development working tree).
  3. Against the baseline tree 058b1baf (read with git from the development repository), exactly the exception files
     differ, nothing is added or removed, and their before / after blobs are as recorded. The exceptions apply in
     order (D-076): a file in several exceptions starts each from the blob the previous one left.
  4. With the public clone: the baseline commit f454046 there has grantlock/ = 058b1baf, and its LICENSE is the
     vendored LICENSE.
  5. Once public_release.commit is filled in (after T-13): its grantlock_tree equals the source tree, its commit and
     tag are pins.PUBLIC_RELEASE, and (with the public clone) the tag names the commit, whose grantlock/ is the
     source tree.
Check 1 (every vendored file against MANIFEST "files") is wrapper/vendor_check.py; run both.
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ACTION = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import gitobj  # noqa: E402
import pins  # noqa: E402


def _git(repo, *args):
    res = subprocess.run(["git", "-C", repo] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if res.returncode != 0:
        raise RuntimeError("git %s: %s" % (" ".join(args), res.stderr.decode(errors="replace").strip()))
    return res.stdout.decode()


def _ls_tree(repo, treeish):
    out = {}
    for line in _git(repo, "ls-tree", "-r", "-z", treeish).split("\0"):
        if line:
            meta, path = line.split("\t", 1)
            out[path] = meta.split()[2]
    return out


def _vendored_blobs(vendor_dir, top):
    root = os.path.join(vendor_dir, top)
    out = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for name in filenames:
            full = os.path.join(dirpath, name)
            with open(full, "rb") as fh:
                out[os.path.relpath(full, root).replace(os.sep, "/")] = gitobj.blob_sha1(fh.read())
    return out


def _worktree_blobs(repo, top):
    out = {}
    for path in _git(repo, "ls-files", "-z", "--", top).split("\0"):
        if path:
            with open(os.path.join(repo, *path.split("/")), "rb") as fh:
                out[path[len(top) + 1:]] = gitobj.blob_sha1(fh.read())
    return out


def _exceptions_view(excs):
    return [(e.get("id"), list(e.get("paths") or []), dict(e.get("baseline_blobs") or {}), dict(e.get("blobs") or {}))
            for e in excs or []]


def verify(vendor_dir, dev_repo, public_clone=None):
    """Return a list of mismatch messages (empty = OK)."""
    errors = []
    try:
        with open(os.path.join(vendor_dir, "MANIFEST.json"), encoding="utf-8") as fh:
            m = json.load(fh)
    except (OSError, ValueError) as exc:
        return ["MANIFEST unreadable: %s" % exc]

    # 1. MANIFEST against the design's fixed values
    src, base, lic = m.get("source") or {}, m.get("baseline") or {}, m.get("vendor_license") or {}
    expect = [("schema", m.get("schema"), "grantlock.vendor-manifest/v1"),
              ("baseline.commit", base.get("commit"), pins.BASELINE_COMMIT),
              ("baseline.grantlock_tree", base.get("grantlock_tree"), pins.BASELINE_GRANTLOCK_TREE),
              ("source.grantlock_tree", src.get("grantlock_tree"), pins.SOURCE_GRANTLOCK_TREE),
              ("surfaces", m.get("surfaces"), pins.SURFACES),
              ("vendor_license.git_blob", lic.get("git_blob"), pins.PUBLIC_LICENSE_BLOB),
              ("exceptions", _exceptions_view(m.get("exceptions")), _exceptions_view(pins.EXCEPTIONS)),
              ("third_party", [(t.get("name"), t.get("version")) for t in m.get("third_party") or []],
               [("PyYAML", pins.PYYAML_VERSION)] + [(w["name"], w["version"]) for w in pins.WHEELS])]
    for name, got, want in expect:
        if got != want:
            errors.append("MANIFEST %s is %r, design says %r" % (name, got, want))
    # the exceptions apply in order (D-076): per path, the first exception's before blob and the last one's after
    # blob, named by the last exception; a later exception must start from the blob the earlier one left
    exc_paths = {}
    for e in pins.EXCEPTIONS:
        for p in e["paths"]:
            if p in exc_paths and exc_paths[p][2] != e["baseline_blobs"][p]:
                errors.append("%s: %s starts from blob %s, but %s left %s"
                              % (e["id"], p, e["baseline_blobs"][p], exc_paths[p][0], exc_paths[p][2]))
            exc_paths[p] = (e["id"], exc_paths[p][1] if p in exc_paths else e["baseline_blobs"][p], e["blobs"][p])

    # 2. vendor/grantlock/ = the exception commit's grantlock/ tree
    gl = _vendored_blobs(vendor_dir, "grantlock")
    files = {f.get("path"): f for f in m.get("files") or []}
    for rel, sha in sorted(gl.items()):
        rec = files.get("grantlock/" + rel)
        if rec is None or rec.get("git_blob") != sha:
            errors.append("vendor/grantlock/%s: blob %s differs from MANIFEST" % (rel, sha))
    gl_tree = gitobj.tree_sha1(gl) if gl else None
    if gl_tree != pins.SOURCE_GRANTLOCK_TREE:
        errors.append("vendor/grantlock/ recomputes to tree %s, not the source tree %s"
                      % (gl_tree, pins.SOURCE_GRANTLOCK_TREE))
    commit = src.get("commit")
    try:
        if commit:
            if _git(dev_repo, "rev-parse", commit + ":grantlock").strip() != pins.SOURCE_GRANTLOCK_TREE:
                errors.append("source.commit %s: its grantlock/ is not the source tree" % commit)
            dev_gl = _ls_tree(dev_repo, commit + ":grantlock")
        else:
            dev_gl = _worktree_blobs(dev_repo, "grantlock")
            if gitobj.tree_sha1(dev_gl) != pins.SOURCE_GRANTLOCK_TREE:
                errors.append("development working tree's grantlock/ no longer recomputes to the source tree")
        for rel in sorted(set(gl) | set(dev_gl)):
            if gl.get(rel) != dev_gl.get(rel):
                errors.append("grantlock/%s: vendored blob %s, source blob %s" % (rel, gl.get(rel), dev_gl.get(rel)))

        # 3. against the baseline: exactly the exception files
        baseline = _ls_tree(dev_repo, pins.BASELINE_GRANTLOCK_TREE)
        if gitobj.tree_sha1(baseline) != pins.BASELINE_GRANTLOCK_TREE:
            errors.append("baseline tree %s does not recompute to itself" % pins.BASELINE_GRANTLOCK_TREE)
        added, removed = sorted(set(gl) - set(baseline)), sorted(set(baseline) - set(gl))
        if added or removed:
            errors.append("against the baseline: added %s, removed %s" % (added, removed))
        changed = sorted("grantlock/" + p for p in gl if p in baseline and gl[p] != baseline[p])
        if changed != sorted(exc_paths):
            errors.append("files differing from the baseline: %s (expected exactly %s)" % (changed, sorted(exc_paths)))
        for path, (eid, before, after) in sorted(exc_paths.items()):
            rel = path[len("grantlock/"):]
            if baseline.get(rel) != before:
                errors.append("%s: baseline blob of %s is %s, recorded %s" % (eid, path, baseline.get(rel), before))
            if gl.get(rel) != after:
                errors.append("%s: vendored blob of %s is %s, recorded %s" % (eid, path, gl.get(rel), after))
    except RuntimeError as exc:
        errors.append(str(exc))

    # 4. LICENSE, and the baseline in the public clone
    try:
        with open(os.path.join(vendor_dir, "LICENSE"), "rb") as fh:
            lic_blob = gitobj.blob_sha1(fh.read())
    except OSError:
        lic_blob = None
    if lic_blob != pins.PUBLIC_LICENSE_BLOB:
        errors.append("vendor/LICENSE blob %s, expected %s" % (lic_blob, pins.PUBLIC_LICENSE_BLOB))
    if public_clone and os.path.isdir(public_clone):
        try:
            if _git(public_clone, "rev-parse", pins.BASELINE_COMMIT + ":grantlock").strip() \
                    != pins.BASELINE_GRANTLOCK_TREE:
                errors.append("public clone: %s:grantlock is not the baseline tree" % pins.BASELINE_COMMIT[:7])
            got = _git(public_clone, "rev-parse", pins.PUBLIC_LICENSE_COMMIT + ":LICENSE").strip()
            if got != pins.PUBLIC_LICENSE_BLOB:
                errors.append("public clone LICENSE at %s is %s" % (pins.PUBLIC_LICENSE_COMMIT[:7], got))
        except RuntimeError as exc:
            errors.append(str(exc))

    # 5. public release (after T-13 only)
    rel = m.get("public_release") or {}
    if rel.get("commit") and rel.get("grantlock_tree") != pins.SOURCE_GRANTLOCK_TREE:
        errors.append("public_release.grantlock_tree %r is not the source tree" % rel.get("grantlock_tree"))
    want = pins.PUBLIC_RELEASE or {"commit": None, "tag": None}
    if (rel.get("commit"), rel.get("tag")) != (want["commit"], want["tag"]):
        errors.append("MANIFEST public_release is %r / %r, design says %r / %r"
                      % (rel.get("commit"), rel.get("tag"), want["commit"], want["tag"]))
    if rel.get("commit") and public_clone and os.path.isdir(public_clone):
        try:
            if _git(public_clone, "rev-parse", "--verify", "refs/tags/%s^{commit}" % rel.get("tag")).strip() \
                    != rel["commit"]:
                errors.append("public clone: tag %s does not name %s" % (rel.get("tag"), rel["commit"]))
            if _git(public_clone, "rev-parse", rel["commit"] + ":grantlock").strip() != pins.SOURCE_GRANTLOCK_TREE:
                errors.append("public clone: %s:grantlock is not the source tree" % rel["commit"][:7])
        except RuntimeError as exc:
            errors.append(str(exc))
    return errors


def main(argv):
    def opt(name, default):
        return argv[argv.index(name) + 1] if name in argv else default

    vendor = opt("--vendor", os.path.join(ACTION, "vendor"))
    dev_repo = opt("--dev-repo", os.path.dirname(ACTION))
    clone = opt("--public-clone", os.path.join(os.path.dirname(os.path.abspath(dev_repo)), "GrantLock-public"))
    errors = verify(vendor, dev_repo, clone)
    try:
        with open(os.path.join(vendor, "MANIFEST.json"), encoding="utf-8") as fh:
            commit = (json.load(fh).get("source") or {}).get("commit")
    except (OSError, ValueError):
        commit = None
    for e in errors:
        print("MISMATCH: " + e)
    print("source identity: %s (source commit: %s)" % ("FAIL" if errors else "OK", commit or "none yet, working tree"))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
