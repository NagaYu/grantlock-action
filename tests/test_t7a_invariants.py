"""T-7a tests, free part (BUSINESS-PHASE1-DESIGN.md §2.2 I-4, §14.1 T-7a, U-4).

  python3 -B -m pytest action/tests/test_t7a_invariants.py -p no:cacheprovider     (from the development repository)

What is measured here (the rest of T-7a was measured in T-1 and T-2 and is not repeated):

  I-4, network: the detector and the wrapper run inside `sandbox-exec` with a profile that denies all network
  operations (macOS; the environment refuses sockets, whatever the code does). A positive control shows that the
  profile really refuses a TCP connection to a listener that is reachable without it, name resolution and urlopen.
  The detector also runs with a probe (t7a_hook.py) that forbids sockets inside Python (an audit hook raises on
  every socket.* event) and records every call into urllib.request / http.client / socket / ssl / subprocess and
  into jsonschema 4.17.3's RefResolver.resolve_remote (the only route to urlopen in the vendored jsonschema). The
  outputs must equal the normal run byte for byte, with the same exit codes, no traceback and no recorded event,
  while the probe shows that urllib.request is loaded (the urlopen path exists) and that RefResolver.resolve runs
  (references are followed, all inside the schema).

  I-4, clock: the system clock is not shifted (that needs root, and would only show that one shifted value is
  ignored). Instead the tests show that there is no path from the clock into the detector:
    (a) no module of vendor/grantlock imports a clock, network, process or dynamic-import module (AST);
    (b) the probe's profile function records every call to any builtin of the `time` module and to
        datetime/date now/utcnow/today/fromtimestamp/utcfromtimestamp during the whole detector process
        (dependencies included): none happens. A positive control shows the probe sees such calls;
    (c) the inputs through which a clock could still arrive do not change the bytes: the time zone (TZ) and the
        files' modification and access times (set to 1970-01-02 and 2099-12-31).
  If no call reads the clock, no clock value can reach the verdict; shifting the system time is then not needed.

  U-4, Python 3.10 and 3.11: the wrapper (and through it the detector, which runs under the wrapper's
  interpreter) on the sample trees of T-2, compared with Python 3.12 (the Action's version) byte for byte. Each
  version is found as `python3.10` / `python3.11` on PATH, or listed in GL_T7A_PYTHONS (os.pathsep-separated);
  a missing version is skipped (to be measured in T-12), never installed.

Linux and Windows runners are T-12. tools/t7a_corpus.py runs the same comparisons on the frozen dev and dev-ext
corpora (detector only).
"""
import ast
import concurrent.futures
import datetime
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest

sys.dont_write_bytecode = True
TESTS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TESTS)
import test_t2_wrapper as t2  # noqa: E402  (trees, wrapper environment; its tests are not collected from here)

ACTION, VENDOR, DEV_REPO, PY = t2.ACTION, t2.VENDOR, t2.DEV_REPO, t2.PY
launcher = t2.launcher
HOOK = os.path.join(TESTS, "t7a_hook.py")
HOOKED = "import sys; exec(compile(open(sys.argv.pop(1)).read(), 't7a_hook', 'exec')); " + launcher.LAUNCHER
SANDBOX_EXEC = shutil.which("sandbox-exec")
DENY_NET = "(version 1)(allow default)(deny network*)"
SANDBOX = [SANDBOX_EXEC, "-p", DENY_NET] if SANDBOX_EXEC else None
MODES = ("check", "scan", "lock-preview", "evidence")
WORKERS = min(8, os.cpu_count() or 2)

FORBIDDEN_IMPORTS = {"time", "datetime", "calendar", "zoneinfo", "socket", "ssl", "select", "selectors", "asyncio",
                     "http", "urllib.request", "urllib.error", "urllib.response", "ftplib", "smtplib", "poplib",
                     "imaplib", "xmlrpc", "socketserver", "webbrowser", "subprocess", "multiprocessing",
                     "concurrent", "threading", "_thread", "ctypes", "importlib", "uuid", "random", "secrets",
                     "signal", "sched"}
FORBIDDEN_NAMES = {"__import__", "eval", "exec", "compile"}


def setUpModule():
    t2.setUpModule()


def tearDownModule():
    t2.tearDownModule()


