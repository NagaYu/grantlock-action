"""T-2: check that broken wrappers fail the T-2 tests (development tooling; never run by the Action).

For each mutant: copy the action directory (without tests/ and tools/) to a temporary directory, apply one textual
change to the wrapper, and run action/tests/test_t2_wrapper.py against the copy (GRANTLOCK_ACTION_DIR) with
`-x -q` and the mutant's test selection. A mutant is *killed* when pytest reports failing tests (exit 1). The
unchanged copy runs first and must pass with the same selections.

    python3 -B action/tools/mutants.py [M01 M09 ...]    (from the development repository's root; ids = a subset)

Prints one line per mutant and exits 1 if any mutant survives.
"""
import os
import shutil
import subprocess
import sys
import tempfile

TOOLS = os.path.dirname(os.path.abspath(__file__))
ACTION = os.path.dirname(TOOLS)
TEST = os.path.join(ACTION, "tests", "test_t2_wrapper.py")
FAST = "not TestByteIdentity"

# (id, what it breaks, file, old, new, -k selection)
MUTANTS = (
    ("M01", "launcher leaves '' (the cwd) first on sys.path", "wrapper/launcher.py",
     "sys.path[0] = v; ", "sys.path.append(v); ", "TestLauncher"),
    ("M02", "detector runs in the wrapper's cwd (the action directory), not an empty temporary one",
     "wrapper/launcher.py",
     "p = subprocess.run(command(python or sys.executable, vendor_dir, args), cwd=cwd,",
     "p = subprocess.run(command(python or sys.executable, vendor_dir, args), cwd=None,", "TestLauncher"),
    ("M03", "GL_* variables reach the detector", "wrapper/launcher.py",
     "if not k.startswith(ENV_PREFIX)}", "if True}", "TestLauncher"),
    ("M04", "-B dropped from the detector command", "wrapper/launcher.py",
     'return [python, "-E", "-s", "-B", "-X"', 'return [python, "-E", "-s", "-X"', "TestLauncher"),
    ("M05", "--repo passed as given (relative)", "wrapper/__main__.py",
     "r.ws = os.path.abspath(ws)", "r.ws = ws", "TestLauncher"),
    ("M06", "vendor check skipped", "wrapper/__main__.py",
     "errors = vendor_check.check(VENDOR)", "errors = []", "TestVendorCheckWiring"),
    ("M07", "org falls back silently to check", "wrapper/__main__.py",
     "    if mode in PAID_MODES:\n", "    if mode in PAID_MODES and False:\n", "TestModes"),
    ("M08", "missing lock is an input error (2)", "wrapper/__main__.py",
     "        if not self.has_lock():\n            return self.first_run()\n        inv = self.scan()\n",
     "        if not self.has_lock():\n            raise InputError('no lockfile')\n        inv = self.scan()\n",
     None),
    ("M09", "findings JSON re-serialised by the wrapper", "wrapper/__main__.py",
     'self.outputs["findings-path"] = self._write("findings", fres["stdout"])',
     'self.outputs["findings-path"] = self._write("findings", json.dumps(doc, indent=2).encode() + b"\\n")',
     "TestByteIdentity and test_check_outputs"),
    ("M10", "SARIF written even with sarif: false", "wrapper/__main__.py",
     'if self.opts["sarif"] == "true":', "if True:", "TestModes"),
    ("M11", "detector input errors treated as internal (on-error)", "wrapper/__main__.py",
     '            raise InputError("grantlock %s: %s"', '            raise InternalError("grantlock %s: %s"', None),
    ("M12", "invalid inputs not rejected", "wrapper/__main__.py",
     "    if problems:\n", "    if problems and False:\n", "TestExitCodes"),
    ("M13", "fail-on not validated", "wrapper/__main__.py",
     'if opts["mode"] in FREE_MODES and opts["fail_on"] not in FAIL_ON_FREE:',
     "if False:", "TestExitCodes"),
    ("M14", "on-error warn exits 2", "wrapper/__main__.py",
     "code = gate.EXIT_PASS if warn else gate.EXIT_INPUT", "code = gate.EXIT_INPUT", "TestExitCodes"),
    ("M15", "lock draft written into the working tree", "wrapper/__main__.py",
     'p = os.path.join(self.out_dir, FILES["lock_preview"])', 'p = os.path.join(self.ws, LOCK_FILENAME)',
     "TestModes"),
    ("M16", "unset exclude-paths means none", "wrapper/__main__.py",
     "opts[\"exclude_paths\"] = paths.DEFAULT", "opts[\"exclude_paths\"] = ()", "TestFirstRunDefaults"),
    ("M17", "exclude-paths not applied to the gate", "wrapper/gate.py",
     'counted = f["severity"] == "critical" and not excl and not su_free',
     'counted = f["severity"] == "critical" and not su_free', "TestFirstRunDefaults"),
    ("M18", "excluded findings still annotated", "wrapper/gate.py",
     '"annotate": not excl and not g4agg', '"annotate": not g4agg', "TestFirstRunDefaults"),
    ("M19", "surfaces-update G2 counted with warn", "wrapper/gate.py",
     'su_free = su and opts["surfaces_update_g2"] == "warn"', "su_free = False", "TestFirstRunDefaults"),
    ("M20", "surfaces-update ignores surfaces-update-g2: fail", "wrapper/gate.py",
     'su_free = su and opts["surfaces_update_g2"] == "warn"', "su_free = su", "TestFirstRunDefaults"),
    ("M21", "one of the five keys missing", "wrapper/surfaces.py",
     '"copilot-requests", "vulnerability-alerts")', '"copilot-requests")', None),
    ("M22", "surfaces-update ignores scope_source", "wrapper/surfaces.py",
     'return e is not None and e.get("scope_source") in EXPANDED_SOURCES', "return True", None),
    ("M23", "surfaces-update accepts any added key", "wrapper/surfaces.py",
     's.split(":", 1)[0] in ADDED_GHA_KEYS for s in added', "True for s in added", None),
    ("M24", "G4 never aggregated", "wrapper/gate.py",
     'aggregate_g4 = opts["g4_annotations"] == "aggregate" and all_unowned(inventory)', "aggregate_g4 = False",
     "TestFirstRunDefaults"),
    ("M25", "G4 aggregated although some binding has an owner", "wrapper/gate.py",
     'return bool(entries) and all(e.get("owner") is None for e in entries)', "return bool(entries)",
     "TestFirstRunDefaults"),
    ("M26", "g4-annotations: each ignored", "wrapper/gate.py",
     'aggregate_g4 = opts["g4_annotations"] == "aggregate" and all_unowned(inventory)',
     "aggregate_g4 = all_unowned(inventory)", "TestFirstRunDefaults"),
    ("M27", "trailing ** also matches the directory name itself", "wrapper/paths.py",
     "least = 1 if not rest else 0", "least = 0", "TestFirstRunDefaults"),
    ("M28", "workflow-command data not escaped", "wrapper/render.py",
     'return str(s).replace("%", "%25").replace("\\r", "%0D").replace("\\n", "%0A")', "return str(s)",
     "TestDerivedOutputs"),
    ("M29", "first-run summary without the README sentence", "wrapper/render.py",
     '+ ["", FIRST_RUN_STEPS[4], ""]', '+ [""]', "TestModes"),
    ("M30", "check exit code not cross-checked with the findings JSON", "wrapper/__main__.py",
     'if (doc.get("summary") or {}).get("exit_code") != fres["code"]:', "if False:", "TestExitCodes"),
    ("M31", "detector started without UTF-8 mode (Windows code page)", "wrapper/launcher.py",
     'return [python, "-E", "-s", "-B", "-X", "utf8", "-c"', 'return [python, "-E", "-s", "-B", "-c"',
     "TestWindowsStdio or TestLauncher"),
    ("M32", "detector stdout newline not fixed (Windows CRLF)", "wrapper/launcher.py",
     "sys.stdout.reconfigure(newline=chr(10)); ", "", "TestWindowsStdio"),
    ("M33", "action.yml starts the wrapper without UTF-8 mode", "action.yml",
     "-E -s -B -X utf8 -m wrapper run", "-E -s -B -m wrapper run", "TestActionYml"),
)


