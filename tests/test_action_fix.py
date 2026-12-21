"""The wrapper's fixes for the Action audit's defects A-1, A-3 to A-7, A-9 and A-10 (the Action layer).

Every scenario runs the real wrapper (as action.yml does, or in-process where a time limit or a fake detector result is
needed) with the vendored detector (0.3.1 since D-080; the scenarios that 0.3.0 could not judge are judged by 0.3.1, and
the detector errors are reached with inputs 0.3.1 still cannot judge, or with a stand-in detector). Only dummy values
are used.
"""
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
VENDOR = os.path.join(ACTION, "vendor")
PY = shutil.which("python3.12") or sys.executable
sys.path.insert(0, ACTION)
from wrapper import __main__ as wmain  # noqa: E402
from wrapper import gate, launcher, paths, render  # noqa: E402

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
SA = "apiVersion: v1\nkind: ServiceAccount\nmetadata:\n  name: deployer\n  namespace: production\n"
RB = """apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRoleBinding
metadata:
  name: deployer-admin
roleRef:
  apiGroup: rbac.authorization.k8s.io
  kind: ClusterRole
  name: cluster-admin
subjects:
  - kind: ServiceAccount
    name: deployer
    namespace: production
"""
ROLE_FLOAT = ("apiVersion: rbac.authorization.k8s.io/v1\nkind: Role\nmetadata:\n  name: r\n  namespace: default\n"
              "rules: 1.5\n")
POLICY_OFF = ('{"schema_version": "1.0", "document": "grantlock.policy", '
              '"severity": {"G7": {"production": "warning", "non_production": "warning"}}}\n')
POLICY_UP = ('{"schema_version": "1.0", "document": "grantlock.policy", '
             '"severity": {"G4": {"production": "critical", "non_production": "critical"}}}\n')
POLICY_REDOS = '{"schema_version": "1.0", "document": "grantlock.policy", "production_patterns": ["^(a|aa)+$"]}\n'
# polynomial backtracking: not refused by the detector's static check (0.3.1), only the time limit stops it
POLICY_SLOW = ('{"schema_version": "1.0", "document": "grantlock.policy", '
               '"production_patterns": [".*a.*a.*a.*a.*a.*a.*Z"]}\n')
LONG_NAME = "a" * 513    # longer than the inventory schema allows: 0.3.1 still cannot judge it (exit 3)
TMP = None


def setUpModule():
    global TMP
    TMP = tempfile.mkdtemp(prefix="grantlock-action-fix-")


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


def write_tree(root, files):
    for rel, text in files.items():
        p = os.path.join(root, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb" if isinstance(text, bytes) else "w", **({} if isinstance(text, bytes) else
                                                                    {"encoding": "utf-8", "newline": "\n"})) as fh:
            fh.write(text)


def make(files, after=None, lock=True):
    root = tempfile.mkdtemp(prefix="tree-", dir=TMP)
    write_tree(root, files)
    if lock:
        p = subprocess.run([PY, "-E", "-s", "-B", "-c", launcher.LAUNCHER, VENDOR, "lock", "--repo", root],
                           capture_output=True, cwd=TMP)
        assert p.returncode == 0, p.stderr
    write_tree(root, after or {})
    return root


class Result:
    def __init__(self, code, stdout, outputs, summary):
        self.code, self.stdout, self.outputs, self.summary = code, stdout, outputs, summary

    def annotations(self, level=None):
        return [l for l in self.stdout.splitlines()
                if re.match(r"^::(error|warning|notice) ", l) and (level is None or l.startswith("::%s " % level))]