def dev_trees():
    """The development repository's part of the sample: tests/fixtures/repo_basic and bench/dev every tenth case."""
    root = os.path.join(DEV_REPO, "bench", "dev", "cases")
    bench = [os.path.join(root, n, "repo") for n in sorted(os.listdir(root))[::10]] if os.path.isdir(root) else []
    fixture = os.path.join(DEV_REPO, "tests", "fixtures", "repo_basic")
    return ([fixture] if os.path.isdir(fixture) else []) + [b for b in bench if os.path.isdir(b)]


def sample_trees():
    """The 21 trees of T-2's byte identity: 9 synthetic, tests/fixtures/repo_basic, bench/dev every tenth case."""
    synth = [t2.T[k] for k in ("clean", "critical", "fixture", "su_read", "su_write", "explicit", "owned", "unicode",
                               "nolock")]
    return synth + dev_trees()   # T-12: without the development repository, the 9 synthetic trees only


def pmap(fn, items):
    with concurrent.futures.ThreadPoolExecutor(WORKERS) as ex:
        return list(ex.map(fn, items))


# ---------------------------------------------------------------------------------------------------------------
# the wrapper, as action.yml runs it, with an optional command prefix (sandbox) and interpreter
# ---------------------------------------------------------------------------------------------------------------
def wrapper_result(tree, mode, python=None, prefix=(), env_extra=None):
    """Everything the wrapper produced, with the run's own work directory replaced by <WORK>:
    exit code, stdout+stderr, GITHUB_OUTPUT, the step summary and every file under out/ (bytes)."""
    work = tempfile.mkdtemp(prefix="work-", dir=t2.TMP)
    env = t2.action_env(tree, {"mode": mode})
    env["GITHUB_OUTPUT"] = os.path.join(work, "gh-output")
    env["GITHUB_STEP_SUMMARY"] = os.path.join(work, "gh-summary")
    env.update(env_extra or {})
    p = subprocess.run(list(prefix) + [python or PY, "-E", "-s", "-B", "-X", "utf8", "-m", "wrapper", "run", "--work", work],
                       cwd=ACTION, env=env, capture_output=True)

    def norm(b):
        return b.replace(work.encode(), b"<WORK>")

    def read(name):
        path = os.path.join(work, name)
        if not os.path.exists(path):
            return None
        with open(path, "rb") as fh:
            return norm(fh.read())

    files = {}
    out = os.path.join(work, "out")
    for d, _, fs in os.walk(out):
        for f in fs:
            with open(os.path.join(d, f), "rb") as fh:
                files[os.path.relpath(os.path.join(d, f), out)] = fh.read()
    shutil.rmtree(work, ignore_errors=True)
    return {"code": p.returncode, "stdout": norm(p.stdout), "stderr": norm(p.stderr),
            "outputs": read("gh-output"), "summary": read("gh-summary"), "files": files}


_BASE = {}
_BASE_LOCK = threading.Lock()


def baseline(tree, mode):
    """Python 3.12 (the Action's), no sandbox: computed once per (tree, mode)."""
    key = (tree, mode)
    with _BASE_LOCK:
        if key in _BASE:
            return _BASE[key]
    r = wrapper_result(tree, mode)
    with _BASE_LOCK:
        _BASE[key] = r
    return r


def assert_same_wrapper_run(tc, a, b, what):
    tc.assertNotIn(b"Traceback", b["stdout"] + b["stderr"], what)
    tc.assertIn(b["code"], (0, 1), (what, b["stdout"][-2000:]))
    tc.assertEqual(sorted(a["files"]), sorted(b["files"]), what)
    for name in a["files"]:
        tc.assertEqual(a["files"][name], b["files"][name], (what, name))
    for k in ("code", "stdout", "stderr", "outputs", "summary"):
        tc.assertEqual(a[k], b[k], (what, k))


