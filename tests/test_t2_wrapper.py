"""T-2 tests (BUSINESS-PHASE1-DESIGN.md §2.1, §2.3, §3.3, §7.1, §7.3, §10; I-1, I-3): the launcher, the vendor check
wiring, the four free modes, the exit-code table, the first-run defaults, and byte identity of the verdict JSON with
the public CLI (the exception commit; since 0.3.1, D-080, 062e2dd; 0.3.0 was 35e0a5e) run directly.

  python3 -B -m pytest action/tests -p no:cacheprovider        (from the development repository's root)

The wrapper runs in child processes as action.yml runs it (`<python> -E -s -B -X utf8 -m wrapper run --work DIR`, cwd = the
action directory), with Python 3.12 when `python3.12` is on PATH (the Action's version), else this interpreter.
Some tests call wrapper.__main__.run in-process with a fake detector runner (internal errors cannot be produced
with the real detector). GRANTLOCK_ACTION_DIR selects another copy of the action directory: tools/mutants.py uses it
to check that broken wrappers fail these tests. The reference CLI is `python3 -m grantlock` from the exception
commit's grantlock/ (git archive), with this interpreter's PyYAML and jsonschema; those tests skip when git, the
commit or the packages are missing.
"""
import ast
import copy
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
TESTS = os.path.dirname(os.path.abspath(__file__))
ACTION = os.path.abspath(os.environ.get("GRANTLOCK_ACTION_DIR") or os.path.dirname(TESTS))
DEV_REPO = os.path.dirname(os.path.dirname(TESTS))
VENDOR = os.path.join(ACTION, "vendor")
EXCEPTION_COMMIT = "062e2dd14539edd2dd0fbe91a9c2ee58fe116326"   # 0.3.1 (D-080); 0.3.0 was 35e0a5e, v0.2.0 c492649
BASELINE_TREE = "058b1bafec598115f14059b582d96d02ed83d64b"
SOURCE_TREE = "fabfd77b9290b9c8827754f460c2a1fb5d94e49f"   # 0.3.0 was bc491019, v0.2.0 aa805d3d
PY = shutil.which("python3.12") or sys.executable
sys.path.insert(0, ACTION)
from wrapper import __main__ as wmain  # noqa: E402
from wrapper import gate, launcher, paths, render, surfaces  # noqa: E402

NEW_KEYS = ("artifact-metadata", "attestations", "code-quality", "copilot-requests", "vulnerability-alerts")
README_LINE = ("After your first `grantlock lock`, pull requests fail only when they introduce a new critical change "
               "(a new or widened production identity). Existing state is reported as warnings.")

# ---------------------------------------------------------------------------------------------------------------
# trees
# ---------------------------------------------------------------------------------------------------------------
CI = """name: CI
on: [pull_request]
permissions:
  contents: read
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - run: echo ${{ secrets.CI_TOKEN }}
"""
PROD_WF = """name: Deploy
on:
  push:
    branches: [main]
permissions:
  contents: read
jobs:
  deploy:
    runs-on: ubuntu-latest
    environment: production
    steps:
      - run: echo ${{ secrets.PROD_DEPLOY_KEY }}
"""
FIXTURE_MCP = ('{"mcpServers": {"prod-db": {"command": "npx", "args": ["db-mcp"], '
               '"env": {"PROD_DB_TOKEN": "${PROD_DB_TOKEN}"}}}}\n')
RELEASE = """name: Release
on:
  push:
    branches: [main]
permissions: %s
jobs:
  publish-prod:
    runs-on: ubuntu-latest
    environment: production
    steps:
      - run: echo ${{ secrets.PROD_TOKEN }}
"""
EXPLICIT = """name: Release
on:
  push:
    branches: [main]
permissions:
  contents: read
  copilot-requests: write
jobs:
  publish-prod:
    runs-on: ubuntu-latest
    environment: production
    steps:
      - run: echo hi
"""


def write_tree(root, files):
    for rel, text in files.items():
        p = os.path.join(root, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)


def vdetect(args, cwd=None):
    """The vendored detector through the launcher (test helper; never the wrapper under test)."""
    return subprocess.run([PY, "-E", "-s", "-B", "-c", launcher.LAUNCHER, VENDOR] + args, capture_output=True,
                          cwd=cwd or tempfile.gettempdir())


def vlock(root):
    p = vdetect(["lock", "--repo", root])
    assert p.returncode == 0, p.stderr


def edit_lock(root, fn):
    p = os.path.join(root, "grantlock.json")
    with open(p, encoding="utf-8") as fh:
        d = json.load(fh)
    for e in d["entries"]:
        fn(e)
    with open(p, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(d, indent=2, sort_keys=True) + "\n")


def strip_new_keys(extra=()):
    def fn(e):
        if e["scope_source"] in ("read-all", "write-all"):
            e["scopes"] = sorted([s for s in e["scopes"] if s.split(":")[0] not in NEW_KEYS + tuple(extra)]
                                 + ["repository-projects:read"])
    return fn


def snapshot(root):
    out = {}
    for d, _, fs in os.walk(root):
        for f in fs:
            p = os.path.join(d, f)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, root)] = hashlib.sha256(fh.read()).hexdigest()
    return out


class Trees:
    """Built once per module; each test copies what it changes."""

    def __init__(self, base):
        self.base = base

    def make(self, name, files, lock=True, after=None, lock_edit=None):
        root = os.path.join(self.base, name)
        write_tree(root, files)
        if lock:
            vlock(root)
            if lock_edit:
                edit_lock(root, lock_edit)
        if after:
            write_tree(root, after)
        return root


T = None
TMP = None


def missing_dev_files(*rels):
    """T-12: the Action repository holds action/ only. A test that reads the development repository (design,
    DECISIONS, bench, the detector's fixtures, its git objects) is skipped with this reason when they are absent."""
    gone = [r for r in rels if not os.path.exists(os.path.join(DEV_REPO, r))]
    return ("needs the development repository's %s (not part of the Action repository)" % ", ".join(gone)) if gone \
        else None