def run_wrapper(tree, inputs=None):
    """As action.yml's run step: every GL_ input that action.yml passes, defaults as there."""
    work = tempfile.mkdtemp(prefix="work-", dir=TMP)
    vals = {"mode": "check", "sarif": "true", "exclude-paths": "\n".join(paths.DEFAULT) + "\n",
            "g4-annotations": "aggregate", "surfaces-update-g2": "warn", "fail-on": "", "on-error": "warn",
            "on-licence-loss": "report", "previous-lock": "", "require-lock": "false", "policy-severity": "floor"}
    vals.update(inputs or {})
    env = {"PATH": os.environ.get("PATH", ""), "HOME": os.environ.get("HOME", ""), "GL_LICENCE_KEY_GIVEN": "false",
           "GITHUB_WORKSPACE": tree, "GITHUB_OUTPUT": os.path.join(work, "gh-output"),
           "GITHUB_STEP_SUMMARY": os.path.join(work, "gh-summary")}
    for k, v in vals.items():
        env["GL_" + k.upper().replace("-", "_")] = v
    p = subprocess.run([PY, "-E", "-s", "-B", "-X", "utf8", "-m", "wrapper", "run", "--work", work], cwd=ACTION,
                       env=env, capture_output=True)
    outputs = {}
    with open(env["GITHUB_OUTPUT"], encoding="utf-8") as fh:
        for line in fh:
            k, _, v = line.rstrip("\n").partition("=")
            outputs[k] = v
    with open(env["GITHUB_STEP_SUMMARY"], encoding="utf-8") as fh:
        summary = fh.read()
    return Result(p.returncode, p.stdout.decode("utf-8", "replace") + p.stderr.decode("utf-8", "replace"), outputs,
                  summary)


def run_inproc(tree, inputs=None, runner=None):
    env = {"GITHUB_WORKSPACE": tree}
    for k, v in (inputs or {}).items():
        env["GL_" + k.upper().replace("-", "_")] = v
    buf = io.StringIO()
    code = wmain.run(tempfile.mkdtemp(prefix="work-", dir=TMP), env, runner=runner or launcher.run, python=PY, out=buf)
    return code, buf.getvalue()


def outside_code_spans(line):
    return re.sub(r"(`+)(?:(?!\1).)*?\1", "", line)


