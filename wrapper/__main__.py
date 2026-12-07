"""Entry point of the wrapper (the Action's own code, stdlib only; the detector is never imported here).

    <python> -E -s -B -m wrapper run --work DIR

run from the action directory (action.yml); DIR is the run's work directory (action.yml's `init` step makes it with
mktemp under RUNNER_TEMP). BUSINESS-PHASE1-DESIGN.md §2.1 (② select, ③ detect, ④ render), §7, §10. Phase 2a, T-2:
the free modes only. ① licence is Phase 2b (T-3, T-4); `licence-key` is accepted and not used: this process only
learns whether one was given (GL_LICENCE_KEY_GIVEN), never the key.

Order of a run:
  1. inputs (GL_* environment variables set by action.yml). An invalid value -> exit 2 (§7.3 入力の誤り).
  2. `mode: org` / `org-lock` -> "provided in Phase 2b" and exit 2. Never a silent fall-back to a free mode.
  3. vendor check (wrapper/vendor_check.py, §3.5): a mismatch -> exit 2 and the detector is not run. Never covered by
     `on-error`.
  4. the mode, with the working tree GITHUB_WORKSPACE as --repo (absolute path):
       check (default)  lock present (<tree>/grantlock.json, the CLI's default, §2.3 (3)): `scan`,
                        `check --format json`, and with `sarif: true` `check --format sarif` (the SARIF is the
                        detector's; the wrapper makes none). Gate (§7.3, wrapper/gate.py): exit 1 when a critical
                        finding outside `exclude-paths` and not a `surfaces-update` G2 (with `surfaces-update-g2:
                        warn`) exists, else 0. A lock or policy the detector rejects -> 2.
                        No lock: first run (§10): `scan` and `lock` into the output directory, guidance, exit 0.
       scan             `scan` only. exit 0.
       lock-preview     `scan` and `lock --lockfile <out>/lock-preview/grantlock.json` (never the working tree). exit 0.
       evidence         `evidence --output-dir <out>/evidence` (with `--previous-lock` when given). exit 0.
                        No lock: the first-run handling of check (exit 0).
  5. an internal error of the wrapper (an exception, a detector process that crashed or printed no verdict):
     `on-error: warn` (default) -> a warning and exit 0; `fail` -> exit 2.

Files written, all under DIR/out (never into the working tree): grantlock-inventory.json, grantlock-findings.json,
grantlock.sarif, lock-preview/grantlock.json, evidence/grantlock-evidence.{json,md}. Each verdict file holds the bytes
the detector printed or wrote, unchanged (I-1). Step outputs go to GITHUB_OUTPUT, the summary to
GITHUB_STEP_SUMMARY, annotations to stdout. The summary and annotations come from the verdict JSON, the inputs and
the MANIFEST's surfaces value only (I-3).
"""
import argparse
import json
import os
import sys

from . import gate, launcher, paths, render, vendor_check

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VENDOR = os.path.join(HERE, "vendor")
LOCK_FILENAME = "grantlock.json"            # = grantlock.lockfile.LOCK_FILENAME (tested)
FREE_MODES = ("check", "scan", "lock-preview", "evidence")
PAID_MODES = ("org", "org-lock")
CHOICES = {
    "mode": FREE_MODES + PAID_MODES,
    "sarif": ("true", "false"),
    "g4_annotations": ("aggregate", "each"),
    "surfaces_update_g2": ("warn", "fail"),
    "on_error": ("warn", "fail"),
    "on_licence_loss": ("report", "fail"),
}
DEFAULTS = {"mode": "check", "sarif": "true", "g4_annotations": "aggregate", "surfaces_update_g2": "warn",
            "on_error": "warn", "on_licence_loss": "report"}
FAIL_ON_FREE = ("", "critical")
ENV = {"mode": "GL_MODE", "sarif": "GL_SARIF", "exclude_paths": "GL_EXCLUDE_PATHS",
       "g4_annotations": "GL_G4_ANNOTATIONS", "surfaces_update_g2": "GL_SURFACES_UPDATE_G2", "fail_on": "GL_FAIL_ON",
       "on_error": "GL_ON_ERROR", "on_licence_loss": "GL_ON_LICENCE_LOSS", "previous_lock": "GL_PREVIOUS_LOCK",
       "licence_key_given": "GL_LICENCE_KEY_GIVEN"}