def setUpModule():
    global T, TMP
    TMP = tempfile.mkdtemp(prefix="grantlock-t2-")
    t = Trees(os.path.join(TMP, "trees"))
    T = {
        # locked, nothing changed
        "clean": t.make("clean", {".github/workflows/ci.yml": CI}),
        # locked, then a new production identity: G7 critical
        "critical": t.make("critical", {".github/workflows/ci.yml": CI},
                           after={".github/workflows/deploy.yml": PROD_WF}),
        # locked, then a new production identity under tests/fixtures/ only (§10 exclude-paths)
        "fixture": t.make("fixture", {".github/workflows/ci.yml": CI},
                          after={"tests/fixtures/prod/.mcp.json": FIXTURE_MCP}),
        # the same file under bench/ (not a default name)
        "bench": t.make("bench", {".github/workflows/ci.yml": CI},
                        after={"bench/cases/prod/.mcp.json": FIXTURE_MCP}),
        # a lock made with the v1 table on a read-all / write-all workflow (§3.3)
        "su_read": t.make("su_read", {".github/workflows/release.yml": RELEASE % "read-all"},
                          lock_edit=strip_new_keys()),
        "su_write": t.make("su_write", {".github/workflows/release.yml": RELEASE % "write-all"},
                           lock_edit=strip_new_keys()),
        # read-all, but the lock also lacks an old key: not a surfaces-update G2
        "su_mixed": t.make("su_mixed", {".github/workflows/release.yml": RELEASE % "read-all"},
                           lock_edit=strip_new_keys(extra=("contents",))),
        # an explicit copilot-requests: write added after the lock: an ordinary G2
        "explicit": t.make("explicit", {".github/workflows/release.yml": EXPLICIT.replace(
            "  copilot-requests: write\n", "")}, after={".github/workflows/release.yml": EXPLICIT}),
        # non-ASCII names in the verdict (a re-serialised JSON would differ: the CLI writes ensure_ascii=False)
        "unicode": t.make("unicode", {".github/workflows/ci.yml": CI.replace("name: CI", "name: テスト CI")},
                          after={".github/workflows/deploy.yml": PROD_WF.replace("name: Deploy", "name: 本番デプロイ")
                                 .replace("deploy:\n", "デプロイ-prod:\n")}),
        # no lock (first run)
        "nolock": t.make("nolock", {".github/workflows/ci.yml": CI, ".github/workflows/deploy.yml": PROD_WF},
                         lock=False),
        # CODEOWNERS covers one workflow: owners are not all missing
        "owned": t.make("owned", {".github/workflows/ci.yml": CI, ".github/CODEOWNERS":
                                  "/.github/workflows/ci.yml @org/ci\n"},
                        after={".github/workflows/deploy.yml": PROD_WF}),
    }
    T["badpolicy"] = t.make("badpolicy", {".github/workflows/ci.yml": CI},
                            after={"grantlock.policy.json": '{"production_patterns": ["("]}\n'})
    T["badlock"] = t.make("badlock", {".github/workflows/ci.yml": CI}, lock=False,
                          after={"grantlock.json": "{not json\n"})


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


# ---------------------------------------------------------------------------------------------------------------
# running the wrapper
# ---------------------------------------------------------------------------------------------------------------
INPUT_ENV = {"mode": "GL_MODE", "sarif": "GL_SARIF", "exclude-paths": "GL_EXCLUDE_PATHS",
             "g4-annotations": "GL_G4_ANNOTATIONS", "surfaces-update-g2": "GL_SURFACES_UPDATE_G2",
             "fail-on": "GL_FAIL_ON", "on-error": "GL_ON_ERROR", "on-licence-loss": "GL_ON_LICENCE_LOSS",
             "previous-lock": "GL_PREVIOUS_LOCK"}
ACTION_DEFAULTS = {"mode": "check", "sarif": "true", "exclude-paths": "\n".join(paths.DEFAULT) + "\n",
                   "g4-annotations": "aggregate", "surfaces-update-g2": "warn", "fail-on": "", "on-error": "warn",
                   "on-licence-loss": "report", "previous-lock": ""}


class Result:
    def __init__(self, code, stdout, outputs, summary, work):
        self.code, self.stdout, self.outputs, self.summary, self.work = code, stdout, outputs, summary, work

    def annotations(self, level=None):
        return [l for l in self.stdout.splitlines()
                if re.match(r"^::(error|warning|notice)", l) and (level is None or l.startswith("::%s" % level))]

    def read(self, key):
        with open(self.outputs[key], "rb") as fh:
            return fh.read()

    def out_files(self):
        out = os.path.join(self.work, "out")
        return sorted(os.path.relpath(os.path.join(d, f), out) for d, _, fs in os.walk(out) for f in fs)


def action_env(tree, inputs=None, licence_key=""):
    """The environment action.yml gives the wrapper: every input set (defaults as in action.yml)."""
    vals = dict(ACTION_DEFAULTS)
    vals.update(inputs or {})
    env = {"PATH": os.environ.get("PATH", ""), "HOME": os.environ.get("HOME", "")}
    for k, v in vals.items():
        env[INPUT_ENV[k]] = v
    env["GL_LICENCE_KEY_GIVEN"] = "true" if licence_key else "false"
    if tree is not None:
        env["GITHUB_WORKSPACE"] = tree
    return env


def run_wrapper(tree, inputs=None, action_dir=None, env_extra=None, licence_key=""):
    work = tempfile.mkdtemp(prefix="work-", dir=TMP)
    env = action_env(tree, inputs, licence_key)
    env["GITHUB_OUTPUT"] = os.path.join(work, "gh-output")
    env["GITHUB_STEP_SUMMARY"] = os.path.join(work, "gh-summary")
    env.update(env_extra or {})
    p = subprocess.run([PY, "-E", "-s", "-B", "-X", "utf8", "-m", "wrapper", "run", "--work", work], cwd=action_dir or ACTION,
                       env=env, capture_output=True)
    outputs = {}
    if os.path.exists(env["GITHUB_OUTPUT"]):
        with open(env["GITHUB_OUTPUT"], encoding="utf-8") as fh:
            for line in fh:
                k, _, v = line.rstrip("\n").partition("=")
                outputs[k] = v
    summary = ""
    if os.path.exists(env["GITHUB_STEP_SUMMARY"]):
        with open(env["GITHUB_STEP_SUMMARY"], encoding="utf-8") as fh:
            summary = fh.read()
    return Result(p.returncode, p.stdout.decode("utf-8", "replace") + p.stderr.decode("utf-8", "replace"),
                  outputs, summary, work)