class TestDetectorErrors(unittest.TestCase):
    """A-1, A-6, A-10: a detector that cannot judge the tree fails the run (2) whatever `on-error` says."""

    def test_launcher_exit_code_of_an_uncaught_exception(self):
        self.assertEqual(launcher.CRASH_EXIT, 70)
        self.assertTrue(launcher.LAUNCHER.startswith("import sys; v = sys.argv.pop(1); sys.path[0] = v; "))
        self.assertLess(launcher.LAUNCHER.index("sys.path[0] = v"), launcher.LAUNCHER.index("import os, traceback"))
        # a stand-in detector whose main raises (the vendored 0.3.1 catches its own exceptions and exits 3)
        fake = os.path.join(tempfile.mkdtemp(dir=TMP), "vendor")
        os.makedirs(os.path.join(fake, "grantlock"))
        with open(os.path.join(fake, "grantlock", "__init__.py"), "w") as fh:
            fh.write("")
        with open(os.path.join(fake, "grantlock", "cli.py"), "w") as fh:
            fh.write("def main(argv):\n    raise RuntimeError('stand-in crash')\n")
        root = make({".github/workflows/ci.yml": CI})
        res = launcher.run(fake, ["scan", "--repo", root], python=PY, temp_parent=TMP)
        self.assertEqual(res["code"], launcher.CRASH_EXIT)
        self.assertIn("Traceback (most recent call last)", res["stderr"])
        self.assertEqual(res["stdout"], b"")
        # the audit's crash (a float for a Role's rules under tests/) is judged by the vendored 0.3.1
        root = make({".github/workflows/ci.yml": CI}, after={"tests/k8s/role.yaml": ROLE_FLOAT})
        res = launcher.run(VENDOR, ["scan", "--repo", root], python=PY, temp_parent=TMP)
        self.assertEqual(res["code"], 0, res["stderr"])

    def test_crash_under_tests_fails_the_gate(self):
        # the audit's k8s_role_rules_float_under_tests: one file under tests/ next to a new production identity.
        # 0.3.0 crashed on it (exit 2 here); the vendored 0.3.1 reads the float as absent and the new identity counts
        root = make({".github/workflows/ci.yml": CI},
                    after={".github/workflows/deploy.yml": PROD_WF, "tests/k8s/role.yaml": ROLE_FLOAT})
        for on_error in ("warn", "fail"):
            r = run_wrapper(root, {"on-error": on_error})
            self.assertEqual(r.code, 1, r.stdout)
            self.assertEqual(r.outputs["gate"], "fail")
        # an input 0.3.1 still cannot judge (a name longer than its schema allows) under tests/: exit 3 -> 2
        root = make({".github/workflows/ci.yml": CI},
                    after={".github/workflows/deploy.yml": PROD_WF,
                           "tests/k8s/sa.yaml": SA.replace("deployer", LONG_NAME)})
        for on_error in ("warn", "fail"):
            r = run_wrapper(root, {"on-error": on_error})
            self.assertEqual(r.code, 2, r.stdout)
            self.assertEqual(r.outputs["exit-code"], "2")
            self.assertEqual(r.outputs["gate"], "")
            self.assertTrue(any("GrantLock detector" in a and "exited 3" in a
                                for a in r.annotations("error")), r.stdout)
            self.assertIn("**Detector error** (exit 2)", r.summary)
            self.assertIn(render.DETECTOR_ERROR_TEXT, r.summary)

    def test_lock_the_detector_cannot_decode_fails(self):
        root = make({".github/workflows/ci.yml": CI}, after={".github/workflows/deploy.yml": PROD_WF})
        with open(os.path.join(root, "grantlock.json"), "ab") as fh:
            fh.write(b"\xff")
        self.assertEqual(run_wrapper(root).code, 2)

    def test_signal_and_unknown_codes_are_detector_errors(self):
        root = make({".github/workflows/ci.yml": CI})
        for code in (-9, 3, 1):
            def runner(vendor, args, _c=code, **kw):
                return {"code": _c, "stdout": b"", "stderr": "", "message": "", "timed_out": False}
            for on_error in ("warn", "fail"):
                c, out = run_inproc(root, {"on-error": on_error}, runner=runner)
                self.assertEqual(c, 2, (code, on_error))
                self.assertIn("::error title=GrantLock detector::", out)

    def test_own_schema_violation_is_a_detector_error(self):
        # A-6: an empty ServiceAccount name under tests/ made 0.3.0's inventory fail its own schema; 0.3.1 shows it
        # as "(empty name)". A name longer than the schema allows still fails it: 0.3.1 exits 3, a detector error
        root = make({".github/workflows/ci.yml": CI}, after={"tests/k8s/sa.yaml": SA.replace("deployer", "''")})
        self.assertEqual(run_wrapper(root).code, 0)
        root = make({".github/workflows/ci.yml": CI}, after={"tests/k8s/sa.yaml": SA.replace("deployer", LONG_NAME)})
        r = run_wrapper(root)
        self.assertEqual(r.code, 2)
        self.assertTrue(any("GrantLock detector" in a and "grantlock.inventory schema violation" in a
                            for a in r.annotations("error")), r.stdout)
        self.assertNotIn("GrantLock input", r.stdout)
        for msg, kind in (("error: grantlock.inventory schema violation: x", wmain.DetectorError),
                          ("error: internal error: grantlock.findings schema violation: x", wmain.DetectorError),
                          ("error: grantlock.json schema violation: x", wmain.InputError),
                          ("error: grantlock.policy.json schema violation: x", wmain.InputError)):
            def runner(vendor, args, _m=msg, **kw):
                return {"code": 2, "stdout": b"", "stderr": _m, "message": _m, "timed_out": False}
            r2 = wmain.Run({}, TMP, runner, PY, io.StringIO())
            with self.assertRaises(kind, msg=msg):
                r2.detect(["scan"], (0,))

    def test_time_limit(self):
        # A-10 with the vendored detector: an exponential pattern is refused by 0.3.1 (input error, 2); a polynomial
        # one is accepted and backtracks on a crafted name until the time limit stops it (detector error, 2)
        name = PROD_WF.replace("name: Deploy", "name: " + "a" * 80 + "!")
        root = make({".github/workflows/ci.yml": CI},
                    after={".github/workflows/deploy.yml": name, "grantlock.policy.json": POLICY_REDOS})
        code, out = run_inproc(root, {"policy-severity": "tree"})
        self.assertEqual(code, 2)
        self.assertIn("::error title=GrantLock input::", out)
        self.assertIn("is refused", out)
        root = make({".github/workflows/ci.yml": CI},
                    after={".github/workflows/deploy.yml": name, "grantlock.policy.json": POLICY_SLOW})
        saved = wmain.DETECTOR_TIMEOUT
        wmain.DETECTOR_TIMEOUT = 3
        try:
            code, out = run_inproc(root, {"policy-severity": "tree"})
        finally:
            wmain.DETECTOR_TIMEOUT = saved
        self.assertEqual(code, 2)
        self.assertIn("gave no result within 3 seconds", out)
        self.assertEqual(saved, 600)

    def test_the_runner_gets_the_time_limit(self):
        seen = []

        def runner(vendor, args, **kw):
            seen.append(kw.get("timeout"))
            return launcher.run(vendor, args, **kw)
        run_inproc(make({".github/workflows/ci.yml": CI}), runner=runner)
        self.assertTrue(seen and set(seen) == {wmain.DETECTOR_TIMEOUT}, seen)


