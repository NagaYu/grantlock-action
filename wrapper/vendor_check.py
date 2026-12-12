"""Check 1 of BUSINESS-PHASE1-DESIGN.md §3.5: the vendored files are exactly what vendor/MANIFEST.json records.

Used by the Action before the detector (stdlib only, no git, no network). T-1 provides the functions; T-2 wires
`gate()` into the launcher so that a mismatch ends the run with exit 2 and the detector is never started (§7.3).

  check(vendor_dir)  -> list of mismatch messages (empty = OK)
  gate(vendor_dir)   -> 0 (OK) or 2 (mismatch, detector must not run); prints ::error lines on a mismatch
  python3 -E -s -B -m wrapper.vendor_check <vendor dir>   -> the same exit code

It fails when
  - MANIFEST is unreadable, has another schema, lists no files, lists a path twice or a path outside vendor/;
  - a listed file is missing or not a regular file, or its size, sha256 or git blob SHA-1 (recomputed from the
    bytes) differs from the record — one changed byte is enough;
  - vendor/ holds any file that MANIFEST does not list (MANIFEST.json aside). This includes __pycache__/ and *.pyc:
    Python reads a matching .pyc even under -B, so a planted one would run in place of the checked source;
  - vendor/grantlock/ does not recompute to source.grantlock_tree, or an exception's recorded blob is not the
    vendored file's blob (MANIFEST's own records must agree with each other; the exceptions apply in order, so for a
    file in several of them the last one's blob counts and each later one starts from the earlier one's);
  - surfaces is not a "YYYY-MM" string.
Check 2 (the vendored detector is the exception commit's tree and differs from the public baseline only in the
exception files) needs git and the development repository: tools/verify_source.py.
"""
import hashlib
import json
import os
import re
import sys

SCHEMA = "grantlock.vendor-manifest/v1"
MANIFEST_NAME = "MANIFEST.json"
EXIT_MISMATCH = 2


class VendorMismatch(Exception):
    """Raised by require(); the launcher must not start the detector."""

    def __init__(self, errors):
        super().__init__("; ".join(errors))
        self.errors = list(errors)