def run_inproc(tree, inputs=None, runner=None):
    work = tempfile.mkdtemp(prefix="work-", dir=TMP)
    env = action_env(tree, inputs)
    buf = io.StringIO()
    code = wmain.run(work, env, runner=runner or launcher.run, python=PY, out=buf)
    return code, buf.getvalue()


# ---------------------------------------------------------------------------------------------------------------
# reference: the public CLI (exception commit) run directly
# ---------------------------------------------------------------------------------------------------------------
REF = None


def reference_dir():
    global REF
    if REF is not None:
        return REF or None
    REF = ""
    try:
        import jsonschema  # noqa: F401
        import yaml  # noqa: F401
    except ImportError:
        return None
    t = subprocess.run(["git", "-C", DEV_REPO, "rev-parse", EXCEPTION_COMMIT + ":grantlock"], capture_output=True,
                       text=True)
    if t.returncode != 0 or t.stdout.strip() != SOURCE_TREE:
        return None
    d = os.path.join(TMP, "public-cli")
    os.makedirs(d)
    arc = subprocess.run(["git", "-C", DEV_REPO, "archive", EXCEPTION_COMMIT, "grantlock"], capture_output=True)
    if arc.returncode != 0:
        return None
    subprocess.run(["tar", "-x", "-C", d], input=arc.stdout, check=True)
    REF = d
    return d


def ref_cli(tree, args):
    """`python3 -m grantlock <cmd> --repo <tree root> ...` at the tree root (I-1's reference form)."""
    env = dict(os.environ)
    env["PYTHONPATH"] = REF
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run([sys.executable, "-m", "grantlock"] + args[:1] + ["--repo", tree] + args[1:],
                          cwd=tree, env=env, capture_output=True)


def needs_ref(test):
    def wrapped(self):
        if reference_dir() is None:
            self.skipTest("git, the exception commit or PyYAML/jsonschema for the reference CLI is missing")
        return test(self)
    wrapped.__name__ = test.__name__
    return wrapped


# ===============================================================================================================
class TestLauncher(unittest.TestCase):
    """§2.3 (1) (2): empty temporary cwd, absolute --repo, sys.path[0] replaced before anything is imported."""

    def fake_vendor(self):
        v = os.path.join(tempfile.mkdtemp(dir=TMP), "vendor")
        write_tree(v, {"grantlock/__init__.py": "", "grantlock/cli.py": (
            "import json, os, sys\n"
            "def main(argv):\n"
            "    sys.stdout.write(json.dumps({'path': sys.path, 'cwd': os.getcwd(), 'ls': os.listdir('.'),\n"
            "        'argv': argv, 'gl': sorted(k for k in os.environ if k.startswith('GL_')),\n"
            "        'flags': [sys.flags.ignore_environment, sys.flags.no_user_site, sys.flags.dont_write_bytecode,\n"
            "                  sys.flags.isolated]}))\n"
            "    return 0\n")})
        return v

    def test_command_shape(self):
        cmd = launcher.command("py", "vendor", ["scan", "--repo", "/abs"])
        self.assertEqual(cmd[:7], ["py", "-E", "-s", "-B", "-X", "utf8", "-c"])
        self.assertNotIn("-I", cmd)
        self.assertEqual(cmd[8], os.path.abspath("vendor"))
        self.assertTrue(launcher.LAUNCHER.startswith("import sys; v = sys.argv.pop(1); sys.path[0] = v; "))
        self.assertNotIn('"', launcher.LAUNCHER)
        self.assertNotIn("\\", launcher.LAUNCHER)

    def test_cwd_and_sys_path(self):
        v = self.fake_vendor()
        tree = T["clean"]
        res = launcher.run(v, ["scan", "--repo", tree], python=PY,
                           environ={"PATH": os.environ.get("PATH", ""), "GL_SECRET": "x", "GL_MODE": "check"},
                           temp_parent=TMP)
        self.assertEqual(res["code"], 0, res["stderr"])
        d = json.loads(res["stdout"])
        self.assertEqual(d["path"][0], os.path.abspath(v))
        self.assertNotIn("", d["path"])
        self.assertFalse(any(p == tree or p.startswith(tree + os.sep) for p in d["path"]))
        self.assertFalse(any(os.path.realpath(p) == os.path.realpath(d["cwd"]) for p in d["path"] if p))
        self.assertNotEqual(os.path.realpath(d["cwd"]), os.path.realpath(tree))
        self.assertEqual(d["ls"], [])
        self.assertFalse(os.path.exists(res["cwd"]), "the temporary working directory is removed")
        self.assertEqual(d["argv"], ["scan", "--repo", tree])
        self.assertEqual(d["gl"], [])
        self.assertEqual(d["flags"][:3], [1, 1, 1])
        self.assertEqual(d["flags"][3], 0)

    def test_wrapper_passes_absolute_repo(self):
        seen = []

        def spy(vendor, args, **kw):
            seen.append(list(args))
            return launcher.run(vendor, args, **kw)
        rel = os.path.relpath(T["clean"])
        code, _ = run_inproc(rel, {"mode": "scan"}, runner=spy)
        self.assertEqual(code, 0)
        self.assertEqual(seen[0][:2], ["scan", "--repo"])
        self.assertTrue(os.path.isabs(seen[0][2]))
        self.assertEqual(seen[0][2], os.path.abspath(rel))

    def test_planted_modules_in_tree_are_not_imported(self):
        tree = os.path.join(TMP, "planted")
        shutil.copytree(T["clean"], tree)
        marker = os.path.join(TMP, "planted-marker")
        bomb = "open(%r, 'a').write(__name__ + '\\n')\n" % marker
        write_tree(tree, {"yaml.py": bomb, "json.py": bomb, "jsonschema.py": bomb, "argparse.py": bomb,
                          "grantlock/__init__.py": bomb, "grantlock/cli.py": bomb + "def main(a): return 0\n"})
        r = run_wrapper(tree)
        self.assertEqual(r.code, 0, r.stdout)
        self.assertFalse(os.path.exists(marker), "a module from the input tree was imported")
        self.assertTrue(r.outputs["findings-path"])