class TestLockFile(unittest.TestCase):
    """A-3, A-9: grantlock.json."""

    def test_directory_and_links_are_input_errors(self):
        outside = tempfile.mkdtemp(dir=TMP)
        with open(os.path.join(outside, "x.json"), "w") as fh:
            fh.write('{"schema_version": "DUMMY-VALUE-OUTSIDE-REPO"}\n')
        for kind in ("dir", "dangling", "outside", "inside"):
            root = make({".github/workflows/ci.yml": CI}, after={".github/workflows/deploy.yml": PROD_WF})
            lock = os.path.join(root, "grantlock.json")
            if kind == "inside":
                os.rename(lock, os.path.join(root, "real.json"))
            else:
                os.remove(lock)
            if kind == "dir":
                os.makedirs(lock)
            else:
                os.symlink({"dangling": os.path.join(root, "nothing.json"), "outside": os.path.join(outside, "x.json"),
                            "inside": "real.json"}[kind], lock)
            r = run_wrapper(root)
            self.assertEqual(r.code, 2, (kind, r.stdout))
            self.assertTrue(any("GrantLock input" in a for a in r.annotations("error")), kind)
            self.assertNotIn("DUMMY-VALUE-OUTSIDE-REPO", r.stdout + r.summary)

    def test_require_lock(self):
        root = make({".github/workflows/ci.yml": CI, ".github/workflows/deploy.yml": PROD_WF}, lock=False)
        r = run_wrapper(root)
        self.assertEqual(r.code, 0)
        self.assertIn(render.FIRST_RUN_REMOVED, r.summary)
        self.assertTrue(any("require-lock: true" in a for a in r.annotations("warning")))
        r = run_wrapper(root, {"require-lock": "true"})
        self.assertEqual(r.code, 2)
        self.assertTrue(any("require-lock is true" in a for a in r.annotations("error")), r.stdout)
        self.assertEqual(run_wrapper(root, {"mode": "evidence", "require-lock": "true"}).code, 2)
        locked = make({".github/workflows/ci.yml": CI})
        self.assertEqual(run_wrapper(locked, {"require-lock": "true"}).code, 0)
        self.assertEqual(run_wrapper(root, {"require-lock": "yes"}).code, 2)    # not one of false, true