OUTPUT_KEYS = ("exit-code", "gate", "surfaces", "licence-state", "inventory-path", "findings-path", "sarif-path",
               "lock-preview-path", "evidence-dir", "org-graph-path", "org-lock-path", "org-trend-path")
FILES = {"inventory": "grantlock-inventory.json", "findings": "grantlock-findings.json", "sarif": "grantlock.sarif",
         "lock_preview": os.path.join("lock-preview", LOCK_FILENAME), "evidence": "evidence"}


class InputError(Exception):
    """The Action's or the detector's input is wrong (exit 2)."""


class InternalError(Exception):
    """The wrapper or the detector process misbehaved (on-error)."""


def read_inputs(env):
    """(opts, problems). Values are matched exactly after stripping blanks; empty = the default."""
    opts, problems = {}, []
    for k, choices in CHOICES.items():
        val = (env.get(ENV[k]) or "").strip() or DEFAULTS[k]
        if val not in choices:
            problems.append("%s: %r is not one of %s" % (k.replace("_", "-"), val, ", ".join(choices)))
            val = DEFAULTS[k]
        opts[k] = val
    raw_excl = env.get(ENV["exclude_paths"])
    if raw_excl is None:     # not set at all (run outside action.yml): the design's default
        opts["exclude_paths"] = paths.DEFAULT
    else:                    # set, possibly to "" (= gate on every finding, like the CLI)
        opts["exclude_paths"], p = paths.parse(raw_excl)
        problems += p
    opts["fail_on"] = (env.get(ENV["fail_on"]) or "").strip()
    if opts["mode"] in FREE_MODES and opts["fail_on"] not in FAIL_ON_FREE:
        problems.append("fail-on: %r is not valid for mode %s (critical, or empty for the default)"
                        % (opts["fail_on"], opts["mode"]))
    opts["previous_lock"] = (env.get(ENV["previous_lock"]) or "").strip()
    opts["licence_key_given"] = (env.get(ENV["licence_key_given"]) or "").strip() == "true"
    return opts, problems


