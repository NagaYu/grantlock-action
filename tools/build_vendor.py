"""Build action/vendor/ and write vendor/MANIFEST.json (BUSINESS-PHASE1-DESIGN.md §2.3 (4), §2.4, §3.5; R-5, R-10,
R-25). Development tool: runs only in the GrantLock development repository, never in the Action.

  python3 -I -B action/tools/build_vendor.py --commit <exception commit> --pyyaml-site <dir> --wheels <dir>
  python3 -I -B action/tools/build_vendor.py --worktree               --pyyaml-site <dir> --wheels <dir>

  --pyyaml-site  a site-packages directory holding the PyYAML 6.0.3 wheel install (pyyaml-6.0.3.dist-info/RECORD)
  --wheels       a directory holding the three py3-none-any wheels named in pins.WHEELS (jsonschema 4.17.3,
                 attrs 25.4.0, pyrsistent 0.20.0), e.g. from
                 `pip download --no-deps --only-binary=:all: --platform any --implementation py --python-version 3.12
                  --abi none jsonschema==4.17.3 attrs==25.4.0 pyrsistent==0.20.0`

Options: --dev-repo <GrantLock> (default: the folder above action/), --public-clone <dir> (default: ../GrantLock-public
next to it), --fp-manifest <another build's vendor/MANIFEST.sha256> (no default here; the PyYAML cross-check is
skipped with a notice without it), --out <dir> (default: action/vendor).

Source of grantlock/:
  --commit    reads it from the git object database at the exception commit (not the working tree).
  --worktree  (only until the owner commits T-0) reads the tracked files of the working tree, after checking that
              nothing under grantlock/ is untracked, deleted or executable. MANIFEST then records "commit": null;
              rerun with --commit once the exception commit exists.
Either way the build aborts, leaving --out untouched, unless:
  - grantlock/ hashes to the tree pinned in pins.py (bc491019: T-0 V-6 plus E-3 and E-4) and has 21 files;
  - against the baseline tree 058b1baf exactly the exception files differ (E-1 model.py and parsers/gha.py,
    E-2 __init__.py, E-3 schemas.py, E-4 the 0.3.0 files), and applying the exceptions in order (each from the blob
    the earlier ones left) gives every blob; no file is added or removed;
  - LICENSE in the public clone at the baseline commit f454046 is the pinned blob;
  - once pins.PUBLIC_RELEASE is set (after T-13): in the public clone its tag names its commit and that commit's
    grantlock/ is the pinned source tree (MANIFEST public_release is written from it, never by hand);
  - every PyYAML 6.0.3 file matches the installed wheel's RECORD (sha256) and, if available, the FlagParity build's
    vendor/MANIFEST.sha256;
  - each wheel's sha256 is the pinned one (= PyPI's digest) and every extracted file matches the wheel's RECORD;
    no file is a compiled extension.
Copies are byte for byte. MANIFEST.json is written with sorted keys and no timestamps, so a rebuild from the same
source is byte-identical. It never changes the development repository, the public clone, the PyYAML install or the
wheels.
"""
import base64
import csv
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ACTION = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import gitobj  # noqa: E402
import pins  # noqa: E402

SCHEMA = "grantlock.vendor-manifest/v1"
COMPILED = (".so", ".pyd", ".dll", ".dylib", ".c", ".pyc", ".pyo")


class BuildError(Exception):
    pass