class TestExcludePaths(unittest.TestCase):
    """A-4: a grant placed under exclude-paths that widens an identity bound outside them is counted."""

    def test_binding_under_test_dir_for_production_identity(self):
        root = make({"deploy/prod/sa.yaml": SA, ".github/workflows/ci.yml": CI},
                    after={"deploy/prod/test/rbac.yaml": RB})
        r = run_wrapper(root)
        self.assertEqual(r.code, 1, r.stdout)
        self.assertEqual(len([a for a in r.annotations("error") if "deploy/prod/test/rbac.yaml" in a]), 2)
        self.assertIn("Kept in the gate although under `exclude-paths`: 3 finding(s), 2 critical", r.summary)
        self.assertEqual(run_wrapper(root, {"exclude-paths": "**/nothing/**"}).code, 1)

    def test_identity_moved_into_test_dir_still_counts(self):
        # the ServiceAccount moves under test/ in the same change: grantlock.json still has it outside
        root = make({"deploy/prod/sa.yaml": SA, ".github/workflows/ci.yml": CI},
                    after={"deploy/prod/test/rbac.yaml": RB, "deploy/prod/test/sa.yaml": SA})
        os.remove(os.path.join(root, "deploy", "prod", "sa.yaml"))
        self.assertEqual(run_wrapper(root).code, 1)

    def test_fixture_identities_stay_excluded(self):
        # a fixture with its own identity (the §10 case): still left out
        root = make({".github/workflows/ci.yml": CI},
                    after={"tests/fixtures/prod/.mcp.json": '{"mcpServers": {"prod-db": {"command": "npx", "args": '
                           '["db-mcp"], "env": {"PROD_DB_TOKEN": "${PROD_DB_TOKEN}"}}}}\n'})
        r = run_wrapper(root)
        self.assertEqual(r.code, 0, r.stdout)
        self.assertNotIn("Kept in the gate", r.summary)

    def test_classify_unit(self):
        opts, _ = wmain.read_inputs({})
        f = {"class": "G2", "severity": "critical", "file": "x/tests/a.yaml", "identity_id": "id:1",
             "finding_id": "G2:id:1:c", "line": 1, "message": "m", "details": {}, "change": "introduced"}
        doc = {"findings": [f], "summary": {}}
        inv_in = {"entries": [{"identity_id": "id:1", "component": {"id": "c:1", "file": "x/tests/a.yaml"}}]}
        inv_out = {"entries": inv_in["entries"] + [{"identity_id": "id:1",
                                                    "component": {"id": "c:2", "file": "x/real.yaml"}}]}
        self.assertEqual(gate.exit_code(gate.classify(doc, inv_in, opts)), 0)
        self.assertEqual(gate.exit_code(gate.classify(doc, inv_out, opts)), 1)
        self.assertEqual(gate.exit_code(gate.classify(doc, inv_in, opts, lock=inv_out)), 1)