class TestWindowsStdio(unittest.TestCase):
    """T-12 (GitHub's Windows runner): with -E, Windows gave the detector a cp1252, CRLF stdout. A non-ASCII name made
    `scan` fail (UnicodeEncodeError), so the gate passed with on-error: warn, and the stdout files had CRLF. Both are
    reproduced here: a non-UTF-8 locale for the code page, and stdout set to CRLF before the launcher for text mode.
    Each test first shows that the reproduction fails without the fix (a control), then that the fix gives the bytes
    of a normal run."""
    LOCALE = "en_US.ISO8859-1"

    def scan(self, cmd, env_extra=None):
        env = dict(os.environ)
        env.update(env_extra or {})
        return subprocess.run(cmd, capture_output=True, env=env, cwd=tempfile.gettempdir())

    def args(self):
        return ["scan", "--repo", T["unicode"]]

    def test_non_utf8_locale(self):
        env = {"LC_ALL": self.LOCALE, "LANG": self.LOCALE}
        probe = subprocess.run([PY, "-E", "-c", "import sys; print(sys.stdout.encoding)"], capture_output=True,
                               text=True, env=dict(os.environ, **env))
        if probe.stdout.strip().lower().replace("-", "") not in ("iso88591", "latin1"):
            self.skipTest("locale %s is not available here (stdout encoding %r)" % (self.LOCALE, probe.stdout.strip()))
        normal = self.scan(launcher.command(PY, VENDOR, self.args()))
        self.assertEqual(normal.returncode, 0, normal.stderr)
        self.assertIn("テスト".encode("utf-8"), normal.stdout)
        without = [a for a in launcher.command(PY, VENDOR, self.args()) if a not in ("-X", "utf8")]
        control = self.scan(without, env)
        self.assertNotEqual(control.returncode, 0, "control: the locale does not reproduce the Windows failure")
        self.assertIn(b"UnicodeEncodeError", control.stderr)
        fixed = self.scan(launcher.command(PY, VENDOR, self.args()), env)
        self.assertEqual(fixed.returncode, 0, fixed.stderr)
        self.assertEqual(fixed.stdout, normal.stdout)

    def test_crlf_stdout(self):
        crlf = "import sys; sys.stdout.reconfigure(newline=chr(13) + chr(10)); "
        cmd = launcher.command(PY, VENDOR, self.args())
        i = cmd.index("-c") + 1
        normal = self.scan(cmd)
        self.assertNotIn(b"\r\n", normal.stdout)
        control_launcher = launcher.LAUNCHER.replace("sys.stdout.reconfigure(newline=chr(10)); ", "")
        self.assertNotEqual(control_launcher, launcher.LAUNCHER)
        control = self.scan(cmd[:i] + [crlf + control_launcher] + cmd[i + 1:])
        self.assertIn(b"\r\n", control.stdout, "control: CRLF was not reproduced")
        fixed = self.scan(cmd[:i] + [crlf + launcher.LAUNCHER] + cmd[i + 1:])
        self.assertEqual(fixed.returncode, 0, fixed.stderr)
        self.assertEqual(fixed.stdout, normal.stdout)

    def test_wrapper_gate_under_non_utf8_locale(self):
        """The whole wrapper as action.yml runs it: the unicode tree's G7 still fails the gate (exit 1)."""
        env = {"LC_ALL": self.LOCALE, "LANG": self.LOCALE}
        probe = subprocess.run([PY, "-E", "-c", "import sys; print(sys.stdout.encoding)"], capture_output=True,
                               text=True, env=dict(os.environ, **env))
        if probe.stdout.strip().lower().replace("-", "") not in ("iso88591", "latin1"):
            self.skipTest("locale %s is not available here" % self.LOCALE)
        r = run_wrapper(T["unicode"], env_extra=env)
        self.assertEqual(r.code, 1, r.stdout)
        self.assertNotIn("internal error", r.stdout)


class TestVendorCheckWiring(unittest.TestCase):
    """§3.5, §7.3: a MANIFEST mismatch exits 2 and the detector is never started."""

    def copy_action(self):
        d = os.path.join(tempfile.mkdtemp(dir=TMP), "action")
        shutil.copytree(ACTION, d, ignore=shutil.ignore_patterns("tests", "tools", "__pycache__"))
        return d

    def assert_not_run(self, d, marker):
        r = run_wrapper(T["critical"], action_dir=d)
        self.assertEqual(r.code, 2, r.stdout)
        self.assertEqual(r.outputs["exit-code"], "2")
        self.assertIn("vendor check", r.stdout)
        self.assertEqual(r.out_files(), [])
        self.assertFalse(os.path.exists(marker), "the detector ran")
        self.assertEqual(r.outputs["surfaces"], "")
        return r

    def test_one_changed_byte(self):
        d = self.copy_action()
        marker = os.path.join(TMP, "vc-marker-1")
        p = os.path.join(d, "vendor", "grantlock", "cli.py")
        with open(p, "a", encoding="utf-8") as fh:
            fh.write("open(%r, 'w').write('ran')\n" % marker)
        self.assert_not_run(d, marker)

    def test_planted_pyc(self):
        d = self.copy_action()
        os.makedirs(os.path.join(d, "vendor", "grantlock", "__pycache__"))
        with open(os.path.join(d, "vendor", "grantlock", "__pycache__", "cli.cpython-312.pyc"), "wb") as fh:
            fh.write(b"\0" * 16)
        self.assert_not_run(d, os.path.join(TMP, "vc-marker-2"))

    def test_not_covered_by_on_error(self):
        d = self.copy_action()
        os.remove(os.path.join(d, "vendor", "yaml", "error.py"))
        r = run_wrapper(T["clean"], {"on-error": "warn"}, action_dir=d)
        self.assertEqual(r.code, 2)

    def test_intact_copy_runs(self):
        r = run_wrapper(T["clean"], action_dir=self.copy_action())
        self.assertEqual(r.code, 0, r.stdout)
        self.assertIn("vendor/MANIFEST.json verified", r.summary)