# ---------------------------------------------------------------------------------------------------------------
# the detector directly, through the launcher (optionally with the probe and the sandbox)
# ---------------------------------------------------------------------------------------------------------------
def detector_commands(tree, scratch):
    """The detector commands the wrapper uses, plus the files they write (scratch is per configuration)."""
    cmds = [("scan", ["scan"], None), ("lock", ["lock", "--lockfile", os.path.join(scratch, "lock.json")],
                                       os.path.join(scratch, "lock.json"))]
    if os.path.isfile(os.path.join(tree, "grantlock.json")):
        cmds += [("check-json", ["check", "--format", "json"], None),
                 ("check-sarif", ["check", "--format", "sarif"], None),
                 ("evidence", ["evidence", "--output-dir", os.path.join(scratch, "ev")], os.path.join(scratch, "ev"))]
    return cmds


def run_detector(tree, python=None, probe=False, prefix=(), env=None):
    """{name: {"code", "stdout", "stderr", "files", "record"}} for every command of detector_commands."""
    scratch = tempfile.mkdtemp(prefix="det-", dir=t2.TMP)
    out = {}
    for name, args, written in detector_commands(tree, scratch):
        args = [args[0], "--repo", tree] + args[1:]
        cwd = tempfile.mkdtemp(prefix="cwd-", dir=t2.TMP)
        rec = os.path.join(scratch, name + ".record.json")
        if probe:
            cmd = [python or PY, "-E", "-s", "-B", "-c", HOOKED, HOOK, rec, VENDOR] + args
        else:
            cmd = launcher.command(python or PY, VENDOR, args)
        p = subprocess.run(list(prefix) + cmd, cwd=cwd, capture_output=True, stdin=subprocess.DEVNULL,
                           env=env if env is not None else launcher.child_env(os.environ))
        files = {}
        if written and os.path.isdir(written):
            for f in sorted(os.listdir(written)):
                with open(os.path.join(written, f), "rb") as fh:
                    files[f] = fh.read()
        elif written and os.path.isfile(written):
            with open(written, "rb") as fh:
                files[os.path.basename(written)] = fh.read()
        record = None
        if probe:
            with open(rec, encoding="utf-8") as fh:
                record = json.load(fh)
        out[name] = {"code": p.returncode, "stdout": p.stdout, "stderr": p.stderr.replace(scratch.encode(), b"<S>"),
                     "files": files, "record": record}
        shutil.rmtree(cwd, ignore_errors=True)
    shutil.rmtree(scratch, ignore_errors=True)
    return out


def assert_same_detector_run(tc, a, b, what):
    tc.assertEqual(sorted(a), sorted(b), what)
    for name in a:
        x, y = a[name], b[name]
        tc.assertNotIn(b"Traceback", y["stderr"], (what, name, y["stderr"][-2000:]))
        for k in ("code", "stdout", "stderr", "files"):
            tc.assertEqual(x[k], y[k], (what, name, k))