class Run:
    def __init__(self, env, work, runner, python, out):
        self.env, self.work, self.runner, self.python, self.out = env, work, runner, python, out
        self.out_dir = os.path.join(work, "out")
        self.outputs = {k: "" for k in OUTPUT_KEYS}
        self.lines = []        # summary body
        self.version = None
        self.ws = None
        self.opts = None

    # --- ③ detect -------------------------------------------------------------------------------------------------
    def detect(self, args, codes):
        res = self.runner(VENDOR, args, python=self.python, environ=self.env, temp_parent=self.work)
        if res["code"] == 2 and res["message"].startswith("error: ") and not res["stdout"]:
            raise InputError("grantlock %s: %s" % (args[0], res["message"][len("error: "):]))
        if res["code"] not in codes:
            raise InternalError("grantlock %s exited %s%s" % (args[0], res["code"],
                                                              (": " + res["message"]) if res["message"] else ""))
        return res

    def _doc(self, data, document, what):
        try:
            doc = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise InternalError("%s is not JSON" % what) from None
        if not isinstance(doc, dict) or (document and doc.get("document") != document):
            raise InternalError("%s is not a %s document" % (what, document))
        if self.version is None and isinstance(doc.get("generator"), dict):
            self.version = doc["generator"].get("version")
        return doc

    def _write(self, key, data):
        p = os.path.join(self.out_dir, FILES[key])
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as fh:
            fh.write(data)
        return p

    def scan(self):
        res = self.detect(["scan", "--repo", self.ws], (0,))
        inv = self._doc(res["stdout"], "grantlock.inventory", "scan output")
        self.outputs["inventory-path"] = self._write("inventory", res["stdout"])
        return inv

    def lock_preview(self):
        p = os.path.join(self.out_dir, FILES["lock_preview"])
        os.makedirs(os.path.dirname(p), exist_ok=True)
        self.detect(["lock", "--repo", self.ws, "--lockfile", p], (0,))
        try:
            with open(p, "rb") as fh:
                data = fh.read()
        except OSError:
            raise InternalError("grantlock lock wrote no lockfile") from None
        doc = self._doc(data, "grantlock.lock", "lock draft")
        self.outputs["lock-preview-path"] = p
        return doc

    # --- modes ------------------------------------------------------------------------------------------------------
    def has_lock(self):
        return os.path.isfile(os.path.join(self.ws, LOCK_FILENAME))   # check.py's own test

    def first_run(self):
        inv = self.scan()
        lock_doc = self.lock_preview()
        self.emit(render.command("notice", "No grantlock.json yet: drafted one (output lock-preview-path). Review it "
                                 "and commit it as grantlock.json; this run passes.", title="GrantLock first run"))
        self.lines += render.first_run_summary(inv, lock_doc)
        return gate.EXIT_PASS

    def mode_check(self):
        if not self.has_lock():
            return self.first_run()
        inv = self.scan()
        fres = self.detect(["check", "--repo", self.ws, "--format", "json"], (0, 1))
        doc = self._doc(fres["stdout"], "grantlock.findings", "check output")
        if (doc.get("summary") or {}).get("exit_code") != fres["code"]:
            raise InternalError("grantlock check exit code %s disagrees with its findings JSON" % fres["code"])
        self.outputs["findings-path"] = self._write("findings", fres["stdout"])
        if self.opts["sarif"] == "true":
            sres = self.detect(["check", "--repo", self.ws, "--format", "sarif"], (0, 1))
            if sres["code"] != fres["code"]:
                raise InternalError("grantlock check --format sarif exited %s, --format json %s"
                                    % (sres["code"], fres["code"]))
            sdoc = self._doc(sres["stdout"], None, "SARIF output")
            if sdoc.get("version") != "2.1.0":
                raise InternalError("SARIF output is not SARIF 2.1.0")
            self.outputs["sarif-path"] = self._write("sarif", sres["stdout"])
        result = gate.classify(doc, inv, self.opts)
        code = gate.exit_code(result)
        for line in render.annotations(result, self.opts):
            self.emit(line)
        self.outputs["gate"] = "fail" if code else "pass"
        self.lines += render.check_summary(doc, result, self.opts, code)
        return code

    def mode_scan(self):
        inv = self.scan()
        self.lines += render.inventory_lines(inv)
        return gate.EXIT_PASS

    def mode_lock_preview(self):
        inv = self.scan()
        lock_doc = self.lock_preview()
        self.lines += render.lock_preview_summary(inv, lock_doc)
        return gate.EXIT_PASS

    def mode_evidence(self):
        if not self.has_lock():
            return self.first_run()
        args = ["evidence", "--repo", self.ws, "--output-dir", os.path.join(self.out_dir, FILES["evidence"])]
        if self.opts["previous_lock"]:
            raw = self.opts["previous_lock"]
            prev = os.path.normpath(raw if os.path.isabs(raw) else os.path.join(self.ws, raw))
            if not os.path.isfile(prev):
                raise InputError("previous-lock: %s is not a file" % raw)
            args += ["--previous-lock", prev]
        self.detect(args, (0,))
        ev_dir = os.path.join(self.out_dir, FILES["evidence"])
        try:
            with open(os.path.join(ev_dir, "grantlock-evidence.json"), "rb") as fh:
                ev = self._doc(fh.read(), "grantlock.evidence", "evidence JSON")
        except OSError:
            raise InternalError("grantlock evidence wrote no evidence JSON") from None
        if not os.path.isfile(os.path.join(ev_dir, "grantlock-evidence.md")):
            raise InternalError("grantlock evidence wrote no Markdown")
        self.outputs["evidence-dir"] = ev_dir
        self.lines += render.evidence_summary(ev)
        return gate.EXIT_PASS

    # --- output -----------------------------------------------------------------------------------------------------
    def emit(self, line):
        self.out.write(line + "\n")

    def finish(self, code, mode, surfaces):
        self.outputs["exit-code"] = str(code)
        self.outputs["surfaces"] = ("surfaces@" + surfaces) if surfaces else ""
        body = render.header(mode, surfaces, self.version) + self.lines
        text = "\n".join(body) + "\n"
        self.out.write(text)
        sp = self.env.get("GITHUB_STEP_SUMMARY")
        if sp:
            with open(sp, "a", encoding="utf-8") as fh:
                fh.write(text)
        op = self.env.get("GITHUB_OUTPUT")
        if op:
            with open(op, "a", encoding="utf-8") as fh:
                for k in OUTPUT_KEYS:
                    fh.write("%s=%s\n" % (k, str(self.outputs[k]).replace("\r", " ").replace("\n", " ")))
        return code