class TestModes(unittest.TestCase):
    """§7.1."""

    def test_check_with_lock_critical(self):
        r = run_wrapper(T["critical"])
        self.assertEqual(r.code, 1, r.stdout)
        self.assertEqual(r.outputs["exit-code"], "1")
        self.assertEqual(r.outputs["gate"], "fail")
        self.assertEqual(r.outputs["surfaces"], "surfaces@2026-12")
        self.assertEqual(r.out_files(), ["grantlock-findings.json", "grantlock-inventory.json", "grantlock.sarif"])
        f = json.loads(r.read("findings-path"))
        self.assertEqual(f["document"], "grantlock.findings")
        self.assertEqual(json.loads(r.read("sarif-path"))["version"], "2.1.0")
        self.assertTrue(any("G7 (critical)" in a for a in r.annotations("error")))
        self.assertIn("**Gate: FAIL**", r.summary)
        self.assertEqual(r.outputs["lock-preview-path"], "")
        self.assertEqual(r.outputs["licence-state"], "")

    def test_check_clean(self):
        r = run_wrapper(T["clean"])
        self.assertEqual((r.code, r.outputs["gate"]), (0, "pass"), r.stdout)

    def test_check_sarif_false(self):
        r = run_wrapper(T["critical"], {"sarif": "false"})
        self.assertEqual(r.code, 1)
        self.assertEqual(r.outputs["sarif-path"], "")
        self.assertNotIn("grantlock.sarif", r.out_files())

    def test_check_without_lock_is_first_run(self):
        before = snapshot(T["nolock"])
        r = run_wrapper(T["nolock"])
        self.assertEqual(r.code, 0, r.stdout)
        self.assertEqual(r.outputs["exit-code"], "0")
        self.assertEqual(r.outputs["gate"], "")
        self.assertEqual(r.out_files(), ["grantlock-inventory.json", "lock-preview/grantlock.json"])
        self.assertEqual(json.loads(r.read("lock-preview-path"))["document"], "grantlock.lock")
        self.assertEqual(r.outputs["findings-path"], "")
        self.assertIn(README_LINE, r.summary)
        self.assertIn("Commit it as `grantlock.json`", r.summary)
        # Action fix (A-3): a warning, which also says that a removed lock looks the same
        self.assertTrue(any("first run" in a and "require-lock: true" in a for a in r.annotations("warning")))
        self.assertEqual(snapshot(T["nolock"]), before, "the working tree was written")

    def test_scan(self):
        r = run_wrapper(T["critical"], {"mode": "scan"})
        self.assertEqual(r.code, 0)
        self.assertEqual(r.out_files(), ["grantlock-inventory.json"])
        self.assertEqual(r.annotations(), [])
        self.assertIn("**Inventory**", r.summary)

    def test_lock_preview(self):
        before = snapshot(T["critical"])
        r = run_wrapper(T["critical"], {"mode": "lock-preview"})
        self.assertEqual(r.code, 0)
        self.assertEqual(r.out_files(), ["grantlock-inventory.json", "lock-preview/grantlock.json"])
        self.assertEqual(snapshot(T["critical"]), before)
        self.assertIn("**Lock preview**", r.summary)

    def test_evidence(self):
        r = run_wrapper(T["critical"], {"mode": "evidence"})
        self.assertEqual(r.code, 0, r.stdout)
        self.assertEqual(r.out_files(), ["evidence/grantlock-evidence.json", "evidence/grantlock-evidence.md"])
        self.assertTrue(r.outputs["evidence-dir"].endswith("evidence"))

    def test_evidence_previous_lock(self):
        tree = os.path.join(TMP, "ev-prev")
        shutil.copytree(T["critical"], tree)
        shutil.copy(os.path.join(tree, "grantlock.json"), os.path.join(tree, "old-lock.json"))
        r = run_wrapper(tree, {"mode": "evidence", "previous-lock": "old-lock.json"})
        self.assertEqual(r.code, 0, r.stdout)
        with open(os.path.join(r.outputs["evidence-dir"], "grantlock-evidence.json"), encoding="utf-8") as fh:
            ev = json.load(fh)
        self.assertIsNotNone(ev["lock_history"])
        r2 = run_wrapper(tree, {"mode": "evidence", "previous-lock": "missing.json"})
        self.assertEqual(r2.code, 2)

    def test_evidence_without_lock_is_first_run(self):
        r = run_wrapper(T["nolock"], {"mode": "evidence"})
        self.assertEqual(r.code, 0)
        self.assertIn("lock-preview/grantlock.json", r.out_files())

    def test_org_modes_are_phase_2b(self):
        for mode in ("org", "org-lock"):
            r = run_wrapper(T["critical"], {"mode": mode})
            self.assertEqual(r.code, 2, mode)
            self.assertEqual(r.outputs["exit-code"], "2")
            self.assertIn("Phase 2b", r.stdout)
            self.assertEqual(r.out_files(), [], "nothing runs: no silent fall-back to a free mode")

    def test_licence_key_accepted_not_used(self):
        r = run_wrapper(T["critical"], licence_key="anything")
        self.assertEqual(r.code, 1)
        self.assertTrue(any("licence-key is accepted but not used" in a for a in r.annotations("notice")))


