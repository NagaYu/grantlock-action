"""Step ③ detect: the launcher (BUSINESS-PHASE1-DESIGN.md §2.1 ③, §2.3 (1) (2) (6); T-2).

Every detector command runs in its own process, started as

    <python> -E -s -B -X utf8 -c <LAUNCHER> <vendor dir> {scan|check|lock|evidence} --repo <absolute tree root> ...

  * the working directory is a new, empty temporary directory (§2.3 (1)), removed afterwards. The verdict JSON holds
    paths relative to --repo only (inventory.py `_iter_files` uses os.path.relpath), so the working directory does
    not reach its bytes; it only has to be somewhere that holds nothing the detector could import or read;
  * --repo is the absolute path of the input tree;
  * LAUNCHER first replaces sys.path[0] -- with `-c` that entry is '' (the working directory) -- by the vendor
    directory's absolute path, removes that argument, and only then imports `grantlock.cli` and calls `main` with the
    remaining arguments (§2.3 (2)). Before the replacement it imports nothing but `sys` (built in). Neither the
    working directory nor the input tree is ever on sys.path, so a `yaml.py`, `grantlock/` or stdlib-named module
    planted in the input tree is never imported (the tests plant such files). `-I` is not combined with this
    launcher (§2.3 (2)): -E and -s already drop PYTHON* variables and the user site;
  * -B: no .pyc is written anywhere (vendor_check rejects any under vendor/).
  * -X utf8 and LF (T-12, measured on GitHub's Windows runner): -E ignores PYTHONUTF8 / PYTHONIOENCODING, so on Windows
    the detector's stdout was the locale's code page (cp1252) and text mode wrote CRLF. A non-ASCII name then made
    the detector fail (UnicodeEncodeError) and the inventory, findings and SARIF bytes differed from Linux and macOS.
    UTF-8 mode (-X utf8, not affected by -E) makes stdout UTF-8, and LAUNCHER sets its newline to LF before the
    detector is imported. The detector prints the same text; its stdout bytes are now the same on every runner.

  * an exception the detector does not catch (Action audit A-1): LAUNCHER sets sys.excepthook, after the vendor
    directory is on sys.path, to print the traceback and end the process with CRASH_EXIT (70). Python's own exit code
    for an uncaught exception is 1, which `grantlock check` also uses for "a critical finding"; 70 cannot be confused
    with any exit code of the detector (0, 1, 2, and 3 from a later detector version).
  * a time limit (`timeout`, DETECTOR_TIMEOUT seconds in wrapper/__main__.py, A-10): the process is killed and the
    result says `timed_out`.

The detector gets nothing but its own arguments: no mode, no licence state, no clock (I-4). Environment variables of
this Action (GL_*) are removed from the child's environment.

The arguments are those of the reference command of I-1, `python3 -m grantlock <cmd> --repo <tree root> ...`.
stdout is captured byte for byte; the wrapper writes it to the output files unchanged (I-1). On Linux and macOS
these are the bytes `python3 -m grantlock` prints; on Windows the public CLI itself prints CRLF in the locale's code
page, and the Action's bytes are the Linux / macOS ones.
"""
import os
import shutil
import subprocess
import sys
import tempfile

# One line, no double quotes and no backslashes (command-line quoting on every runner). Imports only `sys` before
# sys.path[0] is replaced. stdout's newline is fixed to LF (chr(10)) before the detector is imported (T-12). An
# uncaught exception ends the process with CRASH_EXIT after its traceback (A-1); `os` and `traceback` are standard
# modules (vendor/ holds neither name; vendor_check rejects any file MANIFEST does not list).
CRASH_EXIT = 70
LAUNCHER = ("import sys; v = sys.argv.pop(1); sys.path[0] = v; sys.stdout.reconfigure(newline=chr(10)); "
            "import os, traceback; sys.excepthook = lambda t, e, b: (traceback.print_exception(t, e, b), "
            "sys.stderr.flush(), os._exit(%d)); "
            "from grantlock.cli import main; sys.exit(main(sys.argv[1:]))" % CRASH_EXIT)
ENV_PREFIX = "GL_"


def child_env(environ):
    return {k: v for k, v in environ.items() if not k.startswith(ENV_PREFIX)}


def command(python, vendor_dir, args):
    return [python, "-E", "-s", "-B", "-X", "utf8", "-c", LAUNCHER, os.path.abspath(vendor_dir)] + list(args)


def run(vendor_dir, args, python=None, environ=None, temp_parent=None, timeout=None):
    """Run one detector command. Returns {"code", "stdout" (bytes), "stderr" (str), "message", "cwd", "timed_out"}.

    code is None when the process could not be started or was killed at `timeout` seconds (then timed_out is True).
    message is the detector's own one-line error (its `error: ...` line on stderr), or the last stderr line, or "".
    """
    cwd = tempfile.mkdtemp(prefix="grantlock-cwd-", dir=temp_parent)
    try:
        if os.listdir(cwd):   # mkdtemp makes a new directory; it can only be empty
            raise RuntimeError("detector working directory is not empty")
        try:
            p = subprocess.run(command(python or sys.executable, vendor_dir, args), cwd=cwd,
                               env=child_env(environ if environ is not None else os.environ),
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               timeout=timeout)
        except subprocess.TimeoutExpired:   # subprocess.run has killed the process
            return {"code": None, "stdout": b"", "stderr": "", "cwd": cwd, "timed_out": True,
                    "message": "no result within %s seconds" % timeout}
        except OSError as e:
            return {"code": None, "stdout": b"", "stderr": "", "cwd": cwd, "timed_out": False,
                    "message": "detector could not be started (%s)" % type(e).__name__}
    finally:
        shutil.rmtree(cwd, ignore_errors=True)
    err = p.stderr.decode("utf-8", "replace")
    lines = [l for l in err.strip().splitlines() if l.strip()]
    msg = next((l for l in lines if l.startswith("error: ")), lines[-1] if lines else "")
    return {"code": p.returncode, "stdout": p.stdout, "stderr": err, "message": msg[:300], "cwd": cwd,
            "timed_out": False}
