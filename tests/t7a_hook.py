"""T-7a probe (BUSINESS-PHASE1-DESIGN.md §2.2 I-4): executed inside a detector process before the launcher runs.

Not a test module and never part of the Action. The tests start the detector as

    <python> -E -s -B -c "import sys; exec(compile(open(sys.argv.pop(1)).read(), 't7a_hook', 'exec')); <LAUNCHER>"
             <this file> <record file> <vendor dir> <cmd> --repo <tree> ...

so that what follows the probe is the unchanged launcher.LAUNCHER. The probe

  * forbids sockets inside Python: an audit hook raises PermissionError on every `socket.*` event (connect,
    getaddrinfo, bind, sendto, ...), and records it;
  * records the other ways out: `urllib.Request` (urllib.request.urlopen), `http.client.connect`, `ftplib.*`,
    `smtplib.*`, `subprocess.Popen`, `os.system`, `os.exec*`, `os.posix_spawn*`, `os.fork`;
  * records, with a profile function, every call into a clock: any builtin of the `time` module (time, time_ns,
    monotonic, perf_counter, process_time, localtime, gmtime, ctime, asctime, strftime, clock_gettime, ...), and
    datetime/date now, utcnow, today, fromtimestamp, utcfromtimestamp;
  * records, once grantlock.cli.main has started, every Python-level call into urllib/request.py, http/client.py,
    socket.py, ssl.py, subprocess.py, and jsonschema's RefResolver.resolve_remote (the path that reaches urlopen in
    the vendored jsonschema 4.17.3);
  * counts, once main has started, calls to jsonschema's RefResolver.resolve (every $ref the validator follows)
    and resolve_remote, to show that references are followed and all of them stay inside the schema;
  * at exit writes {"events": [...], "armed": bool, "modules": {...}, "counters": {...}} to the record file.
    "modules" says whether urllib.request / socket / jsonschema.validators were loaded, to show that the urlopen
    path exists in the process and was not taken.

Imports before the launcher: sys, atexit, json (nothing that touches the clock or the network).
"""
import atexit
import json
import sys

_record_path = sys.argv.pop(1)
_events = []
_state = {"armed": False}
_counters = {"jsonschema.resolve": 0, "jsonschema.resolve_remote": 0}

_AUDIT_RAISE = ("socket.",)
_AUDIT_RECORD = ("socket.", "urllib.Request", "http.client.", "ftplib.", "smtplib.", "poplib.", "imaplib.",
                 "nntplib.", "telnetlib.", "webbrowser.", "subprocess.Popen", "os.system", "os.exec", "os.posix_spawn",
                 "os.spawn", "os.fork", "os.startfile", "ctypes.dlopen")
_DT_NAMES = {"now", "utcnow", "today", "fromtimestamp", "utcfromtimestamp"}
_NET_FILES = ("/urllib/request.py", "/http/client.py", "/socket.py", "/ssl.py", "/subprocess.py")


def _audit(event, args):
    if event.startswith(_AUDIT_RECORD):
        _events.append({"kind": "audit", "event": event})
    if event.startswith(_AUDIT_RAISE):
        raise PermissionError("t7a: sockets are forbidden in the detector process (%s)" % event)


def _profile(frame, event, arg):
    if event == "c_call":
        mod = getattr(arg, "__module__", None)
        owner = getattr(arg, "__self__", None)
        name = getattr(arg, "__name__", "")
        if mod == "time":
            _events.append({"kind": "clock", "call": "time." + name})
        elif name in _DT_NAMES and isinstance(owner, type) and getattr(owner, "__module__", "") in (
                "datetime", "_datetime", "_pydatetime"):
            _events.append({"kind": "clock", "call": "%s.%s" % (owner.__name__, name)})
    elif event == "call":
        code = frame.f_code
        fn = code.co_filename.replace("\\", "/")
        if not _state["armed"]:
            if code.co_name == "main" and fn.endswith("/grantlock/cli.py"):
                _state["armed"] = True
            return
        if fn.endswith(_NET_FILES):
            _events.append({"kind": "net-code", "call": "%s:%s" % ("/".join(fn.rsplit("/", 2)[-2:]), code.co_name)})
        elif fn.endswith("/jsonschema/validators.py") and code.co_name in ("resolve", "resolve_remote"):
            _counters["jsonschema." + code.co_name] += 1
            if code.co_name == "resolve_remote":
                _events.append({"kind": "net-code", "call": "jsonschema.RefResolver.resolve_remote"})
        elif fn.endswith("/datetime.py") and code.co_name in _DT_NAMES:   # pure-Python datetime, if used
            _events.append({"kind": "clock", "call": "datetime." + code.co_name})


def _write():
    sys.setprofile(None)
    mods = {m: (m in sys.modules) for m in ("urllib.request", "socket", "jsonschema.validators", "time",
                                            "datetime")}
    with open(_record_path, "w", encoding="utf-8") as fh:
        json.dump({"events": _events, "armed": _state["armed"], "modules": mods, "counters": _counters}, fh,
                  sort_keys=True)


atexit.register(_write)
sys.addaudithook(_audit)
sys.setprofile(_profile)