class TestExitCodes(unittest.TestCase):
    """§7.3, row by row."""

    def test_critical_is_1_other_0(self):
        self.assertEqual(run_wrapper(T["critical"]).code, 1)
        self.assertEqual(run_wrapper(T["clean"]).code, 0)

    def test_missing_lock_is_0(self):
        self.assertEqual(run_wrapper(T["nolock"]).code, 0)

    def test_input_errors_are_2(self):
        for inputs in ({"mode": "Check"}, {"mode": "diff"}, {"sarif": "yes"}, {"g4-annotations": "all"},
                       {"surfaces-update-g2": "ignore"}, {"fail-on": "og7"}, {"fail-on": "warning"},
                       {"on-error": "ignore"}, {"on-licence-loss": "free"}, {"exclude-paths": "/etc/**"},
                       {"exclude-paths": "../x/**"}, {"exclude-paths": "**"}):
            r = run_wrapper(T["critical"], inputs)
            self.assertEqual(r.code, 2, inputs)
            self.assertEqual(r.out_files(), [], inputs)
            self.assertTrue(r.annotations("error"), inputs)

    def test_fail_on_critical_accepted(self):
        self.assertEqual(run_wrapper(T["critical"], {"fail-on": "critical"}).code, 1)

    def test_policy_and_lock_errors_are_2(self):
        for name in ("badpolicy", "badlock"):
            r = run_wrapper(T[name])
            self.assertEqual(r.code, 2, r.stdout)
            self.assertIn("GrantLock input", r.stdout)
            self.assertEqual(r.outputs["findings-path"], "")

    def test_workspace_missing_is_2(self):
        self.assertEqual(run_wrapper(os.path.join(TMP, "does-not-exist")).code, 2)
        self.assertEqual(run_wrapper(None).code, 2)

    def test_internal_error_on_error(self):
        def crash(vendor, args, **kw):
            return {"code": 1, "stdout": b"Traceback", "stderr": "Traceback\nKeyError: x", "message": "KeyError: x"}

        def raises(vendor, args, **kw):
            raise RuntimeError("boom")

        def bad_json(vendor, args, **kw):
            r = launcher.run(vendor, args, **kw)
            if args[0] == "check":
                r["stdout"] = b"{}"
            return r

        def mismatch(vendor, args, **kw):
            r = launcher.run(vendor, args, **kw)
            if args[0] == "check" and "json" in args:
                r["code"] = 0     # the JSON says 1
            return r

        def usage(vendor, args, **kw):
            return {"code": 2, "stdout": b"", "stderr": "usage: grantlock\ngrantlock: error: bad",
                    "message": "grantlock: error: bad"}

        def not_started(vendor, args, **kw):
            return {"code": None, "stdout": b"", "stderr": "", "message": "detector could not be started (OSError)"}
        # mismatch also without SARIF: there the JSON / exit-code cross-check is the only one that sees it.
        # Action fix (A-1): `crash` (a detector that exited 1 with a traceback and no verdict) is no longer an internal
        # error of the wrapper; it is a detector error (test_detector_error_not_covered_by_on_error)
        for runner, extra in ((raises, {}), (bad_json, {}), (mismatch, {}),
                              (mismatch, {"sarif": "false"}), (usage, {}), (not_started, {})):
            what = (runner.__name__, extra)
            code, out = run_inproc(T["critical"], dict(extra), runner=runner)
            self.assertEqual(code, 0, what)
            self.assertIn("::warning title=GrantLock::internal error", out, what)
            code, out = run_inproc(T["critical"], dict(extra, **{"on-error": "fail"}), runner=runner)
            self.assertEqual(code, 2, what)
            self.assertIn("::error title=GrantLock::internal error", out, what)
        for on_error in ("warn", "fail"):
            code, out = run_inproc(T["critical"], {"on-error": on_error}, runner=crash)
            self.assertEqual(code, 2, on_error)
            self.assertIn("::error title=GrantLock detector::grantlock scan exited 1", out)

    def test_detector_input_error_not_covered_by_on_error(self):
        code, _ = run_inproc(T["badpolicy"], {"on-error": "warn"})
        self.assertEqual(code, 2)


class TestFirstRunDefaults(unittest.TestCase):
    """§10, R-21."""

    def test_g4_aggregate_when_no_owner_anywhere(self):
        r = run_wrapper(T["critical"])
        f = json.loads(r.read("findings-path"))
        g4 = [x for x in f["findings"] if x["class"] == "G4"]
        self.assertTrue(g4)
        self.assertEqual([a for a in r.annotations() if "GrantLock G4" in a], [])
        inv = json.loads(r.read("inventory-path"))
        self.assertIn("No CODEOWNERS: %d bindings have no owner (G4)" % len(inv["entries"]), r.summary)

    def test_g4_each(self):
        r = run_wrapper(T["critical"], {"g4-annotations": "each"})
        f = json.loads(r.read("findings-path"))
        g4 = [x for x in f["findings"] if x["class"] == "G4"]
        self.assertEqual(len([a for a in r.annotations() if "GrantLock G4" in a]), len(g4))
        self.assertEqual(r.code, 1)

    def test_g4_not_aggregated_when_some_owner(self):
        r = run_wrapper(T["owned"])
        inv = json.loads(r.read("inventory-path"))
        self.assertTrue(any(e["owner"] for e in inv["entries"]))
        f = json.loads(r.read("findings-path"))
        g4 = [x for x in f["findings"] if x["class"] == "G4"]
        self.assertTrue(g4)
        self.assertEqual(len([a for a in r.annotations() if "GrantLock G4" in a]), len(g4))
        self.assertNotIn("No CODEOWNERS", r.summary)

    def test_exclude_paths_default(self):
        r = run_wrapper(T["fixture"])
        f = json.loads(r.read("findings-path"))
        crit = [x for x in f["findings"] if x["severity"] == "critical"]
        self.assertEqual([x["file"] for x in crit], ["tests/fixtures/prod/.mcp.json"])
        self.assertEqual(f["summary"]["exit_code"], 1, "the verdict JSON keeps the excluded finding")
        self.assertEqual(r.code, 0, r.stdout)
        self.assertEqual(r.annotations("error"), [])
        self.assertFalse(any("tests/fixtures" in a for a in r.annotations()))
        self.assertIn("`exclude-paths`: 2 finding(s), 1 critical", r.summary)
        self.assertIn("would exit 1", r.summary)

    def test_exclude_paths_empty_gates_like_cli(self):
        self.assertEqual(run_wrapper(T["fixture"], {"exclude-paths": ""}).code, 1)

    def test_exclude_paths_default_names_only(self):
        self.assertEqual(run_wrapper(T["bench"]).code, 1)
        self.assertEqual(run_wrapper(T["bench"], {"exclude-paths": "bench/**\n"}).code, 0)
        self.assertEqual(run_wrapper(T["bench"], {"exclude-paths": "# comment\n./bench/**\n"}).code, 0)

    def test_exclude_paths_unset_means_default(self):
        o, _ = wmain.read_inputs({})
        self.assertEqual(o["exclude_paths"], paths.DEFAULT)
        o, _ = wmain.read_inputs({"GL_EXCLUDE_PATHS": ""})
        self.assertEqual(o["exclude_paths"], ())

    def test_default_exclude_matches_action_yml(self):
        with open(os.path.join(ACTION, "action.yml"), encoding="utf-8") as fh:
            text = fh.read()
        block = re.search(r"  exclude-paths:\n(?:    .*\n)*?    default: \|\n((?:      .*\n)+)", text).group(1)
        self.assertEqual(tuple(l.strip() for l in block.splitlines()), paths.DEFAULT)

    def test_path_matcher(self):
        P = paths.DEFAULT
        for p in ("tests/a.yml", "x/tests/b/c.json", "a/b/fixtures/x", "__fixtures__/x", "testdata/x",
                  "examples/.mcp.json", "example/a", "samples/a", "sample/a", "test/a"):
            self.assertTrue(paths.excluded(P, p), p)
        for p in ("tests", "x/tests", "contests/a", "testsuite/a", "Tests/a", ".github/workflows/test.yml",
                  "src/example.json", ""):
            self.assertFalse(paths.excluded(P, p), p)
        self.assertTrue(paths.match("bench/**", "bench/a/b"))
        self.assertFalse(paths.match("bench/**", "bench"))
        self.assertTrue(paths.match("**/*.json", "a.json"))
        self.assertTrue(paths.match("a/**/b", "a/b"))
        self.assertTrue(paths.match("a/**/b", "a/x/y/b"))
        self.assertFalse(paths.match("a/*/b", "a/x/y/b"))
        self.assertEqual(paths.parse("**/x/**\n\n# c\n./y/*\n")[0], ("**/x/**", "y/*"))

    def test_surfaces_update_warn_default(self):
        for name in ("su_read", "su_write"):
            r = run_wrapper(T[name])
            f = json.loads(r.read("findings-path"))
            g2 = [x for x in f["findings"] if x["class"] == "G2"]
            self.assertEqual(len(g2), 1, name)
            self.assertEqual(g2[0]["severity"], "critical")
            self.assertTrue(all(s.split(":")[0] in NEW_KEYS for s in g2[0]["details"]["added_scopes"]))
            self.assertEqual(r.code, 0, name)
            self.assertIn("`surfaces-update`: 1 G2", r.summary)
            self.assertTrue(any("[surfaces-update]" in a for a in r.annotations("warning")), name)
            self.assertEqual(r.annotations("error"), [])

    def test_surfaces_update_fail(self):
        r = run_wrapper(T["su_read"], {"surfaces-update-g2": "fail"})
        self.assertEqual(r.code, 1)
        self.assertTrue(any("GrantLock G2 (critical)" in a for a in r.annotations("error")))

    def test_not_surfaces_update(self):
        # an old key among the added scopes, or an explicit permissions mapping: an ordinary G2
        for name in ("su_mixed", "explicit"):
            r = run_wrapper(T[name])
            f = json.loads(r.read("findings-path"))
            self.assertTrue([x for x in f["findings"] if x["class"] == "G2" and x["severity"] == "critical"], name)
            self.assertEqual(r.code, 1, name)

    def test_surfaces_rule_unit(self):
        inv = {"entries": [{"identity_id": "i", "component": {"id": "c"}, "scope_source": "read-all"}]}
        idx = surfaces.inventory_index(inv)

        def g2(added, **extra):
            d = {"added_scopes": added}
            d.update(extra)
            return {"class": "G2", "identity_id": "i", "component": {"id": "c"}, "details": d}
        self.assertTrue(surfaces.is_surfaces_update(g2(["code-quality:read", "copilot-requests:write"]), idx))
        self.assertFalse(surfaces.is_surfaces_update(g2([]), idx))
        self.assertFalse(surfaces.is_surfaces_update(g2(["contents:read"]), idx))
        self.assertFalse(surfaces.is_surfaces_update(g2(["attestations:read"], scope_source_change=["a", "b"]), idx))
        self.assertFalse(surfaces.is_surfaces_update(dict(g2(["attestations:read"]), **{"class": "G3"}), idx))
        inv["entries"][0]["scope_source"] = "explicit"
        self.assertFalse(surfaces.is_surfaces_update(g2(["attestations:read"]), surfaces.inventory_index(inv)))
        self.assertFalse(surfaces.is_surfaces_update(g2(["attestations:read"]), {}))


