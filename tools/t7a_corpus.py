"""T-7a, corpus run (BUSINESS-PHASE1-DESIGN.md §2.2 I-4, U-4): the vendored detector on every tree of the frozen
dev and dev-ext corpora, in several configurations, compared byte for byte with the baseline (Python 3.12, no
sandbox).

  python3 -B action/tools/t7a_corpus.py [--python X.Y=/path ...] [--out summary.json]      (development repository)

Configurations (each one a full run):
  base      python3.12, the launcher as the wrapper starts it (launcher.command), empty working directory
  py3.10    the same with python3.10      (skipped when not found; never installed)
  py3.11    the same with python3.11
  sandbox   python3.12 inside `sandbox-exec` (network denied), with tests/t7a_hook.py (sockets forbidden in Python,
            network-route and clock calls recorded)

Per tree (repo/, before/, base/, after/ of each case): scan; lock --lockfile <scratch>; with a committed
grantlock.json: check --format json, check --format sarif, evidence; for after/: the same check and evidence
against the lock generated from the case's before/ (or base/) tree, evidence also with --previous-lock. Compared:
exit code, stdout, stderr (scratch path normalised) and every written file. The bench corpora are read, never
written. Prints a table; --out writes the counts as JSON.
"""
import argparse
import concurrent.futures
import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
TOOLS = os.path.dirname(os.path.abspath(__file__))
ACTION = os.path.dirname(TOOLS)
DEV_REPO = os.path.dirname(ACTION)
VENDOR = os.path.join(ACTION, "vendor")
HOOK = os.path.join(ACTION, "tests", "t7a_hook.py")
sys.path.insert(0, ACTION)
from wrapper import launcher  # noqa: E402

HOOKED = "import sys; exec(compile(open(sys.argv.pop(1)).read(), 't7a_hook', 'exec')); " + launcher.LAUNCHER
CORPORA = ("dev-frozen", "dev-ext")
ORDER = ("repo", "before", "base", "after")


def cases():
    out = []
    for c in CORPORA:
        root = os.path.join(DEV_REPO, "bench", c, "cases")
        for n in sorted(os.listdir(root)):
            d = os.path.join(root, n)
            trees = [(k, os.path.join(d, k)) for k in ORDER if os.path.isdir(os.path.join(d, k))]
            if trees:
                out.append(("%s/%s" % (c, n), trees))
    return out


def run_case(case, python, probe, prefix):
    cid, trees = case
    scratch = tempfile.mkdtemp(prefix="t7a-")
    results = {}
    try:
        locks = {}
        for kind, tree in trees:
            cmds = [("scan", ["scan"], None)]
            mine = os.path.join(scratch, kind + ".lock.json")
            cmds.append(("lock", ["lock", "--lockfile", mine], mine))
            if os.path.isfile(os.path.join(tree, "grantlock.json")):
                ev = os.path.join(scratch, kind + ".ev-committed")
                cmds += [("check-json", ["check", "--format", "json"], None),
                         ("check-sarif", ["check", "--format", "sarif"], None),
                         ("evidence", ["evidence", "--output-dir", ev], ev)]
            prior = locks.get("before") or locks.get("base")
            if kind == "after" and prior:
                ev = os.path.join(scratch, kind + ".ev-prior")
                cmds += [("check-json-prior", ["check", "--format", "json", "--lockfile", prior], None),
                         ("check-sarif-prior", ["check", "--format", "sarif", "--lockfile", prior], None),
                         ("evidence-prior", ["evidence", "--lockfile", prior, "--previous-lock", prior,
                                             "--output-dir", ev], ev)]
            for name, args, written in cmds:
                args = [args[0], "--repo", tree] + args[1:]
                cwd = tempfile.mkdtemp(prefix="cwd-", dir=scratch)
                rec = os.path.join(scratch, "record.json")
                if probe:
                    cmd = [python, "-E", "-s", "-B", "-c", HOOKED, HOOK, rec, VENDOR] + args
                else:
                    cmd = launcher.command(python, VENDOR, args)
                p = subprocess.run(list(prefix) + cmd, cwd=cwd, capture_output=True, stdin=subprocess.DEVNULL,
                                   env=launcher.child_env(os.environ))
                files = {}
                if written and os.path.isdir(written):
                    for f in sorted(os.listdir(written)):
                        with open(os.path.join(written, f), "rb") as fh:
                            files[f] = fh.read()
                elif written and os.path.isfile(written):
                    with open(written, "rb") as fh:
                        files["lock"] = fh.read()
                record = None
                if probe:
                    with open(rec, encoding="utf-8") as fh:
                        record = json.load(fh)
                    os.remove(rec)
                results["%s/%s/%s" % (cid, kind, name)] = {
                    "code": p.returncode, "stdout": p.stdout, "stderr": p.stderr.replace(scratch.encode(), b"<S>"),
                    "files": files, "record": record}
                shutil.rmtree(cwd, ignore_errors=True)
            locks[kind] = mine
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    return results