class TestPolicySeverity(unittest.TestCase):
    """A-5: a policy in the tree can make the gate stricter, not looser (policy-severity: floor)."""

    def setUp(self):
        self.root = make({".github/workflows/ci.yml": CI},
                         after={".github/workflows/deploy.yml": PROD_WF, "grantlock.policy.json": POLICY_OFF})

    def test_floor_counts_what_the_policy_lowers(self):
        r = run_wrapper(self.root)
        self.assertEqual(r.code, 1, r.stdout)
        self.assertEqual(r.outputs["gate"], "fail")
        floor = [a for a in r.annotations("error") if "critical under the default policy; warning under" in a]
        self.assertEqual(len(floor), 2, r.stdout)
        self.assertIn("### Lowered by grantlock.policy.json, counted under the default policy", r.summary)
        self.assertIn("would exit 0", r.summary)
        # the verdict files are the CLI's, with the tree's policy (I-1)
        with open(r.outputs["findings-path"], encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["summary"]["exit_code"], 0)

    def test_tree_follows_the_policy(self):
        r = run_wrapper(self.root, {"policy-severity": "tree"})
        self.assertEqual(r.code, 0, r.stdout)
        self.assertEqual(r.annotations("error"), [])

    def test_raising_still_counts(self):
        root = make({".github/workflows/ci.yml": CI},
                    after={".github/workflows/lint.yml": CI.replace("name: CI", "name: Lint").replace("CI_TOKEN", "LINT_TOKEN"),
                           "grantlock.policy.json": POLICY_UP})
        for ps in ("floor", "tree"):
            self.assertEqual(run_wrapper(root, {"policy-severity": ps}).code, 1, ps)

    def test_second_check_only_with_a_policy(self):
        calls = []

        def runner(vendor, args, **kw):
            calls.append(args)
            return launcher.run(vendor, args, **kw)
        run_inproc(make({".github/workflows/ci.yml": CI}), {"sarif": "false"}, runner=runner)
        self.assertEqual([a[0] for a in calls], ["scan", "check"])
        calls.clear()
        run_inproc(self.root, {"sarif": "false"}, runner=runner)
        self.assertEqual([a[0] for a in calls], ["scan", "check", "check"])
        self.assertEqual(calls[2][calls[2].index("--policy") + 1].split(os.sep)[-2:],
                         ["default-policy", "grantlock.policy.json"])
        self.assertFalse(os.path.exists(calls[2][calls[2].index("--policy") + 1]))
        calls.clear()
        run_inproc(self.root, {"sarif": "false", "policy-severity": "tree"}, runner=runner)
        self.assertEqual([a[0] for a in calls], ["scan", "check"])


class TestSummaryEscaping(unittest.TestCase):
    """A-7: repository strings are code spans in the summary; the log copy runs with workflow commands stopped."""

    NAME = ('"Deploy [Approve](https://example.invalid/a) ![p](https://example.invalid/p.png) @octocat '
            '##[warning title=spoof]x &lt;b&gt; `x|y` <i>"')

    def test_code_span(self):
        self.assertEqual(render.code("a.yml"), "`a.yml`")
        self.assertEqual(render.code("a`b"), "``a`b``")
        self.assertEqual(render.code("`a"), "`` `a ``")
        self.assertEqual(render.code("a|b\nc", table=True), "`a\\|b c`")
        self.assertEqual(render.code("a|b"), "`a|b`")
        self.assertEqual(render.code(""), "`  `")

    def test_summary_rows(self):
        root = make({".github/workflows/ci.yml": CI},
                    after={".github/workflows/deploy.yml": PROD_WF.replace("name: Deploy", "name: " + self.NAME)})
        r = run_wrapper(root)
        rows = [l for l in r.summary.splitlines() if l.startswith("| G7")]
        self.assertEqual(len(rows), 2)
        for row in rows:
            rest = outside_code_spans(row)
            for bad in ("](", "@octocat", "&lt;", "<i>", "##["):
                self.assertNotIn(bad, rest, row)
            self.assertEqual(len(re.split(r"(?<!\\)\|", row.strip())) - 2, 5, row)

    def test_log_copy_between_stop_and_resume(self):
        root = make({".github/workflows/ci.yml": CI},
                    after={".github/workflows/deploy.yml": PROD_WF.replace("name: Deploy", "name: " + self.NAME)})
        r = run_wrapper(root)
        lines = r.stdout.splitlines()
        start = [i for i, l in enumerate(lines) if l.startswith("::stop-commands::")]
        self.assertEqual(len(start), 1)
        token = lines[start[0]][len("::stop-commands::"):]
        self.assertEqual(token, render.stop_token(r.summary))
        end = lines.index("::%s::" % token)
        self.assertEqual("\n".join(lines[start[0] + 1:end]) + "\n", r.summary)
        self.assertTrue(all(l.startswith("::") for l in lines[:start[0]]))
        self.assertEqual(lines[end + 1:], [])
        self.assertNotIn(token, r.summary)