# ===============================================================================================================
class TestControls(unittest.TestCase):
    """The instruments work: the sandbox refuses the network, the probe sees clocks and the urlopen route."""

    @classmethod
    def setUpClass(cls):
        cls.server = socket.socket()
        cls.server.bind(("127.0.0.1", 0))
        cls.server.listen(16)
        cls.port = cls.server.getsockname()[1]

        def accept():
            while True:
                try:
                    c, _ = cls.server.accept()
                except OSError:
                    return
                c.close()
        threading.Thread(target=accept, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.close()

    PROBE_NET = ("import socket, sys, urllib.request\n"
                 "port = int(sys.argv[1]); r = {}\n"
                 "try:\n    socket.create_connection(('127.0.0.1', port), timeout=3).close(); r['tcp'] = 'ok'\n"
                 "except OSError as e:\n    r['tcp'] = type(e).__name__\n"
                 "try:\n    socket.getaddrinfo('example.com', 443); r['dns'] = 'ok'\n"
                 "except OSError as e:\n    r['dns'] = type(e).__name__\n"
                 "try:\n    urllib.request.urlopen('http://127.0.0.1:%d/' % port, timeout=3); r['urlopen'] = 'ok'\n"
                 "except Exception as e:\n    r['urlopen'] = type(e).__name__ + ':' + str(getattr(e, 'reason', e))\n"
                 "print(repr(sorted(r.items())))\n")

    def test_sandbox_refuses_the_network(self):
        if not SANDBOX:
            self.skipTest("sandbox-exec is not available (macOS only): measured in T-12")
        free = subprocess.run([PY, "-c", self.PROBE_NET, str(self.port)], capture_output=True, text=True)
        self.assertIn("('tcp', 'ok')", free.stdout, free.stderr)          # the listener is reachable
        boxed = subprocess.run(SANDBOX + [PY, "-c", self.PROBE_NET, str(self.port)], capture_output=True, text=True)
        self.assertIn("('tcp', 'PermissionError')", boxed.stdout, boxed.stderr)
        if "('dns', 'ok')" in free.stdout:   # resolution needs the network (not /etc/hosts): refused when boxed
            self.assertIn("('dns', 'gaierror')", boxed.stdout, boxed.stderr)
        self.assertIn("Operation not permitted", boxed.stdout, boxed.stderr)    # urlopen -> URLError(EPERM)

    def fake_vendor(self, body):
        d = tempfile.mkdtemp(dir=t2.TMP)
        os.makedirs(os.path.join(d, "grantlock"))
        with open(os.path.join(d, "grantlock", "__init__.py"), "w") as fh:
            fh.write("")
        with open(os.path.join(d, "grantlock", "cli.py"), "w") as fh:
            fh.write("import sys\nsys.path.append(%r)\n\ndef main(argv):\n" % VENDOR + body)
        return d

    def probe(self, vendor, args=(), prefix=()):
        rec = os.path.join(tempfile.mkdtemp(dir=t2.TMP), "r.json")
        p = subprocess.run(list(prefix) + [PY, "-E", "-s", "-B", "-c", HOOKED, HOOK, rec, vendor] + list(args),
                           cwd=tempfile.mkdtemp(dir=t2.TMP), capture_output=True, text=True)
        with open(rec, encoding="utf-8") as fh:
            return p, json.load(fh)

    def test_hooked_launcher_is_the_launcher(self):
        self.assertTrue(HOOKED.endswith("; " + launcher.LAUNCHER))

    def test_probe_sees_clock_reads(self):
        v = self.fake_vendor("    import time, datetime\n"
                             "    time.time(); time.time_ns(); time.monotonic(); time.localtime(); time.strftime('%Y')\n"
                             "    datetime.datetime.now(); datetime.datetime.utcnow(); datetime.date.today()\n"
                             "    datetime.datetime.fromtimestamp(0)\n    return 0\n")
        p, rec = self.probe(v)
        self.assertEqual(p.returncode, 0, p.stderr)
        calls = {e["call"] for e in rec["events"] if e["kind"] == "clock"}
        for c in ("time.time", "time.time_ns", "time.monotonic", "time.localtime", "time.strftime", "datetime.now",
                  "datetime.utcnow", "date.today", "datetime.fromtimestamp"):
            self.assertIn(c, calls)

    def test_probe_sees_and_forbids_the_urlopen_route(self):
        """jsonschema 4.17.3 with a non-local $ref: resolve_remote -> urlopen -> socket.connect, refused."""
        v = self.fake_vendor(
            "    from jsonschema import Draft202012Validator\n"
            "    try:\n"
            "        Draft202012Validator({'$ref': 'http://127.0.0.1:%s/s.json'}).validate(1)\n"
            "        print('validated')\n"
            "    except Exception as e:\n"
            "        print(type(e).__name__, e)\n"
            "    return 0\n" % self.port)
        p, rec = self.probe(v)
        self.assertIn("RefResolutionError", p.stdout, p.stderr)
        self.assertIn("forbidden", p.stdout)                       # the probe's PermissionError is the cause
        calls = {e.get("call") or e.get("event") for e in rec["events"]}
        for c in ("jsonschema.RefResolver.resolve_remote", "urllib/request.py:urlopen", "urllib.Request",
                  "socket.getaddrinfo"):      # the first socket event; the probe refuses it, so no connect follows
            self.assertIn(c, calls)
        self.assertEqual(rec["counters"]["jsonschema.resolve_remote"], 1)
        if SANDBOX:   # and the sandbox refuses it on its own, without the probe's audit hook
            v2 = self.fake_vendor(
                "    from jsonschema import Draft202012Validator\n"
                "    try:\n"
                "        Draft202012Validator({'$ref': 'http://127.0.0.1:%s/s.json'}).validate(1)\n"
                "    except Exception as e:\n"
                "        print(type(e).__name__, e)\n"
                "    return 0\n" % self.port)
            p = subprocess.run(SANDBOX + launcher.command(PY, v2, []), capture_output=True, text=True,
                               cwd=tempfile.mkdtemp(dir=t2.TMP))
            self.assertIn("RefResolutionError", p.stdout, p.stderr)
            self.assertIn("Operation not permitted", p.stdout)


# ===============================================================================================================
class TestNoNetwork(unittest.TestCase):
    """I-4: with the network refused (sandbox) and sockets forbidden in Python (probe), the detector and the wrapper
    produce the same bytes and exit codes as a normal run, raise nothing, and never enter the urlopen route."""

    def setUp(self):
        if not SANDBOX:
            self.skipTest("sandbox-exec is not available (macOS only): measured in T-12")

    def test_detector_sandbox_and_probe(self):
        trees = sample_trees()
        self.assertGreaterEqual(len(trees), 9 + len(dev_trees()))   # 21 in the development repository (TestSample)
        plain = pmap(lambda t: run_detector(t), trees)
        boxed = pmap(lambda t: run_detector(t, probe=True, prefix=SANDBOX), trees)
        resolves = 0
        for tree, a, b in zip(trees, plain, boxed):
            assert_same_detector_run(self, a, b, tree)
            for name, r in b.items():
                rec = r["record"]
                self.assertTrue(rec["armed"], (tree, name))
                self.assertEqual(rec["events"], [], (tree, name))
                self.assertEqual(rec["counters"]["jsonschema.resolve_remote"], 0, (tree, name))
                self.assertTrue(rec["modules"]["urllib.request"], (tree, name))     # the route is loaded ...
                self.assertTrue(rec["modules"]["jsonschema.validators"], (tree, name))
                resolves += rec["counters"]["jsonschema.resolve"]               # ... and refs are followed
        self.assertGreater(resolves, 0)

    def test_wrapper_sandbox(self):
        jobs = [(t, m) for t in sample_trees() for m in MODES]
        boxed = pmap(lambda j: wrapper_result(j[0], j[1], prefix=SANDBOX), jobs)
        base = pmap(lambda j: baseline(*j), jobs)
        for (tree, mode), a, b in zip(jobs, base, boxed):
            assert_same_wrapper_run(self, a, b, (tree, mode))
            self.assertTrue(b["files"], (tree, mode))


# ===============================================================================================================
class TestSample(unittest.TestCase):
    def test_development_trees_in_the_sample(self):
        """T-12: in the Action repository the sample is the 9 synthetic trees; in the development repository the
        detector's fixture and the bench trees must be there too (never silently dropped)."""
        if not os.path.exists(os.path.join(DEV_REPO, "BUSINESS-PHASE1-DESIGN.md")):
            self.skipTest("needs the development repository's tests/fixtures/repo_basic and bench/dev (not part of "
                          "the Action repository): the sample here is the 9 synthetic trees")
        self.assertEqual(len(dev_trees()), 12, dev_trees())


class TestNoClock(unittest.TestCase):
    """I-4: no path from the clock into the detector (the system clock itself is not shifted; see the module doc)."""

    def test_detector_source_imports_no_clock_or_network(self):
        root = os.path.join(VENDOR, "grantlock")
        seen, bad = set(), []
        n = 0
        for d, _, fs in os.walk(root):
            for f in fs:
                if not f.endswith(".py"):
                    continue
                n += 1
                path = os.path.join(d, f)
                with open(path, encoding="utf-8") as fh:
                    tree = ast.parse(fh.read(), path)
                for node in ast.walk(tree):
                    mods = []
                    if isinstance(node, ast.Import):
                        mods = [a.name for a in node.names]
                    elif isinstance(node, ast.ImportFrom) and node.level == 0:
                        mods = [node.module] + [node.module + "." + a.name for a in node.names]
                    elif isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES:
                        bad.append((path, node.id))
                    elif isinstance(node, ast.Attribute) and node.attr in ("system", "popen", "spawnl", "execv"):
                        bad.append((path, node.attr))
                    for m in mods:
                        seen.add(m)
                        parts = m.split(".")
                        if any(".".join(parts[:i]) in FORBIDDEN_IMPORTS for i in range(1, len(parts) + 1)):
                            bad.append((path, m))
        self.assertGreaterEqual(n, 15)
        self.assertEqual(bad, [])
        # urllib.parse is the only urllib part the design allows (§2.1)
        self.assertFalse({m for m in seen if m.startswith("urllib") and not m.startswith("urllib.parse")})

    def test_detector_reads_no_clock_at_run_time(self):
        """The probe's profile function sees every call to a clock in the whole process (dependencies included)."""
        trees = sample_trees()
        recs = pmap(lambda t: run_detector(t, probe=True), trees)
        n = 0
        for tree, r in zip(trees, recs):
            for name, x in r.items():
                clocks = [e for e in x["record"]["events"] if e["kind"] == "clock"]
                self.assertEqual(clocks, [], (tree, name))
                self.assertTrue(x["record"]["armed"])
                n += 1
        self.assertGreaterEqual(n, 80 if len(trees) >= 21 else 4 * len(trees))   # 9 synthetic trees: the Action repo

    def test_time_zone_and_file_times_do_not_change_the_bytes(self):
        """The inputs a clock could still arrive through: TZ, and the trees' mtime/atime."""
        trees = sample_trees()
        base = os.path.join(tempfile.mkdtemp(dir=t2.TMP), "copies")
        copies = []
        for i, t in enumerate(trees):
            dst = os.path.join(base, "t%02d" % i)
            shutil.copytree(t, dst, symlinks=True)
            copies.append(dst)
        plain = pmap(lambda t: run_detector(t), copies)
        stamps = (datetime.datetime(1970, 1, 2, tzinfo=datetime.timezone.utc).timestamp(),
                  datetime.datetime(2099, 12, 31, 23, 59, tzinfo=datetime.timezone.utc).timestamp())
        for stamp, tz in zip(stamps, ("Pacific/Kiritimati", "Etc/GMT+12")):
            for c in copies:
                for d, dirs, fs in os.walk(c):
                    for f in fs + dirs:
                        os.utime(os.path.join(d, f), (stamp, stamp), follow_symlinks=False)
                os.utime(c, (stamp, stamp))
            env = launcher.child_env(os.environ)
            env["TZ"] = tz
            shifted = pmap(lambda t: run_detector(t, env=env), copies)
            for tree, a, b in zip(copies, plain, shifted):
                assert_same_detector_run(self, a, b, (tree, tz))
        # and through the wrapper (which passes TZ through to the detector)
        for c in copies[:4]:
            a = wrapper_result(c, "check")
            b = wrapper_result(c, "check", env_extra={"TZ": "Pacific/Kiritimati"})
            assert_same_wrapper_run(self, a, b, c)


# ===============================================================================================================
def other_pythons():
    listed = [p for p in os.environ.get("GL_T7A_PYTHONS", "").split(os.pathsep) if p]
    found = listed or [p for p in (shutil.which("python3.10"), shutil.which("python3.11")) if p]
    out = []
    for p in found:
        v = subprocess.run([p, "-E", "-s", "-c", "import sys; print('%d.%d.%d' % sys.version_info[:3])"],
                           capture_output=True, text=True)
        if v.returncode == 0:
            out.append((v.stdout.strip(), p))
    return out


class TestPythonVersions(unittest.TestCase):
    """U-4: the wrapper and the detector under Python 3.10 and 3.11 against 3.12, sample trees, all free modes."""

    def test_baseline_is_312(self):
        v = subprocess.run([PY, "-c", "import sys; print(sys.version_info[:2])"], capture_output=True, text=True)
        if v.stdout.strip() != "(3, 12)":
            self.skipTest("python3.12 is not on PATH: the baseline would not be the Action's version")

    def test_other_versions_byte_identical(self):
        pys = other_pythons()
        if not pys:
            self.skipTest("Python 3.10 / 3.11 not available here: not measured (T-12)")
        jobs = [(t, m) for t in sample_trees() for m in MODES]
        base = pmap(lambda j: baseline(*j), jobs)
        for version, python in pys:
            with self.subTest(python=version):
                got = pmap(lambda j: wrapper_result(j[0], j[1], python=python), jobs)
                for (tree, mode), a, b in zip(jobs, base, got):
                    assert_same_wrapper_run(self, a, b, (version, tree, mode))


if __name__ == "__main__":
    unittest.main()
