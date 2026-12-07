"""U-3 (BUSINESS-PHASE1-DESIGN.md §2.3 (4), §15.1): run the detector's whole test suite (the development
repository's tests/) against vendor/ only. Development tool; needs pytest in the interpreter that runs it.

  <python> -B action/tools/run_detector_tests_vendored.py [--vendor <dir>] [--dev-repo <dir>] [-- <pytest args>]

The detector and every third-party module it reaches are imported from vendor/ and from nowhere else:
  - an import hook (first on sys.meta_path) resolves the top-level names grantlock, yaml, _yaml, jsonschema, attr,
    attrs, pyrsistent, referencing, rpds and jsonschema_specifications only inside vendor/. A name that is not
    vendored (referencing, rpds, jsonschema_specifications: jsonschema >= 4.18's dependencies; _yaml: PyYAML's C
    extension) raises ModuleNotFoundError instead of falling through to site-packages, so an installed
    jsonschema 4.25.1 can never be read, whatever sys.path or pytest's `pythonpath` puts first;
  - after the run, every loaded module under those names must have its file inside vendor/ (exit 3 otherwise);
  - bytecode is never written (vendor/ must stay byte-identical to MANIFEST; check 1 forbids __pycache__);
  - child processes the tests start (test_cli's `python -m grantlock`) cannot inherit the hook: they get vendor/
    through PYTHONPATH (ahead of site-packages) and PYTHONDONTWRITEBYTECODE=1. Run this with an interpreter that
    has no yaml / jsonschema of its own (U-3 uses a venv with pytest only), so a child cannot reach another copy.
Exit code: pytest's, or 3 when a guarded module came from outside vendor/ or vendor/ gained a __pycache__.
"""
import importlib.abc
import importlib.machinery
import os
import platform
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ACTION = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import pins  # noqa: E402

GUARDED = ("grantlock",) + pins.THIRD_PARTY_TOP_LEVEL


class VendorOnly(importlib.abc.MetaPathFinder):
    def __init__(self, vendor):
        self.vendor = vendor

    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".")[0] not in GUARDED or "." in fullname:
            return None   # submodules are found through their package's __path__, which is inside vendor/
        spec = importlib.machinery.PathFinder.find_spec(fullname, [self.vendor])
        if spec is None:
            raise ModuleNotFoundError("%s is not vendored; the U-3 runner does not look elsewhere" % fullname,
                                      name=fullname)
        return spec


def main(argv):
    if "--" in argv:
        i = argv.index("--")
        argv, pytest_args = argv[:i], argv[i + 1:]
    else:
        pytest_args = []

    def opt(name, default):
        return argv[argv.index(name) + 1] if name in argv else default

    vendor = os.path.abspath(opt("--vendor", os.path.join(ACTION, "vendor")))
    dev_repo = os.path.abspath(opt("--dev-repo", os.path.dirname(ACTION)))
    sys.meta_path.insert(0, VendorOnly(vendor))
    os.environ["PYTHONPATH"] = vendor
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    for name in list(sys.modules):
        if name.split(".")[0] in GUARDED:
            del sys.modules[name]
    import pytest

    print("U-3 runner: Python %s (%s), %s" % (platform.python_version(), sys.executable, platform.platform()))
    os.chdir(dev_repo)
    rc = pytest.main([os.path.join(dev_repo, "tests"), "-p", "no:cacheprovider", "-q"] + pytest_args)

    bad, used = [], {}
    for name, mod in sorted(sys.modules.items()):
        if name.split(".")[0] not in GUARDED or mod is None:
            continue
        f = getattr(mod, "__file__", None)
        if not f or os.path.commonpath([os.path.abspath(f), vendor]) != vendor:
            bad.append("%s from %s" % (name, f))
        else:
            used.setdefault(name.split(".")[0], os.path.relpath(os.path.dirname(f), vendor).split(os.sep)[0])
    pyc = [d for d, dn, _ in os.walk(vendor) if "__pycache__" in dn]
    print("U-3 runner: guarded top-level modules loaded from vendor/: %s" % ", ".join(sorted(used)))
    for name in ("referencing", "rpds", "jsonschema_specifications", "_yaml"):
        print("U-3 runner: %s loaded: %s" % (name, name in sys.modules and sys.modules[name] is not None))
    if bad or pyc:
        for b in bad:
            print("U-3 runner: OUTSIDE vendor/: " + b)
        for d in pyc:
            print("U-3 runner: __pycache__ written under " + d)
        return 3
    return int(rc)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
