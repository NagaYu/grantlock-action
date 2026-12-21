"""T-1 tests (BUSINESS-PHASE1-DESIGN.md §2.3, §2.4, §3.5, §7): the skeleton's layout, the vendored copies, the two
identity checks of §3.5 (including the cases where they must fail: one changed byte, a missing or extra file, a
planted .pyc, a consistently edited MANIFEST), the generator, and the vendored detector running on vendor/ alone.

  python3 -B -m pytest action/tests -p no:cacheprovider        (from the development repository's root)
  python3 -B -m unittest discover -s action/tests -v

Tamper cases work on a temporary copy of vendor/; the real vendor/ is never written. Nothing here imports the
vendored code in-process (no __pycache__ may appear under vendor/); the vendored detector runs only in child
processes started with -S -I -B. Tests that need the development repository, the public clone, the PyYAML 6.0.3
install or the downloaded wheels skip with a reason when one is missing. The generator test needs the wheels'
directory in the environment variable GRANTLOCK_VENDOR_WHEELS.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
TESTS = os.path.dirname(os.path.abspath(__file__))
ACTION = os.path.dirname(TESTS)
DEV_REPO = os.path.dirname(ACTION)
TOOLS_ROOT = os.path.dirname(DEV_REPO)
VENDOR = os.path.join(ACTION, "vendor")
PUBLIC_CLONE = os.path.join(TOOLS_ROOT, "GrantLock-public")
FIXTURE = os.path.join(DEV_REPO, "tests", "fixtures", "repo_basic")
sys.path.insert(0, os.path.join(ACTION, "tools"))
sys.path.insert(0, ACTION)
import gitobj  # noqa: E402
import pins  # noqa: E402
import verify_source  # noqa: E402
from wrapper import vendor_check  # noqa: E402

EXC_PATHS = ["grantlock/__init__.py", "grantlock/check.py", "grantlock/cli.py", "grantlock/evidence.py",
             "grantlock/inventory.py", "grantlock/lockfile.py", "grantlock/model.py", "grantlock/parsers/common.py",
             "grantlock/parsers/compose.py", "grantlock/parsers/gha.py", "grantlock/parsers/k8s.py",
             "grantlock/parsers/mcp.py", "grantlock/parsers/terraform.py", "grantlock/policy.py", "grantlock/sarif.py",
             "grantlock/schemas.py"]   # E-1 to E-5 (E-4: 0.3.0, D-076; E-5: 0.3.1, D-080)


def _git_ok():
    return subprocess.run(["git", "-C", DEV_REPO, "cat-file", "-t", pins.BASELINE_GRANTLOCK_TREE],
                          capture_output=True).returncode == 0


def _pyyaml_site():
    try:
        import yaml  # noqa: F401  (the installed one, never vendor/yaml: vendor/ is not on sys.path)
    except ImportError:
        return None
    site = os.path.dirname(os.path.dirname(os.path.abspath(sys.modules["yaml"].__file__)))
    return site if os.path.isdir(os.path.join(site, "pyyaml-%s.dist-info" % pins.PYYAML_VERSION)) else None


def _system_deps():
    try:
        import jsonschema  # noqa: F401
        import yaml  # noqa: F401
    except ImportError:
        return False
    return True


def _manifest(vendor=VENDOR):
    with open(os.path.join(vendor, "MANIFEST.json"), encoding="utf-8") as fh:
        return json.load(fh)


def _write_manifest(vendor, m):
    with open(os.path.join(vendor, "MANIFEST.json"), "w", encoding="utf-8") as fh:
        json.dump(m, fh, indent=2, sort_keys=True)


def _flip_byte(path, offset=None):
    with open(path, "rb") as fh:
        data = bytearray(fh.read())
    i = len(data) // 2 if offset is None else offset
    data[i] ^= 0x01
    with open(path, "wb") as fh:
        fh.write(bytes(data))


def _rewrite_manifest_entry(vendor, rel):
    """Make MANIFEST "files" agree with the (tampered) bytes of rel, so that only the deeper checks can catch it."""
    m = _manifest(vendor)
    with open(os.path.join(vendor, *rel.split("/")), "rb") as fh:
        data = fh.read()
    for f in m["files"]:
        if f["path"] == rel:
            f.update(git_blob=gitobj.blob_sha1(data), sha256=hashlib.sha256(data).hexdigest(), bytes=len(data))
    _write_manifest(vendor, m)


def _run_vendored(code, cwd):
    """Run code with only the standard library and vendor/ importable (-S: no site-packages; -I: no cwd, no env)."""
    prog = "import sys; sys.path.insert(0, %r)\n" % VENDOR + code
    return subprocess.run([sys.executable, "-S", "-I", "-B", "-c", prog], cwd=cwd, capture_output=True, text=True)


class VendorCopy(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="gl-t1-")
        self.vendor = os.path.join(self.tmp, "vendor")
        shutil.copytree(VENDOR, self.vendor)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def path(self, rel):
        return os.path.join(self.vendor, *rel.split("/"))

    def fresh(self):
        shutil.rmtree(self.vendor)
        shutil.copytree(VENDOR, self.vendor)


class TestLayout(unittest.TestCase):
    def test_skeleton_files(self):
        for rel in ("action.yml", "wrapper/__init__.py", "wrapper/vendor_check.py", "tools/build_vendor.py",
                    "tools/verify_source.py", "tools/pins.py", "tools/gitobj.py",
                    "tools/run_detector_tests_vendored.py", "vendor/MANIFEST.json", "vendor/LICENSE"):
            self.assertTrue(os.path.isfile(os.path.join(ACTION, rel)), rel)

    def test_no_licence_modules_yet(self):
        # T-2 added the launcher and the free modes; Phase 2b (licence, org) is out of scope until then
        # (changed in T-2: the T-1 version asserted ["__init__.py", "vendor_check.py"])
        self.assertEqual(sorted(n for n in os.listdir(os.path.join(ACTION, "wrapper")) if n != "__pycache__"),
                         ["__init__.py", "__main__.py", "gate.py", "launcher.py", "paths.py", "render.py",
                          "surfaces.py", "vendor_check.py"])

    def test_action_yml_declares_modes_inputs_outputs(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML not installed for the test interpreter")
        with open(os.path.join(ACTION, "action.yml"), encoding="utf-8") as fh:
            doc = yaml.safe_load(fh)
        self.assertEqual(doc["runs"]["using"], "composite")
        inputs = doc["inputs"]
        self.assertEqual(set(inputs), {
            "mode", "licence-key", "sarif", "exclude-paths", "g4-annotations", "surfaces-update-g2", "fail-on",
            "on-error", "on-licence-loss", "previous-lock", "repos", "repos-file", "max-repos", "org-baseline",
            "org-policy", "org-secrets-file", "retired-repos", "previous-report", "analyzed-at",
            "require-lock", "policy-severity"})   # Action fix: A-3, A-5
        defaults = {k: v.get("default") for k, v in inputs.items()}
        self.assertEqual(defaults["require-lock"], "false")
        self.assertEqual(defaults["policy-severity"], "floor")
        self.assertEqual(defaults["mode"], "check")
        self.assertEqual(defaults["sarif"], "true")
        self.assertEqual(defaults["g4-annotations"], "aggregate")
        self.assertEqual(defaults["surfaces-update-g2"], "warn")
        self.assertEqual(defaults["on-error"], "warn")
        self.assertEqual(defaults["on-licence-loss"], "report")
        self.assertEqual(defaults["max-repos"], "200")
        self.assertEqual(defaults["org-baseline"], "grantlock-org.json")
        self.assertEqual(defaults["licence-key"], "")
        self.assertEqual(defaults["fail-on"], "")
        self.assertEqual(defaults["exclude-paths"].split(), ["**/%s/**" % d for d in (
            "fixtures", "__fixtures__", "testdata", "examples", "example", "samples", "sample", "test", "tests")])
        for mode in ("check", "scan", "lock-preview", "evidence", "org", "org-lock"):
            self.assertIn(mode, inputs["mode"]["description"])
        self.assertTrue(all(not v.get("required") for v in inputs.values()))
        self.assertEqual(set(doc["outputs"]), {
            "exit-code", "gate", "surfaces", "licence-state", "inventory-path", "findings-path", "sarif-path",
            "lock-preview-path", "evidence-dir", "org-graph-path", "org-lock-path", "org-trend-path"})
        steps = doc["runs"]["steps"]
        self.assertEqual(steps[0]["with"]["python-version"], "3.12")
        self.assertRegex(steps[0]["uses"], r"^actions/setup-python@[0-9a-f]{40}$")
        # T-2 wiring (changed in T-2: the T-1 skeleton had a second step that stopped with 2): setup-python, the
        # work directory, and the wrapper, which runs the vendor check before the detector
        self.assertEqual([s["id"] for s in steps], ["py", "init", "run"])
        self.assertIn("-E -s -B -X utf8 -m wrapper run", steps[2]["run"])
        self.assertEqual(steps[2]["working-directory"], "${{ github.action_path }}")


class TestVendorContents(unittest.TestCase):
    def test_file_groups(self):
        m = _manifest()
        paths = [f["path"] for f in m["files"]]
        self.assertEqual(paths, sorted(paths))
        groups = {}
        for p in paths:
            groups[p.split("/")[0] if "/" in p else p] = groups.get(p.split("/")[0] if "/" in p else p, 0) + 1
        self.assertEqual(groups, {"LICENSE": 1, "attr": 23, "attrs": 9, "grantlock": 21, "jsonschema": 32,
                                  "pyrsistent": 20, "yaml": 18})
        self.assertEqual(len(paths), 124)
        self.assertFalse([p for p in paths if p.endswith((".so", ".pyd", ".dll", ".dylib", ".c", ".pyc"))])
        self.assertFalse([p for p in paths if p.startswith(("jsonschema/tests/", "jsonschema/benchmarks/", "_yaml"))])
        for lic in ("yaml/LICENSE", "jsonschema/COPYING", "attrs/LICENSE", "pyrsistent/LICENSE.mit", "LICENSE"):
            self.assertIn(lic, paths)

    def test_manifest_records(self):
        m = _manifest()
        self.assertEqual(m["schema"], "grantlock.vendor-manifest/v1")
        self.assertEqual(m["surfaces"], "2026-12")
        self.assertEqual(m["baseline"]["commit"], "f454046bced6c6026dfe3b5c9f794b822aa38707")
        self.assertEqual(m["baseline"]["grantlock_tree"], "058b1bafec598115f14059b582d96d02ed83d64b")
        self.assertEqual(m["source"]["grantlock_tree"], pins.SOURCE_GRANTLOCK_TREE)
        self.assertEqual([(e["id"], e["paths"]) for e in m["exceptions"]], [
            ("E-1", ["grantlock/model.py", "grantlock/parsers/gha.py"]),
            ("E-2", ["grantlock/__init__.py"]),
            ("E-3", ["grantlock/schemas.py"]),
            ("E-4", ["grantlock/__init__.py", "grantlock/model.py", "grantlock/parsers/common.py",
                     "grantlock/parsers/compose.py", "grantlock/parsers/gha.py", "grantlock/parsers/k8s.py",
                     "grantlock/parsers/mcp.py", "grantlock/parsers/terraform.py"]),
            ("E-5", ["grantlock/__init__.py", "grantlock/check.py", "grantlock/cli.py", "grantlock/evidence.py",
                     "grantlock/inventory.py", "grantlock/lockfile.py", "grantlock/model.py",
                     "grantlock/parsers/common.py", "grantlock/parsers/compose.py", "grantlock/parsers/gha.py",
                     "grantlock/parsers/k8s.py", "grantlock/parsers/mcp.py", "grantlock/parsers/terraform.py",
                     "grantlock/policy.py", "grantlock/sarif.py"])])
        rel = m["public_release"]
        self.assertEqual((rel["commit"], rel["tag"], rel["grantlock_tree"], rel["state"]),
                         (pins.PUBLIC_RELEASE["commit"], pins.PUBLIC_RELEASE["tag"], pins.SOURCE_GRANTLOCK_TREE,
                          "released"))
        self.assertEqual([(t["name"], t["version"]) for t in m["third_party"]], [
            ("PyYAML", "6.0.3"), ("jsonschema", "4.17.3"), ("attrs", "25.4.0"), ("pyrsistent", "0.20.0")])
        self.assertTrue(m["third_party"][0]["same_as_flagparity_build"])
        if m["source"]["commit"] is None:
            self.assertTrue(m["source"]["commit_state"].startswith("uncommitted"))

    def test_no_pycache_under_vendor(self):
        for dirpath, dirnames, filenames in os.walk(VENDOR):
            self.assertNotIn("__pycache__", dirnames, dirpath)
            self.assertFalse([n for n in filenames if n.endswith((".pyc", ".pyo"))], dirpath)

    def test_manifest_is_canonical_json(self):
        with open(os.path.join(VENDOR, "MANIFEST.json"), "rb") as fh:
            raw = fh.read()
        again = (json.dumps(json.loads(raw), indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
        self.assertEqual(raw, again)


class TestCheck1(VendorCopy):
    """§3.5 check 1 (Action, before the detector): the vendored files are exactly MANIFEST."""

    def test_real_vendor_passes(self):
        self.assertEqual(vendor_check.check(VENDOR), [])
        self.assertEqual(vendor_check.require(VENDOR)["schema"], "grantlock.vendor-manifest/v1")

    def test_every_listed_file_hash(self):
        # independent recomputation, not through vendor_check
        for f in _manifest()["files"]:
            with open(os.path.join(VENDOR, *f["path"].split("/")), "rb") as fh:
                data = fh.read()
            self.assertEqual(hashlib.sha256(data).hexdigest(), f["sha256"], f["path"])
            self.assertEqual(gitobj.blob_sha1(data), f["git_blob"], f["path"])
            self.assertEqual(len(data), f["bytes"], f["path"])

    def test_tree_function_matches_gitobj(self):
        gl = {f["path"][len("grantlock/"):]: f["git_blob"] for f in _manifest()["files"]
              if f["path"].startswith("grantlock/")}
        self.assertEqual(vendor_check.tree_sha1(gl), gitobj.tree_sha1(gl))
        self.assertEqual(vendor_check.tree_sha1(gl), pins.SOURCE_GRANTLOCK_TREE)

    def test_one_byte_changed_fails(self):
        for rel in ("grantlock/schemas.py", "grantlock/model.py", "grantlock/cli.py", "yaml/scanner.py",
                    "jsonschema/validators.py", "jsonschema/schemas/draft2020-12.json", "attr/_make.py",
                    "pyrsistent/_pmap.py", "yaml/LICENSE", "LICENSE"):
            with self.subTest(rel=rel):
                self.fresh()
                self.assertEqual(vendor_check.check(self.vendor), [])
                _flip_byte(self.path(rel))
                errors = vendor_check.check(self.vendor)
                self.assertIn("sha256 differs: %s" % rel, errors)
                self.assertIn("git blob differs: %s" % rel, errors)

    def test_first_and_last_byte(self):
        for offset in (0, -1):
            with self.subTest(offset=offset):
                self.fresh()
                _flip_byte(self.path("grantlock/__init__.py"), offset)
                self.assertIn("sha256 differs: grantlock/__init__.py", vendor_check.check(self.vendor))

    def test_appended_byte_fails(self):
        with open(self.path("grantlock/cli.py"), "ab") as fh:
            fh.write(b"\n")
        errors = vendor_check.check(self.vendor)
        self.assertTrue(any(e.startswith("size differs: grantlock/cli.py") for e in errors), errors)

    def test_missing_file_fails(self):
        os.remove(self.path("pyrsistent/_pvector.py"))
        self.assertIn("missing (or not a regular file): pyrsistent/_pvector.py", vendor_check.check(self.vendor))

    def test_extra_file_fails(self):
        for rel in ("grantlock/extra.py", "referencing/__init__.py", "_yaml/__init__.py"):
            with self.subTest(rel=rel):
                self.fresh()
                os.makedirs(os.path.dirname(self.path(rel)), exist_ok=True)
                with open(self.path(rel), "w") as fh:
                    fh.write("")
                self.assertIn("not in MANIFEST: %s" % rel, vendor_check.check(self.vendor))

    def test_planted_pyc_fails(self):
        os.makedirs(self.path("jsonschema/__pycache__"))
        with open(self.path("jsonschema/__pycache__/validators.cpython-312.pyc"), "wb") as fh:
            fh.write(b"\0")
        self.assertIn("not in MANIFEST: jsonschema/__pycache__/validators.cpython-312.pyc",
                      vendor_check.check(self.vendor))

    def test_symlink_fails(self):
        target = self.path("grantlock/cli.py")
        os.remove(target)
        os.symlink(os.path.join(VENDOR, "grantlock", "cli.py"), target)
        self.assertIn("missing (or not a regular file): grantlock/cli.py", vendor_check.check(self.vendor))

    def test_manifest_hash_edited_fails(self):
        m = _manifest(self.vendor)
        m["files"][0]["sha256"] = "0" * 64
        _write_manifest(self.vendor, m)
        self.assertIn("sha256 differs: %s" % m["files"][0]["path"], vendor_check.check(self.vendor))

    def test_manifest_bad_path_and_schema(self):
        m = _manifest(self.vendor)
        m["files"].append(dict(m["files"][0], path="../outside.py"))
        _write_manifest(self.vendor, m)
        self.assertIn("MANIFEST has a bad path: '../outside.py'", vendor_check.check(self.vendor))
        m["schema"] = "other/v1"
        _write_manifest(self.vendor, m)
        self.assertEqual(vendor_check.check(self.vendor), ["MANIFEST schema is not grantlock.vendor-manifest/v1"])

    def test_manifest_internal_records_must_agree(self):
        edits = {
            "source tree": (lambda m: m["source"].update(grantlock_tree="0" * 40), "recomputes to tree"),
            "exception blob": (lambda m: m["exceptions"][2]["blobs"].update({"grantlock/schemas.py": "0" * 40}),
                               "E-3: grantlock/schemas.py is blob"),
            "chain broken": (lambda m: m["exceptions"][3]["baseline_blobs"].update({"grantlock/model.py": "0" * 40}),
                             "E-4: grantlock/model.py starts from blob " + "0" * 40 + ", but E-1 records"),
            "earlier exception's blob": (lambda m: m["exceptions"][0]["blobs"].update({"grantlock/model.py": "0" * 40}),
                                         "E-4: grantlock/model.py starts from blob"),
            "surfaces": (lambda m: m.update(surfaces="2026-12-05"), "surfaces is not YYYY-MM"),
        }
        for name, (edit, msg) in edits.items():
            with self.subTest(edit=name):
                self.fresh()
                m = _manifest(self.vendor)
                edit(m)
                _write_manifest(self.vendor, m)
                errors = vendor_check.check(self.vendor)
                self.assertTrue(any(msg in e for e in errors), errors)

    def test_tampered_detector_with_rewritten_manifest_still_fails_check1(self):
        # a consistent rewrite of "files" is caught by the recomputed tree (source.grantlock_tree)
        _flip_byte(self.path("grantlock/diff.py"))
        _rewrite_manifest_entry(self.vendor, "grantlock/diff.py")
        errors = vendor_check.check(self.vendor)
        self.assertTrue(any("recomputes to tree" in e for e in errors), errors)

    def test_gate_and_require(self):
        import io
        out = io.StringIO()
        self.assertEqual(vendor_check.gate(VENDOR, out), 0)
        self.assertEqual(out.getvalue(), "vendor check: OK\n")
        _flip_byte(self.path("grantlock/schemas.py"))
        out = io.StringIO()
        self.assertEqual(vendor_check.gate(self.vendor, out), 2)
        self.assertIn("::error title=GrantLock vendor check::sha256 differs: grantlock/schemas.py", out.getvalue())
        self.assertIn("the detector is not run", out.getvalue())
        with self.assertRaises(vendor_check.VendorMismatch) as cm:
            vendor_check.require(self.vendor)
        self.assertIn("sha256 differs: grantlock/schemas.py", cm.exception.errors)

    def test_cli_exit_codes(self):
        def run(vendor):
            return subprocess.run([sys.executable, "-E", "-s", "-B", "-m", "wrapper.vendor_check", vendor],
                                  cwd=ACTION, capture_output=True, text=True)
        ok = run(VENDOR)
        self.assertEqual((ok.returncode, ok.stdout), (0, "vendor check: OK\n"))
        _flip_byte(self.path("grantlock/model.py"))
        bad = run(self.vendor)
        self.assertEqual(bad.returncode, 2)
        self.assertIn("::error title=GrantLock vendor check::sha256 differs: grantlock/model.py", bad.stdout)
        self.assertIn("the detector is not run", bad.stdout)


@unittest.skipUnless(_git_ok(), "development repository with the baseline tree not available")
class TestCheck2(VendorCopy):
    """§3.5 check 2 (development repository): vendor/grantlock/ is the exception commit's tree and differs from the
    public baseline 058b1baf in exactly E-1, E-2 and E-3 with the recorded blobs; LICENSE as recorded."""

    def verify(self, vendor=None):
        return verify_source.verify(vendor or self.vendor, DEV_REPO, PUBLIC_CLONE)

    def test_real_vendor_passes(self):
        self.assertEqual(verify_source.verify(VENDOR, DEV_REPO, PUBLIC_CLONE), [])

    def test_tree_algorithm_matches_git(self):
        out = subprocess.run(["git", "-C", DEV_REPO, "ls-tree", "-r", pins.BASELINE_GRANTLOCK_TREE],
                             capture_output=True, text=True, check=True).stdout
        blobs = {line.split("\t")[1]: line.split()[2] for line in out.splitlines()}
        self.assertEqual(gitobj.tree_sha1(blobs), pins.BASELINE_GRANTLOCK_TREE)

    def test_baseline_difference_is_exactly_the_exceptions(self):
        # restated without verify_source: git's own listing of the baseline tree against the vendored blobs
        m = _manifest()
        gl = {f["path"][len("grantlock/"):]: f["git_blob"] for f in m["files"] if f["path"].startswith("grantlock/")}
        self.assertEqual(gitobj.tree_sha1(gl), m["source"]["grantlock_tree"])
        out = subprocess.run(["git", "-C", DEV_REPO, "ls-tree", "-r", m["baseline"]["grantlock_tree"]],
                             capture_output=True, text=True, check=True).stdout
        base = {line.split("\t")[1]: line.split()[2] for line in out.splitlines()}
        self.assertEqual(set(base), set(gl))
        changed = {"grantlock/" + p: (base[p], gl[p]) for p in gl if base[p] != gl[p]}
        # the exceptions apply in order (D-076): per path, the first before blob and the last after blob, and each
        # later exception starts from the blob the earlier one left
        want = {}
        for e in m["exceptions"]:
            for p in e["paths"]:
                if p in want:
                    self.assertEqual(e["baseline_blobs"][p], want[p][1], (e["id"], p))
                want[p] = (want[p][0] if p in want else e["baseline_blobs"][p], e["blobs"][p])
        self.assertEqual(changed, want)
        self.assertEqual(sorted(changed), EXC_PATHS)
        if m["source"]["commit"]:
            names = subprocess.run(["git", "-C", DEV_REPO, "diff", "--name-only", m["baseline"]["grantlock_tree"],
                                    m["source"]["commit"] + ":grantlock"], capture_output=True, text=True,
                                   check=True).stdout.split()
            self.assertEqual(names, [p[len("grantlock/"):] for p in EXC_PATHS])

    def test_one_byte_in_exception_file_fails(self):
        _flip_byte(self.path("grantlock/schemas.py"))
        _rewrite_manifest_entry(self.vendor, "grantlock/schemas.py")
        errors = self.verify()
        self.assertTrue(any("recomputes to tree" in e for e in errors), errors)
        self.assertTrue(any(e.startswith("E-3: vendored blob of grantlock/schemas.py") for e in errors), errors)

    def test_one_byte_in_other_file_fails(self):
        # a file outside every exception (inventory.py was one until E-5 changed it, D-080)
        _flip_byte(self.path("grantlock/diff.py"))
        _rewrite_manifest_entry(self.vendor, "grantlock/diff.py")
        self.assertIn("files differing from the baseline: %s (expected exactly %s)"
                      % (sorted(EXC_PATHS + ["grantlock/diff.py"]), EXC_PATHS), self.verify())

    def test_exception_reverted_to_baseline_fails(self):
        e3 = pins.EXCEPTIONS[2]
        base = subprocess.run(["git", "-C", DEV_REPO, "cat-file", "blob", e3["baseline_blobs"]["grantlock/schemas.py"]],
                              capture_output=True, check=True).stdout
        with open(self.path("grantlock/schemas.py"), "wb") as fh:
            fh.write(base)
        _rewrite_manifest_entry(self.vendor, "grantlock/schemas.py")
        self.assertIn("files differing from the baseline: %s (expected exactly %s)"
                      % ([p for p in EXC_PATHS if p != "grantlock/schemas.py"], EXC_PATHS), self.verify())

    def test_added_or_removed_detector_file_fails(self):
        with open(self.path("grantlock/extra.py"), "w") as fh:
            fh.write("")
        self.assertIn("against the baseline: added ['extra.py'], removed []", self.verify())
        os.remove(self.path("grantlock/extra.py"))
        os.remove(self.path("grantlock/owners.py"))
        self.assertIn("against the baseline: added [], removed ['owners.py']", self.verify())

    def test_one_byte_in_license_fails(self):
        _flip_byte(self.path("LICENSE"))
        self.assertTrue(any(e.startswith("vendor/LICENSE blob") for e in self.verify()))

    def test_manifest_records_edited_fail(self):
        edits = {
            "baseline": lambda m: m["baseline"].update(grantlock_tree="0" * 40),
            "exception blob": lambda m: m["exceptions"][0]["blobs"].update({"grantlock/model.py": "0" * 40}),
            "exception dropped": lambda m: m["exceptions"].pop(),
            "source tree": lambda m: m["source"].update(grantlock_tree="0" * 40),
            "surfaces": lambda m: m.update(surfaces="2027-03"),
            "dependency version": lambda m: m["third_party"][1].update(version="4.25.1"),
            "public release tree": lambda m: m["public_release"].update(commit="0" * 40, grantlock_tree="1" * 40),
            "public release tree only": lambda m: m["public_release"].update(grantlock_tree="1" * 40),
            "public release tag": lambda m: m["public_release"].update(tag="v0.1.0"),
            "public release cleared": lambda m: m["public_release"].update(commit=None, tag=None),
        }
        for name, edit in edits.items():
            with self.subTest(edit=name):
                self.fresh()
                m = _manifest(self.vendor)
                edit(m)
                _write_manifest(self.vendor, m)
                self.assertNotEqual(self.verify(), [])

    def test_cli_exit_codes(self):
        def run(vendor):
            return subprocess.run([sys.executable, "-I", "-B", os.path.join(ACTION, "tools", "verify_source.py"),
                                   "--vendor", vendor, "--dev-repo", DEV_REPO], capture_output=True, text=True)
        ok = run(VENDOR)
        self.assertEqual(ok.returncode, 0, ok.stdout)
        self.assertIn("source identity: OK", ok.stdout)
        _flip_byte(self.path("grantlock/__init__.py"))
        bad = run(self.vendor)
        self.assertEqual(bad.returncode, 1)
        self.assertIn("source identity: FAIL", bad.stdout)


class TestVendoredRuntime(unittest.TestCase):
    """The vendored detector runs on the standard library and vendor/ alone (-S -I), with jsonschema 4.17.3."""

    def setUp(self):
        self.cwd = tempfile.mkdtemp(prefix="gl-t1-cwd-")   # empty working directory, as the launcher will use

    def tearDown(self):
        shutil.rmtree(self.cwd)
        for dirpath, dirnames, _ in os.walk(VENDOR):
            self.assertNotIn("__pycache__", dirnames, dirpath)

    def test_imports_come_from_vendor_only(self):
        res = _run_vendored(
            "import os, grantlock, yaml, jsonschema, attr, pyrsistent\n"
            "for m in (grantlock, yaml, jsonschema, attr, pyrsistent): print(m.__name__, os.path.dirname(m.__file__))\n"
            "print('libyaml', yaml.__with_libyaml__, 'version', grantlock.__version__)\n"
            "import importlib.util as u\n"
            "print('absent', [n for n in ('referencing', 'rpds', '_yaml', 'pvectorc') if u.find_spec(n) is None])\n",
            self.cwd)
        self.assertEqual(res.returncode, 0, res.stderr)
        lines = res.stdout.splitlines()
        for line in lines[:5]:
            name, where = line.split(" ", 1)
            self.assertEqual(where, os.path.join(VENDOR, name), line)
        self.assertEqual(lines[5], "libyaml False version 0.3.1")
        self.assertEqual(lines[6], "absent ['referencing', 'rpds', '_yaml', 'pvectorc']")

    def test_nested_refs_validate_under_4_17_3(self):
        if not os.path.isdir(FIXTURE):
            self.skipTest("needs the development repository's tests/fixtures/repo_basic (not part of the Action "
                          "repository)")
        # the U-3 failure (BUSINESS-PHASE2-1 §3): nested $ref under a urn: $id; fixed by E-3 (example.invalid $id)
        res = _run_vendored(
            "import copy, grantlock\nfrom grantlock import schemas\n"
            "inv = grantlock.scan(%r)\nschemas.validate(inv, schemas.DOC_INVENTORY)\n"
            "bad = copy.deepcopy(inv); bad['entries'][0]['component']['kind'] = 'x'\n"
            "print(schemas.validation_errors(bad, schemas.DOC_INVENTORY)[0].split(':')[0])\n" % FIXTURE, self.cwd)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.strip(), "entries/0/component/kind")

    @unittest.skipUnless(_system_deps(), "the test interpreter has no PyYAML / jsonschema of its own")
    def test_cli_output_matches_the_development_detector(self):
        if not (os.path.isdir(FIXTURE) and os.path.isdir(os.path.join(DEV_REPO, "grantlock"))):
            self.skipTest("needs the development repository's grantlock/ and tests/fixtures/repo_basic (not part of "
                          "the Action repository)")
        # a small I-1: the vendored detector + vendored deps writes the same bytes as the development repository's
        # detector + the interpreter's own deps (the full corpus comparison is in BUSINESS-PHASE2-1)
        outs = {}
        for name, extra in (("vendor", ["-S"]), ("dev", [])):
            od = os.path.join(self.cwd, name)
            os.makedirs(od)
            root = VENDOR if name == "vendor" else DEV_REPO
            prog = ("import sys; sys.path.insert(0, %r)\nfrom grantlock.cli import main\nrc = []\n"
                    "for a in %r: rc.append(main(a))\nprint(rc)\n") % (root, [
                        ["scan", "--repo", FIXTURE, "--output", od + "/scan.json"],
                        ["lock", "--repo", FIXTURE, "--lockfile", od + "/lock.json"],
                        ["check", "--repo", FIXTURE, "--lockfile", od + "/lock.json", "--format", "json",
                         "--output", od + "/check.json"],
                        ["check", "--repo", FIXTURE, "--lockfile", od + "/lock.json", "--format", "sarif",
                         "--output", od + "/check.sarif"],
                        ["evidence", "--repo", FIXTURE, "--lockfile", od + "/lock.json", "--output-dir", od + "/ev"]])
            res = subprocess.run([sys.executable] + extra + ["-I", "-B", "-c", prog], cwd=self.cwd,
                                 capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(res.stdout.splitlines()[-1], "[0, 0, 0, 0, 0]")
            got = {"stdout": res.stdout.replace(od, "<out>").encode()}
            for dirpath, _, files in os.walk(od):
                for f in files:
                    with open(os.path.join(dirpath, f), "rb") as fh:
                        got[os.path.relpath(os.path.join(dirpath, f), od)] = fh.read()
            outs[name] = got
        self.assertEqual(len(outs["vendor"]), 7)   # 6 files + stdout
        self.assertEqual(outs["vendor"], outs["dev"])


@unittest.skipUnless(_git_ok() and os.path.isdir(PUBLIC_CLONE) and _pyyaml_site()
                     and os.path.isdir(os.environ.get("GRANTLOCK_VENDOR_WHEELS", "")),
                     "needs the development repository, ../GrantLock-public, the PyYAML 6.0.3 install and "
                     "GRANTLOCK_VENDOR_WHEELS (the directory of the three pinned wheels)")
class TestGenerator(unittest.TestCase):
    """MANIFEST.json is generated, not hand-written: a rebuild reproduces vendor/ byte for byte."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="gl-t1-build-")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def build(self, src, out):
        return subprocess.run([sys.executable, "-I", "-B", os.path.join(ACTION, "tools", "build_vendor.py")] + src +
                              ["--pyyaml-site", _pyyaml_site(), "--wheels", os.environ["GRANTLOCK_VENDOR_WHEELS"],
                               "--out", out], capture_output=True, text=True)

    @staticmethod
    def snapshot(root):
        got = {}
        for dirpath, _, filenames in os.walk(root):
            for n in filenames:
                full = os.path.join(dirpath, n)
                with open(full, "rb") as fh:
                    got[os.path.relpath(full, root)] = fh.read()
        return got

    def test_rebuild_is_byte_identical(self):
        m = _manifest()
        out = os.path.join(self.tmp, "vendor")
        res = self.build(["--commit", m["source"]["commit"]] if m["source"]["commit"] else ["--worktree"], out)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.snapshot(out), self.snapshot(VENDOR))

    def test_refuses_the_baseline_and_leaves_out_untouched(self):
        out = os.path.join(self.tmp, "vendor")
        shutil.copytree(VENDOR, out)
        before = self.snapshot(out)
        # a development commit that holds the baseline tree: the first exception commit's parent (v0.2.0) was one;
        # since 0.3.0 (D-076) the source commit's parent is not, so 783a677 (pins.py: "783a677:grantlock") is used
        src = _manifest()["source"]["commit"]
        head = None
        for cand in ([(src + "^") if src else "HEAD"] + ["783a677"]):
            res = subprocess.run(["git", "-C", DEV_REPO, "rev-parse", cand, cand + ":grantlock"], capture_output=True,
                                 text=True)
            lines = res.stdout.split()
            if res.returncode == 0 and len(lines) == 2 and lines[1] == pins.BASELINE_GRANTLOCK_TREE:
                head = lines[0]
                break
        if head is None:
            self.skipTest("no development commit holding the baseline tree")
        res = self.build(["--commit", head], out)
        self.assertEqual(res.returncode, 1)
        self.assertIn("grantlock/ is tree %s, expected %s" % (pins.BASELINE_GRANTLOCK_TREE, pins.SOURCE_GRANTLOCK_TREE),
                      res.stderr)
        self.assertEqual(self.snapshot(out), before)


if __name__ == "__main__":
    unittest.main()