class TestSurfacesConstants(unittest.TestCase):
    """The five keys (§3.3) agree with the vendored table, the public v1 table, the design and MANIFEST."""

    @staticmethod
    def scopes_of(text):
        for node in ast.parse(text).body:
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                tgt = node.targets[0] if isinstance(node, ast.Assign) else node.target
                if isinstance(tgt, ast.Name) and tgt.id == "GHA_SCOPES":
                    return ast.literal_eval(node.value)
        raise AssertionError("GHA_SCOPES not found")

    def test_against_vendored_and_baseline(self):
        with open(os.path.join(VENDOR, "grantlock", "model.py"), encoding="utf-8") as fh:
            now = self.scopes_of(fh.read())
        b = subprocess.run(["git", "-C", DEV_REPO, "show", BASELINE_TREE + ":model.py"], capture_output=True,
                           text=True)
        if b.returncode != 0:
            self.skipTest("the public v1 tree is not in the development repository")
        old = self.scopes_of(b.stdout)
        self.assertEqual(len(old), 13)
        self.assertEqual(len(now), 17)
        self.assertEqual(tuple(sorted(set(now) - set(old))), surfaces.ADDED_GHA_KEYS)

    def test_against_manifest(self):
        with open(os.path.join(VENDOR, "MANIFEST.json"), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["surfaces"], surfaces.SURFACES)

    def test_against_design(self):
        reason = missing_dev_files("BUSINESS-PHASE1-DESIGN.md")
        if reason:
            self.skipTest(reason)
        with open(os.path.join(DEV_REPO, "BUSINESS-PHASE1-DESIGN.md"), encoding="utf-8") as fh:
            row = next(l for l in fh if l.startswith("| docs にだけある |"))
        self.assertEqual(tuple(sorted(re.findall(r"`([a-z-]+)`", row))), surfaces.ADDED_GHA_KEYS)

    def test_against_surfaces_md_when_present(self):
        p = os.path.join(ACTION, "SURFACES.md")
        if not os.path.exists(p):
            self.skipTest("SURFACES.md is written in T-8a")
        with open(p, encoding="utf-8") as fh:
            text = fh.read()
        for k in surfaces.ADDED_GHA_KEYS:
            self.assertIn("`%s`" % k, text)