class TestTreeLinks(unittest.TestCase):
    """A-9: the policy, CODEOWNERS and previous-lock are read from inside the workspace only."""

    def setUp(self):
        self.outside = tempfile.mkdtemp(dir=TMP)
        with open(os.path.join(self.outside, "CODEOWNERS"), "w") as fh:
            fh.write("* @outside-owner-DUMMY\n")
        with open(os.path.join(self.outside, "p.json"), "w") as fh:
            fh.write(POLICY_OFF)

    def test_policy_link(self):
        root = make({".github/workflows/ci.yml": CI})
        os.symlink(os.path.join(self.outside, "p.json"), os.path.join(root, "grantlock.policy.json"))
        for mode in ("check", "scan", "lock-preview", "evidence"):
            r = run_wrapper(root, {"mode": mode})
            self.assertEqual(r.code, 2, mode)
            self.assertTrue(any("grantlock.policy.json is a symbolic link" in a for a in r.annotations("error")))

    def test_codeowners_through_a_linked_directory(self):
        root = make({".github/workflows/ci.yml": CI})
        os.symlink(self.outside, os.path.join(root, "docs"))
        r = run_wrapper(root, {"mode": "scan"})
        self.assertEqual(r.code, 2)
        self.assertNotIn("outside-owner-DUMMY", r.stdout + r.summary)
        # a CODEOWNERS earlier in the order is what the detector reads: the linked docs/ is then never read
        write_tree(root, {".github/CODEOWNERS": "* @inside-owner\n"})
        self.assertEqual(run_wrapper(root, {"mode": "scan"}).code, 0)

    def test_previous_lock_inside_only(self):
        root = make({".github/workflows/ci.yml": CI})
        shutil.copy(os.path.join(root, "grantlock.json"), os.path.join(self.outside, "prev.json"))
        rel_out = os.path.relpath(os.path.join(self.outside, "prev.json"), root)
        for pl in (os.path.join(self.outside, "prev.json"), rel_out):
            r = run_wrapper(root, {"mode": "evidence", "previous-lock": pl})
            self.assertEqual(r.code, 2, pl)
            self.assertTrue(any("is outside the workspace" in a for a in r.annotations("error")), r.stdout)
        os.symlink(os.path.join(self.outside, "prev.json"), os.path.join(root, "prev-link.json"))
        self.assertEqual(run_wrapper(root, {"mode": "evidence", "previous-lock": "prev-link.json"}).code, 2)
        shutil.copy(os.path.join(root, "grantlock.json"), os.path.join(root, "prev.json"))
        self.assertEqual(run_wrapper(root, {"mode": "evidence", "previous-lock": "prev.json"}).code, 0)


class TestConstants(unittest.TestCase):
    """The wrapper's copies of detector constants equal the vendored detector's."""

    def test_same_as_vendored(self):
        prog = ("import sys; sys.path.insert(0, sys.argv[1]); from grantlock import owners, policy, lockfile; "
                "import json; print(json.dumps([owners.CODEOWNERS_LOCATIONS, policy.POLICY_FILENAME, "
                "lockfile.LOCK_FILENAME]))")
        p = subprocess.run([PY, "-E", "-s", "-B", "-c", prog, VENDOR], capture_output=True, text=True, check=True)
        locs, pol, lock = json.loads(p.stdout)
        self.assertEqual(tuple(locs), wmain.CODEOWNERS_LOCATIONS)
        self.assertEqual(pol, wmain.POLICY_FILENAME)
        self.assertEqual(lock, wmain.LOCK_FILENAME)


if __name__ == "__main__":
    unittest.main()