def run_config(python, probe=False, prefix=(), workers=8):
    out = {}
    with concurrent.futures.ThreadPoolExecutor(workers) as ex:
        for r in ex.map(lambda c: run_case(c, python, probe, prefix), cases()):
            out.update(r)
    return out


def version_of(python):
    p = subprocess.run([python, "-E", "-s", "-c", "import sys; print('%d.%d.%d' % sys.version_info[:3])"],
                       capture_output=True, text=True)
    return p.stdout.strip() if p.returncode == 0 else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--python", action="append", default=[], help="X.Y=/path (default: python3.10/3.11 on PATH)")
    ap.add_argument("--out")
    ap.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 2))
    a = ap.parse_args()
    base_py = shutil.which("python3.12")
    if not base_py:
        sys.exit("python3.12 not found: the baseline must be the Action's version")
    others = dict(x.split("=", 1) for x in a.python) or {
        v: shutil.which("python" + v) for v in ("3.10", "3.11") if shutil.which("python" + v)}
    sandbox = shutil.which("sandbox-exec")

    summary = {"trees": sum(len(t) for _, t in cases()), "cases": len(cases()), "configs": {}}
    base = run_config(base_py, workers=a.workers)
    codes = {}
    for r in base.values():
        codes[r["code"]] = codes.get(r["code"], 0) + 1
    files = sum(len(r["files"]) for r in base.values())
    summary["base"] = {"python": version_of(base_py), "runs": len(base), "exit_codes": codes,
                       "written_files": files, "tracebacks": sum(b"Traceback" in r["stderr"]
                                                                            for r in base.values())}
    configs = [("py" + v, p, False, ()) for v, p in sorted(others.items())]
    if sandbox:
        configs.append(("sandbox+probe", base_py, True, (sandbox, "-p", "(version 1)(allow default)(deny network*)")))
    for name, python, probe, prefix in configs:
        got = run_config(python, probe, prefix, workers=a.workers)
        diff = sorted(k for k in base if k not in got or any(
            base[k][f] != got[k][f] for f in ("code", "stdout", "stderr", "files")))
        entry = {"python": version_of(python), "runs": len(got), "differing_runs": len(diff),
                 "differing_examples": diff[:10],
                 "tracebacks": sum(b"Traceback" in r["stderr"] for r in got.values())}
        if probe:
            entry["probe_events"] = sum(len(r["record"]["events"]) for r in got.values())
            entry["probe_armed"] = all(r["record"]["armed"] for r in got.values())
            entry["urllib_request_loaded"] = all(r["record"]["modules"]["urllib.request"] for r in got.values())
            entry["jsonschema_resolve_calls"] = sum(r["record"]["counters"]["jsonschema.resolve"]
                                                    for r in got.values())
            entry["jsonschema_resolve_remote_calls"] = sum(r["record"]["counters"]["jsonschema.resolve_remote"]
                                                           for r in got.values())
        summary["configs"][name] = entry
    print(json.dumps(summary, indent=2, sort_keys=True))
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            json.dump(summary, fh, indent=2, sort_keys=True)
            fh.write("\n")
    ok = all(c["differing_runs"] == 0 and c["tracebacks"] == 0 and c.get("probe_events", 0) == 0
             for c in summary["configs"].values())
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