class TestDerivedOutputs(unittest.TestCase):
    """I-3: the summary and annotations come from the verdict JSON and the inputs only; the JSON is not changed."""

    def verdict(self):
        r = run_wrapper(T["su_read"])
        return json.loads(r.read("findings-path")), json.loads(r.read("inventory-path"))

    def test_pure_and_not_mutating(self):
        f, inv = self.verdict()
        f0, inv0 = copy.deepcopy(f), copy.deepcopy(inv)
        opts, _ = wmain.read_inputs({})
        res1 = gate.classify(f, inv, opts)
        out1 = (render.annotations(res1, opts), render.check_summary(f, res1, opts, gate.exit_code(res1)))
        res2 = gate.classify(copy.deepcopy(f), copy.deepcopy(inv), opts)
        out2 = (render.annotations(res2, opts), render.check_summary(f, res2, opts, gate.exit_code(res2)))
        self.assertEqual(out1, out2)
        self.assertEqual((f, inv), (f0, inv0))

    def test_escaping(self):
        c = render.command("error", "a%b\nc\r::warning::x", file="a,b:c.yml", line=3, title="t:1,2")
        self.assertEqual(c, "::error file=a%2Cb%3Ac.yml,line=3,title=t%3A1%2C2::a%25b%0Ac%0D::warning::x")
        self.assertEqual(c.count("\n"), 0)
        self.assertEqual(render.cell("a|b<c>\nd"), "a\\|b&lt;c&gt; d")


class TestByteIdentity(unittest.TestCase):
    """I-1: every verdict file the wrapper writes equals, byte for byte, the public CLI (exception commit) run
    directly as `python3 -m grantlock <cmd> --repo <tree root>` at the tree root."""

    def bench_cases(self):
        root = os.path.join(DEV_REPO, "bench", "dev", "cases")
        if not os.path.isdir(root):
            return []
        names = sorted(os.listdir(root))
        return [os.path.join(root, n, "repo") for n in names[::10]]

    def trees(self):
        return [T[k] for k in ("clean", "critical", "fixture", "su_read", "su_write", "explicit", "owned",
                               "unicode")] + \
            [os.path.join(DEV_REPO, "tests", "fixtures", "repo_basic")] + self.bench_cases()

    def compare(self, a, b, what):
        self.assertEqual(a, b, what)

    @needs_ref
    def test_check_outputs(self):
        n = 0
        other = {"exclude-paths": "", "surfaces-update-g2": "fail", "g4-annotations": "each", "sarif": "true"}
        for tree in self.trees():
            if not os.path.isfile(os.path.join(tree, "grantlock.json")):
                continue
            scan = ref_cli(tree, ["scan"])
            fj = ref_cli(tree, ["check", "--format", "json"])
            fs = ref_cli(tree, ["check", "--format", "sarif"])
            self.assertEqual(json.loads(fj.stdout)["summary"]["exit_code"], fj.returncode)
            # the gate's inputs never change the verdict files (synthetic trees: both settings)
            for inputs in ({}, other) if tree.startswith(TMP) else ({},):
                r = run_wrapper(tree, inputs)
                self.assertIn(r.code, (0, 1), (tree, r.stdout))
                self.compare(r.read("inventory-path"), scan.stdout, (tree, "inventory"))
                self.compare(r.read("findings-path"), fj.stdout, (tree, "findings"))
                self.compare(r.read("sarif-path"), fs.stdout, (tree, "sarif"))
                n += 1
        self.assertGreaterEqual(n, 27)

    def test_unicode_tree_has_non_ascii_verdict(self):
        r = run_wrapper(T["unicode"])
        data = r.read("findings-path")
        self.assertTrue(any(b > 127 for b in data), "the sample must exercise non-ASCII bytes")
        self.assertNotIn(b"\\u", data)

    @needs_ref
    def test_lock_draft_and_scan(self):
        for tree in (T["nolock"], T["critical"], os.path.join(DEV_REPO, "tests", "fixtures", "repo_basic")):
            for mode in ("check", "lock-preview") if tree == T["nolock"] else ("lock-preview",):
                r = run_wrapper(tree, {"mode": mode})
                self.assertEqual(r.code, 0)
                ref_lock = os.path.join(tempfile.mkdtemp(dir=TMP), "grantlock.json")
                self.assertEqual(ref_cli(tree, ["lock", "--lockfile", ref_lock]).returncode, 0)
                with open(ref_lock, "rb") as fh:
                    self.compare(r.read("lock-preview-path"), fh.read(), (tree, mode, "lock"))
                self.compare(r.read("inventory-path"), ref_cli(tree, ["scan"]).stdout, (tree, mode, "inventory"))

    @needs_ref
    def test_evidence(self):
        for tree in [T["critical"], T["su_read"]] + self.bench_cases()[:3]:
            r = run_wrapper(tree, {"mode": "evidence"})
            self.assertEqual(r.code, 0)
            d = tempfile.mkdtemp(dir=TMP)
            self.assertEqual(ref_cli(tree, ["evidence", "--output-dir", d]).returncode, 0)
            for name in ("grantlock-evidence.json", "grantlock-evidence.md"):
                with open(os.path.join(d, name), "rb") as a, \
                        open(os.path.join(r.outputs["evidence-dir"], name), "rb") as b:
                    self.compare(b.read(), a.read(), (tree, name))

    @needs_ref
    def test_reference_is_the_vendored_tree(self):
        out = subprocess.run(["git", "-C", DEV_REPO, "rev-parse", EXCEPTION_COMMIT + ":grantlock"],
                             capture_output=True, text=True).stdout.strip()
        with open(os.path.join(VENDOR, "MANIFEST.json"), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["source"]["grantlock_tree"], out)


class TestActionYml(unittest.TestCase):
    def test_wiring(self):
        with open(os.path.join(ACTION, "action.yml"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn('-E -s -B -X utf8 -m wrapper run --work', text)
        self.assertRegex(text, r"(?m)^name: 'GrantLock'$")   # T-12: no longer the working name
        self.assertIn("working-directory: ${{ github.action_path }}", text)
        # the key itself never reaches the wrapper: only whether one was given
        uses = re.findall(r"inputs\.licence-key[^}]*", text)
        self.assertEqual(uses, ["inputs.licence-key != '' "])
        for k, env in INPUT_ENV.items():
            self.assertIn("%s: ${{ inputs.%s }}" % (env, k), text)
        self.assertNotIn("steps.skeleton", text)
        # user inputs reach the script through env only, never interpolated into `run:`
        for block in re.findall(r"run: \|\n((?:        .*\n)+)", text):
            self.assertNotIn("inputs.", block)


if __name__ == "__main__":
    unittest.main()