def blob_sha1(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def tree_sha1(blobs):
    """Git tree SHA-1 of {"a/b.py": blob sha1}; every entry is a 100644 file."""
    root = {}
    for path, sha in blobs.items():
        node = root
        parts = path.split("/")
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = sha
    return _tree(root)


def _tree(node):
    entries = []
    for name, value in node.items():
        if isinstance(value, dict):
            entries.append((name + "/", b"40000 " + name.encode() + b"\0" + bytes.fromhex(_tree(value))))
        else:
            entries.append((name, b"100644 " + name.encode() + b"\0" + bytes.fromhex(value)))
    body = b"".join(e for _, e in sorted(entries, key=lambda x: x[0].encode()))
    return hashlib.sha1(b"tree %d\0" % len(body) + body).hexdigest()


def _read(path):
    with open(path, "rb") as fh:
        return fh.read()


def check(vendor_dir):
    """Return a list of mismatch messages (empty = the vendored files are exactly the MANIFEST)."""
    errors = []
    try:
        with open(os.path.join(vendor_dir, MANIFEST_NAME), encoding="utf-8") as fh:
            manifest = json.load(fh)
    except (OSError, ValueError) as exc:
        return ["MANIFEST unreadable: %s" % exc]
    if not isinstance(manifest, dict) or manifest.get("schema") != SCHEMA:
        return ["MANIFEST schema is not %s" % SCHEMA]
    files = manifest.get("files")
    if not isinstance(files, list) or not files:
        return ["MANIFEST lists no files"]

    listed = set()
    blobs = {}
    for entry in files:
        rel = entry.get("path") if isinstance(entry, dict) else None
        if not isinstance(rel, str) or not rel or rel.startswith("/") or "\\" in rel \
                or any(part in ("", ".", "..") for part in rel.split("/")) or rel == MANIFEST_NAME:
            errors.append("MANIFEST has a bad path: %r" % (rel,))
            continue
        if rel in listed:
            errors.append("MANIFEST lists %s twice" % rel)
            continue
        listed.add(rel)
        full = os.path.join(vendor_dir, *rel.split("/"))
        if os.path.islink(full) or not os.path.isfile(full):
            errors.append("missing (or not a regular file): %s" % rel)
            continue
        data = _read(full)
        blobs[rel] = blob_sha1(data)
        if len(data) != entry.get("bytes"):
            errors.append("size differs: %s (%d, MANIFEST %r)" % (rel, len(data), entry.get("bytes")))
        if hashlib.sha256(data).hexdigest() != entry.get("sha256"):
            errors.append("sha256 differs: %s" % rel)
        if blobs[rel] != entry.get("git_blob"):
            errors.append("git blob differs: %s" % rel)

    for dirpath, dirnames, filenames in os.walk(vendor_dir):
        dirnames.sort()
        for name in list(dirnames):
            full = os.path.join(dirpath, name)
            if os.path.islink(full):
                errors.append("unexpected link: %s" % os.path.relpath(full, vendor_dir).replace(os.sep, "/"))
                dirnames.remove(name)
        for name in sorted(filenames):
            rel = os.path.relpath(os.path.join(dirpath, name), vendor_dir).replace(os.sep, "/")
            if rel != MANIFEST_NAME and rel not in listed:
                errors.append("not in MANIFEST: %s" % rel)

    # MANIFEST's records agree with each other and with the bytes
    gl = {p[len("grantlock/"):]: b for p, b in blobs.items() if p.startswith("grantlock/")}
    want_tree = (manifest.get("source") or {}).get("grantlock_tree")
    got_tree = tree_sha1(gl) if gl else None
    if got_tree != want_tree:
        errors.append("vendor/grantlock/ recomputes to tree %s, MANIFEST source.grantlock_tree %s"
                      % (got_tree, want_tree))
    # the exceptions apply in order: a file in several of them must start each from the blob the previous one
    # recorded, and the vendored file must be the last one's blob
    final = {}
    for exc in manifest.get("exceptions") or []:
        exc = exc or {}
        for path, before in sorted((exc.get("baseline_blobs") or {}).items()):
            if path in final and final[path][1] != before:
                errors.append("%s: %s starts from blob %s, but %s records %s"
                              % (exc.get("id"), path, before, final[path][0], final[path][1]))
        for path, sha in sorted((exc.get("blobs") or {}).items()):
            final[path] = (exc.get("id"), sha)
    for path, (eid, sha) in sorted(final.items()):
        if blobs.get(path) != sha:
            errors.append("%s: %s is blob %s, MANIFEST records %s" % (eid, path, blobs.get(path), sha))
    if not isinstance(manifest.get("surfaces"), str) or not re.fullmatch(r"\d{4}-\d{2}", manifest["surfaces"]):
        errors.append("MANIFEST surfaces is not YYYY-MM: %r" % (manifest.get("surfaces"),))
    return errors


def require(vendor_dir):
    """Raise VendorMismatch unless check() is clean. Returns the parsed MANIFEST on success."""
    errors = check(vendor_dir)
    if errors:
        raise VendorMismatch(errors)
    with open(os.path.join(vendor_dir, MANIFEST_NAME), encoding="utf-8") as fh:
        return json.load(fh)


def gate(vendor_dir, out=None):
    """0 when the vendored files match MANIFEST; otherwise print the mismatches and return 2 (§7.3: the detector
    is not run)."""
    out = out or sys.stdout
    errors = check(vendor_dir)
    if errors:
        for e in errors:
            out.write("::error title=GrantLock vendor check::%s\n" % e)
        out.write("vendor check: FAIL (%d mismatches); the detector is not run\n" % len(errors))
        return EXIT_MISMATCH
    out.write("vendor check: OK\n")
    return 0


def main(argv):
    if len(argv) != 1:
        sys.stderr.write("usage: python3 -E -s -B -m wrapper.vendor_check <vendor dir>\n")
        return EXIT_MISMATCH
    return gate(argv[0])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