def run(work, env, runner=launcher.run, python=None, out=None):
    r = Run(env, work, runner, python or sys.executable, out or sys.stdout)
    os.makedirs(r.out_dir, exist_ok=True)
    opts, problems = read_inputs(env)
    r.opts = opts
    mode = opts["mode"]
    if problems:
        for p in problems:
            r.emit(render.command("error", p, title="GrantLock input"))
        r.lines.append("**Input error** (exit 2): " + "; ".join(render.cell(p) for p in problems))
        return r.finish(gate.EXIT_INPUT, mode, None)
    if mode in PAID_MODES:
        msg = ("mode %s is provided in Phase 2b (paid, with a licence) and is not available in this version of the "
               "Action. Nothing was run; use mode check, scan, lock-preview or evidence." % mode)
        r.emit(render.command("error", msg, title="GrantLock mode"))
        r.lines.append("**Not available** (exit 2): " + msg)
        return r.finish(gate.EXIT_INPUT, mode, None)
    errors = vendor_check.check(VENDOR)
    if errors:
        for e in errors:
            r.emit(render.command("error", e, title="GrantLock vendor check"))
        r.lines.append("**vendor check: FAIL** (%d mismatches); the detector was not run (exit 2)." % len(errors))
        return r.finish(vendor_check.EXIT_MISMATCH, mode, None)
    with open(os.path.join(VENDOR, vendor_check.MANIFEST_NAME), encoding="utf-8") as fh:
        surfaces = json.load(fh)["surfaces"]
    if opts["licence_key_given"]:
        r.emit(render.command("notice", "licence-key is accepted but not used by this version (paid features come "
                              "in Phase 2b); this run is free.", title="GrantLock licence"))
    ws = env.get("GITHUB_WORKSPACE") or ""
    if not ws or not os.path.isdir(ws):
        msg = "GITHUB_WORKSPACE is not a directory: %r" % ws
        r.emit(render.command("error", msg, title="GrantLock input"))
        r.lines.append("**Input error** (exit 2): " + render.cell(msg))
        return r.finish(gate.EXIT_INPUT, mode, surfaces)
    r.ws = os.path.abspath(ws)
    try:
        code = {"check": r.mode_check, "scan": r.mode_scan, "lock-preview": r.mode_lock_preview,
                "evidence": r.mode_evidence}[mode]()
    except InputError as e:
        r.emit(render.command("error", str(e), title="GrantLock input"))
        r.lines.append("**Input error** (exit 2): " + render.cell(e))
        code = gate.EXIT_INPUT
        r.outputs["gate"] = ""
    except Exception as e:  # noqa: BLE001  (§7.3: every internal error goes through on-error)
        msg = "internal error (%s): %s" % (type(e).__name__, e)
        warn = opts["on_error"] == "warn"
        r.emit(render.command("warning" if warn else "error", msg, title="GrantLock"))
        r.lines.append("**%s** — %s (`on-error: %s`, exit %d)." % (
            "Internal error, reported as a warning" if warn else "Internal error", render.cell(msg),
            opts["on_error"], 0 if warn else 2))
        code = gate.EXIT_PASS if warn else gate.EXIT_INPUT
        r.outputs["gate"] = ""
    return r.finish(code, mode, surfaces)


def main(argv=None):
    p = argparse.ArgumentParser(prog="python3 -E -s -B -m wrapper")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("run")
    s.add_argument("--work", required=True)
    args = p.parse_args(argv)
    if not os.path.isdir(args.work):
        sys.stdout.write(render.command("error", "--work is not a directory", title="GrantLock") + "\n")
        return gate.EXIT_INPUT
    return run(os.path.abspath(args.work), dict(os.environ))


if __name__ == "__main__":
    sys.exit(main())