def copy_action(dst):
    shutil.copytree(ACTION, dst, ignore=shutil.ignore_patterns("tests", "tools", "__pycache__"))


def run_tests(action_dir, select):
    env = dict(os.environ)
    env["GRANTLOCK_ACTION_DIR"] = action_dir
    cmd = [sys.executable, "-B", "-m", "pytest", TEST, "-p", "no:cacheprovider", "-x", "-q"]
    if select:
        cmd += ["-k", select]
    p = subprocess.run(cmd, env=env, capture_output=True, text=True)
    tail = [l for l in p.stdout.strip().splitlines() if l.strip()]
    return p.returncode, (tail[-1] if tail else p.stderr.strip()[-200:])


def main(only=()):
    tmp = tempfile.mkdtemp(prefix="grantlock-mutants-")
    try:
        ctrl = os.path.join(tmp, "control")
        copy_action(ctrl)
        for sel in sorted({m[5] or FAST for m in MUTANTS if not only or m[0] in only}):
            rc, tail = run_tests(ctrl, sel)
            print("control  [%s] rc=%d %s" % (sel, rc, tail))
            if rc != 0:
                print("the unchanged copy fails; stop")
                return 1
        survived = 0
        for mid, what, rel, old, new, sel in MUTANTS:
            if only and mid not in only:
                continue
            d = os.path.join(tmp, mid)
            copy_action(d)
            p = os.path.join(d, *rel.split("/"))
            with open(p, encoding="utf-8") as fh:
                text = fh.read()
            if text.count(old) != 1:
                print("%s  BAD MUTANT (%d matches of the old text in %s)" % (mid, text.count(old), rel))
                survived += 1
                continue
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(text.replace(old, new))
            rc, tail = run_tests(d, sel or FAST)
            killed = rc == 1
            survived += not killed
            print("%-5s %-8s %-60s rc=%d  %s" % (mid, "killed" if killed else "SURVIVED", what, rc, tail))
            shutil.rmtree(d, ignore_errors=True)
        print("%d mutants, %d survived" % (len([m for m in MUTANTS if not only or m[0] in only]), survived))
        return 1 if survived else 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main(tuple(sys.argv[1:])))