def git(repo, *args):
    res = subprocess.run(["git", "-C", repo] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if res.returncode != 0:
        raise BuildError("git %s failed: %s" % (" ".join(args), res.stderr.decode(errors="replace").strip()))
    return res.stdout


def git_text(repo, *args):
    return git(repo, *args).decode().strip()


def ls_tree(repo, treeish):
    """{path: blob} of a tree, recursively; every entry must be a 100644 blob."""
    out = {}
    for line in git(repo, "ls-tree", "-r", "-z", treeish).decode().split("\0"):
        if not line:
            continue
        meta, path = line.split("\t", 1)
        mode, kind, sha = meta.split()
        if kind != "blob" or mode != "100644":
            raise BuildError("unexpected entry in %s: %r" % (treeish, line))
        out[path] = sha
    return out


def read_commit(repo, commit):
    full = git_text(repo, "rev-parse", "--verify", commit + "^{commit}")
    payload = {}
    for path, sha in ls_tree(repo, "%s:grantlock" % full).items():
        data = git(repo, "cat-file", "blob", sha)
        if gitobj.blob_sha1(data) != sha:
            raise BuildError("blob %s does not hash to itself" % sha)
        payload["grantlock/" + path] = data
    return full, payload


def read_worktree(repo):
    for flag, what in (("-o", "untracked"), ("-d", "deleted")):
        extra = git(repo, "ls-files", flag, "--exclude-standard", "--", "grantlock").decode().split()
        if extra:
            raise BuildError("%s files under grantlock/: %s" % (what, ", ".join(extra)))
    payload = {}
    for path in git(repo, "ls-files", "-z", "--", "grantlock").decode().split("\0"):
        if not path:
            continue
        full = os.path.join(repo, *path.split("/"))
        if os.path.islink(full) or not os.path.isfile(full):
            raise BuildError("not a regular file: %s" % path)
        if os.stat(full).st_mode & 0o111:
            raise BuildError("executable bit set (would not be mode 100644): %s" % path)
        with open(full, "rb") as fh:
            payload[path] = fh.read()
    return None, payload


def check_detector(repo, payload):
    gl = {p[len("grantlock/"):]: gitobj.blob_sha1(d) for p, d in payload.items() if p.startswith("grantlock/")}
    if len(gl) != pins.GRANTLOCK_FILES:
        raise BuildError("expected %d grantlock files, found %d" % (pins.GRANTLOCK_FILES, len(gl)))
    tree = gitobj.tree_sha1(gl)
    if tree != pins.SOURCE_GRANTLOCK_TREE:
        raise BuildError("grantlock/ is tree %s, expected %s" % (tree, pins.SOURCE_GRANTLOCK_TREE))
    base = ls_tree(repo, pins.BASELINE_GRANTLOCK_TREE)
    if gitobj.tree_sha1(base) != pins.BASELINE_GRANTLOCK_TREE:
        raise BuildError("baseline tree does not recompute to itself")
    if set(base) != set(gl):
        raise BuildError("file set differs from the baseline: added %s, removed %s"
                         % (sorted(set(gl) - set(base)), sorted(set(base) - set(gl))))
    changed = sorted("grantlock/" + p for p in gl if gl[p] != base[p])
    want = sorted(set(p for e in pins.EXCEPTIONS for p in e["paths"]))
    if changed != want:
        raise BuildError("files differing from the baseline are %s, expected exactly %s" % (changed, want))
    # the exceptions apply in order (D-076): each starts from the blob the previous ones left
    applied = dict(base)
    for e in pins.EXCEPTIONS:
        for path in e["paths"]:
            rel = path[len("grantlock/"):]
            if applied[rel] != e["baseline_blobs"][path]:
                raise BuildError("%s %s: starts from blob %s, but the baseline and earlier exceptions leave %s" % (
                    e["id"], path, e["baseline_blobs"][path], applied[rel]))
            applied[rel] = e["blobs"][path]
    for rel in sorted(gl):
        if gl[rel] != applied[rel]:
            raise BuildError("grantlock/%s: blob %s, the exceptions applied in order give %s" % (rel, gl[rel], applied[rel]))
    return tree


def read_license(clone):
    commit = git_text(clone, "rev-parse", "--verify", pins.PUBLIC_LICENSE_COMMIT + "^{commit}")
    if git_text(clone, "rev-parse", commit + ":grantlock") != pins.BASELINE_GRANTLOCK_TREE:
        raise BuildError("public clone: %s:grantlock is not the baseline tree" % commit)
    sha = git_text(clone, "rev-parse", commit + ":LICENSE")
    if sha != pins.PUBLIC_LICENSE_BLOB:
        raise BuildError("public LICENSE is blob %s, expected %s" % (sha, pins.PUBLIC_LICENSE_BLOB))
    data = git(clone, "cat-file", "blob", sha)
    if gitobj.blob_sha1(data) != sha:
        raise BuildError("LICENSE blob does not hash to itself")
    return data


def read_public_release(clone):
    """The published exception commit (pins.PUBLIC_RELEASE), checked in the public clone: the tag names the commit
    and the commit's grantlock/ is the source tree. Returns MANIFEST's public_release."""
    rel = {"repo": pins.PUBLIC_REPO}
    if pins.PUBLIC_RELEASE is None:
        rel.update(commit=None, grantlock_tree=None,
                   state="not released (T-13); fill in after the release, then grantlock_tree must equal "
                         "source.grantlock_tree")
        return rel
    commit, tag = pins.PUBLIC_RELEASE["commit"], pins.PUBLIC_RELEASE["tag"]
    if git_text(clone, "rev-parse", "--verify", commit + "^{commit}") != commit:
        raise BuildError("public clone: %s is not a commit" % commit)
    if git_text(clone, "rev-parse", "--verify", "refs/tags/%s^{commit}" % tag) != commit:
        raise BuildError("public clone: tag %s does not name %s" % (tag, commit))
    tree = git_text(clone, "rev-parse", commit + ":grantlock")
    if tree != pins.SOURCE_GRANTLOCK_TREE:
        raise BuildError("public clone: %s:grantlock is %s, not the source tree" % (commit[:7], tree))
    rel.update(commit=commit, tag=tag, grantlock_tree=tree, state="released")
    return rel


def _record_digest(data):
    return "sha256=" + base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()


def _parse_record(text):
    record = {}
    for row in csv.reader(io.StringIO(text)):
        if len(row) >= 2 and row[1]:
            record[row[0]] = row[1]
    return record


def read_pyyaml(site, fp_manifest):
    info = os.path.join(site, "pyyaml-%s.dist-info" % pins.PYYAML_VERSION)
    with open(os.path.join(info, "RECORD"), newline="", encoding="utf-8") as fh:
        record = _parse_record(fh.read())
    wanted = [(rel, rel) for rel in sorted(record) if rel.startswith("yaml/") and rel.endswith(".py")]
    wanted.append(("pyyaml-%s.dist-info/licenses/LICENSE" % pins.PYYAML_VERSION, "yaml/LICENSE"))
    payload = {}
    for rel, dest in wanted:
        with open(os.path.join(site, *rel.split("/")), "rb") as fh:
            data = fh.read()
        if _record_digest(data) != record.get(rel):
            raise BuildError("PyYAML file differs from its wheel RECORD: %s" % rel)
        payload[dest] = data
    if len(payload) != pins.PYYAML_FILES:
        raise BuildError("expected %d PyYAML files, found %d" % (pins.PYYAML_FILES, len(payload)))
    fp_checked = False
    if fp_manifest and os.path.isfile(fp_manifest):
        fp = {}
        with open(fp_manifest, encoding="utf-8") as fh:
            for line in fh:
                h, p = line.rstrip("\n").split("  ", 1)
                if p.startswith("yaml/"):
                    fp[p] = h
        ours = {p: hashlib.sha256(d).hexdigest() for p, d in payload.items()}
        if fp != ours:
            raise BuildError("PyYAML files differ from the FlagParity build (%s)" % fp_manifest)
        fp_checked = True
    return payload, fp_checked


def read_wheel(wheels_dir, spec):
    path = os.path.join(wheels_dir, spec["wheel"])
    with open(path, "rb") as fh:
        raw = fh.read()
    if hashlib.sha256(raw).hexdigest() != spec["sha256"]:
        raise BuildError("%s: sha256 %s, pinned %s" % (spec["wheel"], hashlib.sha256(raw).hexdigest(), spec["sha256"]))
    z = zipfile.ZipFile(io.BytesIO(raw))
    dist_info = "%s-%s.dist-info" % (spec["name"], spec["version"])
    record = _parse_record(z.read(dist_info + "/RECORD").decode("utf-8"))
    payload = {}
    for name in sorted(z.namelist()):
        if name.endswith("/") or name.split("/")[0] not in spec["packages"]:
            continue
        if any(name.startswith(p) for p in spec["exclude_prefixes"]):
            continue
        if "__pycache__" in name.split("/") or name.endswith(COMPILED):
            raise BuildError("%s: compiled file in the wheel: %s" % (spec["wheel"], name))
        data = z.read(name)
        if _record_digest(data) != record.get(name):
            raise BuildError("%s: %s differs from the wheel RECORD" % (spec["wheel"], name))
        payload[name] = data
    src, dest = spec["licence_file"]
    data = z.read(src)
    if _record_digest(data) != record.get(src):
        raise BuildError("%s: %s differs from the wheel RECORD" % (spec["wheel"], src))
    if dest in payload:
        raise BuildError("%s: licence destination %s collides with a package file" % (spec["wheel"], dest))
    payload[dest] = data
    return payload


def build_manifest(commit, tree, files, fp_checked, wheel_counts, public_release):
    third_party = [{
        "name": "PyYAML",
        "version": pins.PYYAML_VERSION,
        "licence": "MIT",
        "dirs": ["yaml/"],
        "files": pins.PYYAML_FILES,
        "source": "pyyaml-%s wheel install, pure-Python modules and licence file checked against its RECORD; "
                  "no C extension (_yaml), so yaml.__with_libyaml__ is False" % pins.PYYAML_VERSION,
        "same_as_flagparity_build": fp_checked,
    }]
    for spec in pins.WHEELS:
        third_party.append({
            "name": spec["name"],
            "version": spec["version"],
            "licence": spec["licence"],
            "dirs": [p + "/" for p in spec["packages"]],
            "files": wheel_counts[spec["name"]],
            "source": "%s from PyPI (sha256 %s); files checked against its RECORD" % (spec["wheel"], spec["sha256"]),
            "licence_file": spec["licence_file"][1],
            "note": spec["note"],
        })
    return {
        "schema": SCHEMA,
        "source": {
            "repo": pins.DEV_REPO_LABEL,
            "commit": commit,
            "commit_state": "committed" if commit else
            "uncommitted: built from the working tree before the T-0 exception commit; rebuild with --commit",
            "grantlock_tree": tree,
        },
        "baseline": {
            "repo": pins.PUBLIC_REPO,
            "commit": pins.BASELINE_COMMIT,
            "grantlock_tree": pins.BASELINE_GRANTLOCK_TREE,
            "note": pins.BASELINE_NOTE,
        },
        "exceptions": [dict(e) for e in pins.EXCEPTIONS],
        "surfaces": pins.SURFACES,
        "public_release": public_release,
        "vendor_license": {
            "repo": pins.PUBLIC_REPO,
            "commit": pins.PUBLIC_LICENSE_COMMIT,
            "path": "LICENSE",
            "git_blob": pins.PUBLIC_LICENSE_BLOB,
            "note": "record copy of the public repository's LICENSE; the free Action's terms are EULA.md (T-8a)",
        },
        "third_party": third_party,
        "files": files,
    }


def main(argv):
    def opt(name, default=None):
        return argv[argv.index(name) + 1] if name in argv else default

    dev_repo = os.path.abspath(opt("--dev-repo", os.path.dirname(ACTION)))
    tools_root = os.path.dirname(dev_repo)
    clone = os.path.abspath(opt("--public-clone", os.path.join(tools_root, "GrantLock-public")))
    fp_manifest = opt("--fp-manifest", None)
    out = os.path.abspath(opt("--out", os.path.join(ACTION, "vendor")))
    site, wheels = opt("--pyyaml-site"), opt("--wheels")
    if site is None or wheels is None or (("--commit" in argv) == ("--worktree" in argv)):
        sys.stderr.write(__doc__)
        return 2
    sources = {}
    wheel_counts = {}
    try:
        if "--commit" in argv:
            commit, payload = read_commit(dev_repo, opt("--commit"))
        else:
            commit, payload = read_worktree(dev_repo)
        tree = check_detector(dev_repo, payload)
        for p in payload:
            sources[p] = "%s:%s" % (commit or "worktree", p)
        payload["LICENSE"] = read_license(clone)
        public_release = read_public_release(clone)
        sources["LICENSE"] = "%s@%s:LICENSE" % (pins.PUBLIC_REPO, pins.PUBLIC_LICENSE_COMMIT)
        yml, fp_checked = read_pyyaml(site, fp_manifest)
        for p in yml:
            sources[p] = "PyYAML %s wheel" % pins.PYYAML_VERSION
        payload.update(yml)
        for spec in pins.WHEELS:
            got = read_wheel(wheels, spec)
            clash = sorted(set(got) & set(payload))
            if clash:
                raise BuildError("%s collides with already vendored paths: %s" % (spec["wheel"], clash))
            for p in got:
                sources[p] = spec["wheel"]
            wheel_counts[spec["name"]] = len(got)
            payload.update(got)
    except (BuildError, OSError, KeyError, zipfile.BadZipFile) as exc:
        sys.stderr.write("build_vendor: refused: %s\n" % exc)
        return 1

    files = []
    for path in sorted(payload):
        data = payload[path]
        files.append({"path": path, "source": sources[path], "git_blob": gitobj.blob_sha1(data),
                      "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)})
    manifest = build_manifest(commit, tree, files, fp_checked, wheel_counts, public_release)

    # write to a fresh directory next to --out, then swap, so a failure never leaves a half-built vendor/
    parent = os.path.dirname(out)
    os.makedirs(parent, exist_ok=True)
    stage = tempfile.mkdtemp(prefix=".vendor-build-", dir=parent)
    try:
        for path, data in payload.items():
            dest = os.path.join(stage, *path.split("/"))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "wb") as fh:
                fh.write(data)
        with open(os.path.join(stage, "MANIFEST.json"), "w", encoding="utf-8", newline="\n") as fh:
            json.dump(manifest, fh, indent=2, sort_keys=True, ensure_ascii=False)
            fh.write("\n")
        if os.path.isdir(out):
            shutil.rmtree(out)
        os.rename(stage, out)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    counts = ", ".join("%s %d" % (k, v) for k, v in sorted(wheel_counts.items()))
    print("vendor/: %d files (grantlock %d, LICENSE 1, yaml %d, %s); source %s; grantlock tree %s"
          % (len(files), pins.GRANTLOCK_FILES, len(yml), counts, commit or "worktree (uncommitted)", tree[:12]))
    if not fp_checked:
        print("notice: FlagParity MANIFEST.sha256 not found; PyYAML checked against the wheel RECORD only")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
