"""T-9 tests (BUSINESS-PHASE1-DESIGN.md §3.3, §3.6, §4.4, §11, §14.1 T-9): DEVELOPMENT.md checked against the code,
the design, the other Action documents and vendor/MANIFEST.json.

  python3 -B -m pytest action/tests/test_t9_development.py -p no:cacheprovider     (from the development repository)

  Names      every `module.NAME` reference resolves to a top-level name of that module (AST, exact name: a renamed
             function or constant fails even when the old name is still a substring of the new one)
  Paths      every file or directory named is in the repository; client file names are the ones SURFACES.md lists
  Commands   every ```bash command: scripts and modules exist, each --option is an exact string literal in the
             script, environment variables are exact string literals in the test they drive, the pip command equals
             build_vendor.py's, the M3 query equals design §11's; the commands without placeholders are run
  Constants  commit and tree ids, surfaces@YYYY-MM, third-party versions, jsonschema 4.17 series, the forbidden
             jsonschema >= 4.18 modules, EXPANDED_SOURCES, surfaces-update-g2 (input, default, values), E-n / D-n,
             __version__, the calendar (= design §4.4 and SURFACES.md), the M3 days and threshold (= design §11)
  Order      M4: development repository -> public repository -> rebuild -> release, publication approved separately
  M5         "Not done" exactly while the wrapper has no licence / Polar module
  Mutations  each check fails on a broken in-memory copy of the document or of the code

Word-level: tokens are compared whole (backticked tokens, AST names, quoted string literals, regex word boundaries),
never by substring. GRANTLOCK_ACTION_DIR selects another copy of the action directory (as in the T-2 and T-8a tests).
Nothing from vendor/ is imported into this process (the code is read as text and parsed with ast).
"""
import ast
import copy
import json
import os
import re
import shlex
import subprocess
import sys
import unittest

sys.dont_write_bytecode = True
TESTS = os.path.dirname(os.path.abspath(__file__))
REAL_ACTION = os.path.dirname(TESTS)
ACTION = os.path.abspath(os.environ.get("GRANTLOCK_ACTION_DIR") or REAL_ACTION)
DEV_REPO = os.path.dirname(REAL_ACTION)
DOC = "DEVELOPMENT.md"
ACTION_REPO = "NagaYu/grantlock-action"     # R-25, decided in T-12: written into design §11's query, never changed

# `alias.NAME` in DEVELOPMENT.md -> the module the name must be defined in (relative to the action directory).
MODULES = {
    "pins": "tools/pins.py",
    "build_vendor": "tools/build_vendor.py",
    "verify_source": "tools/verify_source.py",
    "surfaces": "wrapper/surfaces.py",
    "vendor_check": "wrapper/vendor_check.py",
    "gate": "wrapper/gate.py",
    "render": "wrapper/render.py",
    "model": "vendor/grantlock/model.py",
    "gha": "vendor/grantlock/parsers/gha.py",
}
# Names the document must mention (a section that silently drops one of them fails too).
REQUIRED_NAMES = {
    "pins.EXCEPTIONS", "pins.SOURCE_GRANTLOCK_TREE", "pins.SURFACES", "pins.WHEELS", "pins.THIRD_PARTY_TOP_LEVEL",
    "surfaces.SURFACES", "surfaces.ADDED_GHA_KEYS", "surfaces.EXPANDED_SOURCES", "surfaces.is_surfaces_update",
    "model.GHA_SCOPES", "model.GHA_SCOPE_LEVELS", "gha.normalize_permissions",
}
# Other text files the checks read (relative to the action directory, or "dev:" for the development repository).
FILES = sorted(set(MODULES.values()) | {
    "action.yml", "README.md", "SURFACES.md", "vendor/grantlock/__init__.py", "vendor/grantlock/schemas.py",
    "tests/test_vendor_identity.py", "tools/run_detector_tests_vendored.py", "tools/mutants.py",
})
DEV_FILES = ("BUSINESS-PHASE1-DESIGN.md", "DECISIONS.md", "M2-WATCHLIST.md")
# The tools named in M2-WATCHLIST.md (besides its owner/repository tokens, which are read from the file).
WATCHLIST_NAMES = ("GitGuardian", "zizmor", "Scorecard", "Kubescape", "NHI Governance", "GitHub workflow lockfiles",
                   "Agentic Workflows frontmatter")
# File names of third-party clients (not repository paths); each must be listed in SURFACES.md.
CLIENT_FILES = {".mcp.json", ".vscode/mcp.json", ".cursor/mcp.json", "claude_desktop_config.json",
                ".gemini/settings.json"}
EXTERNAL_PATHS = {".lock.yml", ".github/workflows/"}
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")
NOT_DONE = "**Not done (未実施).**"
LICENCE_MODULES = re.compile(r"^(licen[cs]e\w*|polar\w*)\.py$")
# Commands without placeholders that this test runs (cheap and read-only); the others are run in BUSINESS-PHASE2-9.md.
RUNNABLE = {
    "(cd action && python3 -E -s -B -m wrapper.vendor_check vendor)",
    "python3 -I -B action/tools/verify_source.py",
}


# ------------------------------------------------------------------------------------------------ context
def _read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def missing_dev_files(*rels):
    """T-12: the Action repository holds action/ only. A test that reads the development repository (design,
    DECISIONS, bench, the detector's fixtures, its git objects) is skipped with this reason when they are absent."""
    gone = [r for r in rels if not os.path.exists(os.path.join(DEV_REPO, r))]
    return ("needs the development repository's %s (not part of the Action repository)" % ", ".join(gone)) if gone \
        else None


def load():
    reason = missing_dev_files(*DEV_FILES)
    if reason:
        raise unittest.SkipTest(reason)
    ctx = {"doc": _read(os.path.join(ACTION, DOC)), "src": {}, "dev": {}}
    for rel in FILES:
        ctx["src"][rel] = _read(os.path.join(ACTION, rel))
    for rel in DEV_FILES:
        ctx["dev"][rel] = _read(os.path.join(DEV_REPO, rel))
    with open(os.path.join(ACTION, "vendor", "MANIFEST.json"), encoding="utf-8") as fh:
        ctx["manifest"] = json.load(fh)
    ctx["wrapper_files"] = sorted(os.listdir(os.path.join(ACTION, "wrapper")))
    return ctx


def top_level(source):
    """{name: ast node} of a module's top-level assignments, functions and classes."""
    out = {}
    for node in ast.parse(source).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out[node.name] = node
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                for n in ast.walk(t):
                    if isinstance(n, ast.Name):
                        out[n.id] = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            out[node.target.id] = node.value
    return out


def const(ctx, alias, name):
    return ast.literal_eval(top_level(ctx["src"][MODULES[alias]])[name])


def backticked(text):
    return re.findall(r"`([^`\n]+)`", text)


def section(doc, title):
    """The text of the '## ' section whose heading starts with title (up to the next '## ')."""
    m = re.search(r"^## " + re.escape(title) + r".*?$(.*?)(?=^## |\Z)", doc, re.M | re.S)
    return m.group(1) if m else ""


def bash_commands(doc):
    """Every ```bash block, one command per block (blocks hold one command each)."""
    return [b.strip() for b in re.findall(r"^```bash\n(.*?)^```", doc, re.M | re.S)]


def exists(rel):
    rel = rel.rstrip("/")
    if "/" not in rel:   # a bare file name: a tool, a wrapper module or a file at the root
        bases = (ACTION, os.path.join(ACTION, "tools"), os.path.join(ACTION, "wrapper"), DEV_REPO)
    else:
        bases = (ACTION, DEV_REPO)
    return any(os.path.exists(os.path.join(base, rel)) for base in bases)


# ------------------------------------------------------------------------------------------------ checks
def check_header(ctx):
    lines = ctx["doc"].splitlines()
    problems = []
    if not lines or not lines[0].startswith("# GrantLock Action"):
        problems.append("first line is not the title")
    if len(lines) < 3 or not lines[2].startswith("> ") or lines[2].startswith("> **[DRAFT]**"):
        problems.append("line 3 is not the plain '> ' banner (no [DRAFT] since publication, 2026-12-07)")
    if "[DRAFT" in ctx["doc"]:
        problems.append("a [DRAFT] marker is left")
    for title in ("M1. ", "M2. ", "M3. ", "M4. ", "M5. ", "Where records go", "Commands", "Calendar"):
        if not section(ctx["doc"], title):
            problems.append("no section '## %s'" % title)
    return problems


def check_names(ctx):
    problems = []
    found = set()
    for tok in backticked(ctx["doc"]):
        m = re.fullmatch(r"([a-z_]+)\.([A-Za-z_][A-Za-z0-9_]*)", tok)
        if not m or m.group(1) not in MODULES or m.group(2) in ("py", "md", "json", "yml"):
            continue   # not a reference, or a file name such as `build_vendor.py` (check_paths)
        found.add(tok)
        names = top_level(ctx["src"][MODULES[m.group(1)]])
        if m.group(2) not in names:
            problems.append("`%s`: %s has no top-level name %r" % (tok, MODULES[m.group(1)], m.group(2)))
    for tok in sorted(REQUIRED_NAMES - found):
        problems.append("`%s` is not mentioned" % tok)
    return problems


def check_paths(ctx):
    problems = []
    surfaces_md = set(backticked(ctx["src"]["SURFACES.md"]))
    for tok in set(backticked(ctx["doc"])):
        if " " in tok or "<" in tok or "=" in tok or tok.startswith(("http", "-", "/")):
            continue
        is_file = re.fullmatch(r"[\w.\-/]+\.(py|md|json|yml|yaml)", tok)
        is_dir = re.fullmatch(r"[\w.\-]+(/[\w.\-]+)*/", tok)
        if not (is_file or is_dir):
            continue
        if tok in CLIENT_FILES:
            if tok not in surfaces_md:
                problems.append("client file `%s` is not in SURFACES.md" % tok)
            continue
        if tok in EXTERNAL_PATHS:
            continue
        if not exists(tok):
            problems.append("path `%s` does not exist" % tok)
    for tok in CLIENT_FILES:
        if tok not in backticked(ctx["doc"]):
            problems.append("client file `%s` is not named" % tok)
    for name in ("MAINTENANCE-<YYYY>-Q<k>.md",):
        if name not in backticked(ctx["doc"]):
            problems.append("record file `%s` is not named" % name)
    for doc, heading in (("README.md", "After a surfaces update"), ("SURFACES.md", "Re-checks without a change"),
                         ("SURFACES.md", "Following the platforms")):
        if heading in ctx["doc"] and not re.search(r"^#+ %s\s*$" % re.escape(heading), ctx["src"][doc], re.M):
            problems.append("%s has no heading %r" % (doc, heading))
    return problems


def _literal(source, value):
    return re.search(r"""(?<![\w-])["']%s["'](?![\w-])""" % re.escape(value), source) is not None


def check_commands(ctx):
    problems = []
    cmds = bash_commands(ctx["doc"])
    if len(cmds) < 10:
        problems.append("only %d commands" % len(cmds))
    design = ctx["dev"]["BUSINESS-PHASE1-DESIGN.md"]
    m = re.search(r"検索式 `([^`]+)`", design)
    query = m.group(1).replace("<owner>/<action-repo>", ACTION_REPO) if m else None
    if "<owner>/<action-repo>" in ctx["doc"]:
        problems.append("the Action repository's name is still a placeholder (R-25, T-12)")
    owner = re.search(r"オーナー自身（`([^`]+)`）", design)
    for cmd in cmds:
        if "\n" in cmd:
            problems.append("a block holds more than one line: %r" % cmd[:60])
        words = shlex.split(cmd.replace("(", " ").replace(")", " ").replace("&&", " "))
        # scripts and their options
        for i, w in enumerate(words):
            if w.startswith("action/tools/") and w.endswith(".py"):
                rel = w[len("action/"):]
                if not exists(w):
                    problems.append("script %s does not exist" % w)
                    continue
                src = ctx["src"].get(rel) or _read(os.path.join(ACTION, rel))
                for opt in words[i + 1:]:
                    if opt.startswith("--") and opt != "--" and not _literal(src, opt):
                        problems.append("%s has no option %s" % (w, opt))
        if "-m" in words:
            mod = words[words.index("-m") + 1]
            if mod not in ("pytest",):
                rel = mod.replace(".", "/") + ".py"
                text = ctx["src"].get(rel)
                if text is None or 'if __name__ == "__main__"' not in text:
                    problems.append("module %s is not runnable from the action directory" % mod)
            else:
                targets = [w for w in words[words.index("-m") + 2:] if not w.startswith("-") and "/" in w or
                           w == "tests"]
                for t in targets:
                    if not exists(t):
                        problems.append("pytest target %s does not exist" % t)
        for var in re.findall(r"^([A-Z][A-Z0-9_]+)=", cmd):
            test = next((w for w in words if w.startswith("action/tests/")), None)
            src = ctx["src"].get(test[len("action/"):]) if test else None
            if src is None or not _literal(src, var):
                problems.append("environment variable %s is not read by %s" % (var, test))
        if words and words[0] == "pip":
            bv = re.search(r"`(pip download[^`]+)`", ctx["src"]["tools/build_vendor.py"].replace("\n", " "))
            if not bv or shlex.split(bv.group(1)) != words:
                problems.append("the pip command differs from build_vendor.py's")
        if words and words[0] == "gh" and "search/code" in words:
            q = next((words[i + 1][2:] for i, w in enumerate(words) if w == "-f" and words[i + 1].startswith("q=")),
                     None)
            if q != query:
                problems.append("M3 query %r != design §11 %r" % (q, query))
        if words and words[0] == "awk":
            m2 = re.search(r"tolower\(\$1\) !~ /\^([a-z0-9-]+)\\/", cmd)
            if not owner or not m2 or m2.group(1) != owner.group(1).lower():
                problems.append("awk does not exclude the owner %s" % (owner.group(1) if owner else None))
            if not re.search(r"\$2 == \"false\"", cmd):
                problems.append("awk does not exclude forks")
            if "\\.github\\/workflows\\/[^\\/]+$" not in cmd:
                problems.append("awk does not keep only paths directly under .github/workflows/")
    if query is None or ("`%s`" % query) not in ctx["doc"]:
        problems.append("the design's query is not quoted in DEVELOPMENT.md")
    return problems


def check_constants(ctx):
    problems = []
    doc = ctx["doc"]
    man = ctx["manifest"]
    pins = {n: const(ctx, "pins", n) for n in ("BASELINE_COMMIT", "BASELINE_GRANTLOCK_TREE", "SOURCE_GRANTLOCK_TREE",
                                                 "SURFACES", "PYYAML_VERSION", "WHEELS", "EXCEPTIONS",
                                                 "THIRD_PARTY_TOP_LEVEL")}
    known = {pins["BASELINE_COMMIT"], pins["BASELINE_GRANTLOCK_TREE"], pins["SOURCE_GRANTLOCK_TREE"],
             man["source"]["commit"]}
    for h in set(re.findall(r"(?<![0-9a-f])[0-9a-f]{40}(?![0-9a-f])", doc)):
        if h not in known:
            problems.append("unknown 40-hex id %s" % h)
    if man["source"]["commit"] not in doc:
        problems.append("the exception commit %s is not in the rebuild command" % man["source"]["commit"])
    for h in set(t for t in backticked(doc) if re.fullmatch(r"[0-9a-f]{7,12}", t)):
        if not any(k.startswith(h) for k in known) and not re.search(r"(?<![0-9a-f])%s(?![0-9a-f])" % h,
                                                                     ctx["dev"]["BUSINESS-PHASE1-DESIGN.md"]):
            problems.append("short id %s is neither pinned nor in the design" % h)
    # surfaces@YYYY-MM
    current = {pins["SURFACES"], const(ctx, "surfaces", "SURFACES"), man["surfaces"]}
    if len(current) != 1:
        problems.append("surfaces values disagree: %s" % sorted(current))
    for v in re.findall(r"surfaces@(\d{4}-\d{2})", doc):
        if v not in current:
            problems.append("surfaces@%s is not this version" % v)
    if not re.search(r"surfaces@\d{4}-\d{2}", doc):
        problems.append("the current surfaces version is not named")
    # third-party versions
    versions = {"PyYAML": pins["PYYAML_VERSION"]}
    versions.update({w["name"]: w["version"] for w in pins["WHEELS"]})
    for name, ver in re.findall(r"\b(PyYAML|jsonschema|attrs|pyrsistent)(?: |==)(\d+\.\d+\.\d+)\b", doc):
        if versions.get(name) != ver:
            problems.append("%s %s != pinned %s" % (name, ver, versions.get(name)))
    if not versions["jsonschema"].startswith("4.17."):
        problems.append("pinned jsonschema %s is not in the 4.17 series" % versions["jsonschema"])
    if not re.search(r"\b4\.17 series\b", doc):
        problems.append("the 4.17 series limit is not stated")
    m1 = section(doc, "M1. ")
    for mod in ("referencing", "rpds", "jsonschema_specifications"):
        if mod not in pins["THIRD_PARTY_TOP_LEVEL"]:
            problems.append("pins.THIRD_PARTY_TOP_LEVEL lacks %s" % mod)
        if mod not in backticked(m1):
            problems.append("`%s` is not named in M1" % mod)
    m = re.search(r"`(https://example\.invalid/grantlock/schema/)<type>/1\.0`", doc)
    if not m or not re.search(r'"\$id": "%s[a-z-]+/1\.0"' % re.escape(m.group(1)), ctx["src"]["vendor/grantlock/schemas.py"]):
        problems.append("the E-3 $id form is not the bundled schemas'")
    # ADDED_GHA_KEYS is cumulative from the public v1 (owner decision 2026-12-05; the T-2 test checks the constant)
    if not re.search(r"\bcumulative from the public v1\b", re.sub(r"\s+", " ", m1)):
        problems.append("M1.4 does not say that ADDED_GHA_KEYS is cumulative from the public v1")
    # EXPANDED_SOURCES and the surfaces-update-g2 input
    for v in const(ctx, "surfaces", "EXPANDED_SOURCES"):
        if v not in backticked(m1):
            problems.append("`%s` (EXPANDED_SOURCES) is not named in M1" % v)
    yml = ctx["src"]["action.yml"]
    blk = re.search(r"^  surfaces-update-g2:\n((?:    .*\n)+)", yml, re.M)
    if not blk:
        problems.append("action.yml has no input surfaces-update-g2")
    else:
        dflt = re.search(r"^    default: '?([a-z]+)'?$", blk.group(1), re.M)
        if not dflt or "`surfaces-update-g2: %s` (the default)" % dflt.group(1) not in doc:
            problems.append("the default of surfaces-update-g2 is not the document's")
        for v in re.findall(r"`surfaces-update-g2: ([a-z]+)`", doc):
            if not re.search(r"(?<![\w-])%s\b" % v, blk.group(1)):
                problems.append("surfaces-update-g2 has no value %s" % v)
    # exceptions and decisions
    exc = {e["id"]: e for e in pins["EXCEPTIONS"]}
    for e_id, d_id in re.findall(r"\b(E-\d+) \((?:DECISIONS )?(D-\d+)\)", doc):
        if e_id not in exc or not re.search(r"\b%s\b" % d_id, exc[e_id]["reason"]):
            problems.append("%s is not recorded with %s" % (e_id, d_id))
    for d_id in set(re.findall(r"\bD-\d+\b", doc)):
        if not re.search(r"^## %s " % d_id, ctx["dev"]["DECISIONS.md"], re.M):
            problems.append("%s is not in DECISIONS.md" % d_id)
    for e_id in set(re.findall(r"\bE-\d+\b", doc)):
        if e_id not in exc:
            problems.append("%s is not an exception in pins.EXCEPTIONS" % e_id)
    ver = const_from(ctx["src"]["vendor/grantlock/__init__.py"], "__version__")
    for v in re.findall(r"raised it to (\d+\.\d+\.\d+)", doc):
        if v != ver:
            problems.append("__version__ %s != bundled %s" % (v, ver))
    return problems


def const_from(source, name):
    return ast.literal_eval(top_level(source)[name])


def _months(text):
    return [m for m in re.findall(r"\b(%s)\b" % "|".join(MONTHS), text)]


def check_calendar(ctx):
    problems = []
    cal = section(ctx["doc"], "Calendar")
    rows = [r for r in cal.splitlines() if r.startswith("| ") and _months(r.split("|")[1])]
    got = [_months(r.split("|")[1]) for r in rows]
    design = ctx["dev"]["BUSINESS-PHASE1-DESIGN.md"]
    ds = re.search(r"^### 4\.4 .*?$(.*?)^- 手順", design, re.M | re.S)
    want = []
    if ds:
        for nums in re.findall(r"（([0-9・]+) 月）", ds.group(1)):
            mon = [MONTHS[int(n) - 1] for n in nums.split("・")]
            if mon not in want:
                want.append(mon)
    if not want or got != want:
        problems.append("calendar months %s != design §4.4 %s" % (got, want))
    sm = section(ctx["src"]["SURFACES.md"], "Following the platforms")
    sm_groups = [_months(g) for g in re.findall(r"\(([^)]*)\)", sm) if _months(g)]
    if sm_groups != got:
        problems.append("calendar months %s != SURFACES.md %s" % (got, sm_groups))
    m3 = section(ctx["doc"], "M3. ")
    days_doc = sorted(set(re.findall(r"T0\+(\d+) days", ctx["doc"])))
    days_design = sorted(set(re.findall(r"T0\+(\d+) 日", design)))
    if not days_doc or days_doc != days_design:
        problems.append("M3 days %s != design §11 %s" % (days_doc, days_design))
    th_design = re.findall(r"導入リポジトリが \*?\*?(\d+) 未満", design)
    th_doc = re.findall(r"\b(\d+) or more at T0\+", m3) + re.findall(r"Fewer than (\d+)\b", m3)
    if not th_design or not th_doc or set(th_doc) != set(th_design):
        problems.append("M3 threshold %s != design §11 %s" % (th_doc, th_design))
    return problems


def check_m4_order(ctx):
    problems = []
    m4 = section(ctx["doc"], "M4. ")
    rows = [r for r in m4.splitlines() if re.match(r"\| \d\. ", r)]
    want = (("development repository", None), ("public repository", "separate owner approval"),
            ("Rebuild the bundle", None), ("Release the Action", "separate owner approval"))
    if len(rows) != len(want):
        return ["M4 has %d steps, not %d" % (len(rows), len(want))]
    for i, (row, (what, approval)) in enumerate(zip(rows, want)):
        if not row.startswith("| %d. " % (i + 1)) or what not in row:
            problems.append("M4 step %d is not '%s': %s" % (i + 1, what, row[:60]))
        if approval and approval not in row:
            problems.append("M4 step %d lacks '%s'" % (i + 1, approval))
    return problems


def check_m2_unnamed(ctx):
    """P-6 (T-12): the published M2 keeps the procedure and the categories; the named tools stay in the development
    repository's M2-WATCHLIST.md. No tool, product or repository named there appears in DEVELOPMENT.md."""
    problems = []
    watch = ctx["dev"]["M2-WATCHLIST.md"]
    names = set(WATCHLIST_NAMES)
    for t in backticked(watch):
        if re.fullmatch(r"[\w.-]+/[\w.-]+", t):
            names |= {t, t.split("/")[1]}
    for n in sorted(names):
        if n not in watch:
            problems.append("watch-list name %r is not in M2-WATCHLIST.md" % n)
        if re.search(r"(?<![\w-])%s(?![\w-])" % re.escape(n), ctx["doc"], re.I):
            problems.append("DEVELOPMENT.md names %r from the development-only watch list" % n)
    if "`M2-WATCHLIST.md`" not in ctx["doc"]:
        problems.append("DEVELOPMENT.md M2 does not say where the watch list is kept")
    return problems


def check_m5(ctx):
    started = [f for f in ctx["wrapper_files"] if LICENCE_MODULES.match(f)]
    m5 = section(ctx["doc"], "M5. ")
    says_not_done = NOT_DONE in m5
    if started and says_not_done:
        return ["M5 says not done but the wrapper has %s" % started]
    if not started and not says_not_done:
        return ["M5 does not say %r while Phase 2b has not started" % NOT_DONE]
    return []


CHECKS = (check_header, check_names, check_paths, check_commands, check_constants, check_calendar, check_m4_order,
          check_m5)


# ------------------------------------------------------------------------------------------------ tests
class TestDevelopmentMd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx = load()

    def _ok(self, check):
        self.assertEqual(check(self.ctx), [])

    def test_header(self):
        self._ok(check_header)

    def test_names(self):
        self._ok(check_names)

    def test_paths(self):
        self._ok(check_paths)

    def test_commands(self):
        self._ok(check_commands)

    def test_constants(self):
        self._ok(check_constants)

    def test_calendar_and_demand(self):
        self._ok(check_calendar)

    def test_m4_order(self):
        self._ok(check_m4_order)

    def test_m5(self):
        self._ok(check_m5)

    def test_m2_unnamed(self):
        self._ok(check_m2_unnamed)

    @unittest.skipUnless(ACTION == REAL_ACTION, "runs only against the real action directory")
    def test_runnable_commands_run(self):
        cmds = bash_commands(self.ctx["doc"])
        self.assertTrue(RUNNABLE <= set(cmds), RUNNABLE - set(cmds))
        for cmd in sorted(RUNNABLE):
            p = subprocess.run(cmd, shell=True, cwd=DEV_REPO, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            self.assertEqual(p.returncode, 0, "%s\n%s" % (cmd, p.stdout.decode(errors="replace")))


def sub(text, old, new):
    assert old in text, old[:60]
    return text.replace(old, new, 1)


def mut_doc(old, new):
    def f(ctx):
        ctx["doc"] = sub(ctx["doc"], old, new)
    return f


def mut_src(rel, old, new):
    def f(ctx):
        ctx["src"][rel] = sub(ctx["src"][rel], old, new)
    return f


# (id, check, mutation, note). A mutation of the code shows that the document is checked against the code.
MUTATIONS = (
    ("code: function renamed, old name still a substring", check_names,
     mut_src("wrapper/surfaces.py", "def is_surfaces_update(", "def is_surfaces_update_g2("), "is_surfaces_update"),
    ("code: pins constant renamed", check_names,
     mut_src("tools/pins.py", "SOURCE_GRANTLOCK_TREE =", "SOURCE_TREE ="), None),
    ("code: detector table renamed, old name still a substring", check_names,
     mut_src("vendor/grantlock/model.py", "GHA_SCOPE_LEVELS:", "GHA_SCOPE_LEVELS_V2:"), "GHA_SCOPE_LEVELS"),
    ("doc: misspelt name", check_names, mut_doc("`surfaces.ADDED_GHA_KEYS`", "`surfaces.ADDED_GHA_KEY`"), None),
    ("doc: required name dropped", check_names,
     lambda c: c.__setitem__("doc", c["doc"].replace("`gha.normalize_permissions`", "the expansion")), None),
    ("code: option renamed, old name still a substring", check_commands,
     mut_src("tools/build_vendor.py", 'opt("--pyyaml-site")', 'opt("--pyyaml-site-dir")'), '"--pyyaml-site'),
    ("code: environment variable renamed", check_commands,
     lambda c: c["src"].__setitem__("tests/test_vendor_identity.py", c["src"]["tests/test_vendor_identity.py"]
                                    .replace('"GRANTLOCK_VENDOR_WHEELS"', '"GRANTLOCK_VENDOR_WHEELS_DIR"')), None),
    ("doc: script path typo", check_commands,
     mut_doc("python3 -I -B action/tools/verify_source.py", "python3 -I -B action/tools/verify_sources.py"), None),
    ("doc: module typo", check_commands, mut_doc("-m wrapper.vendor_check", "-m wrapper.vendorcheck"), None),
    ("doc: M3 query changed", check_commands,
     lambda c: c.__setitem__("doc", c["doc"].replace("\"NagaYu/grantlock-action@\" path", "\"NagaYu/grantlock-action\" path")),
     None),
    ("doc: M3 repository renamed", check_commands,
     lambda c: c.__setitem__("doc", c["doc"].replace("\"NagaYu/grantlock-action@\" path", "\"NagaYu/grantlock@\" path")),
     None),
    ("doc: M3 repository placeholder back", check_commands,
     mut_doc("written in once the Action repository's name was decided", "`<owner>/<action-repo>` is written in later"),
     None),
    ("doc: forks not excluded", check_commands, mut_doc('$2 == "false" && ', ""), None),
    ("doc: owner not excluded", check_commands, mut_doc("tolower($1) !~ /^nagayu\\// && ", ""), None),
    ("doc: pip version differs", check_commands, mut_doc("attrs==25.4.0 pyrsistent", "attrs==25.3.0 pyrsistent"),
     None),
    ("doc: path that does not exist", check_paths,
     mut_doc("`action/tools/run_detector_tests_vendored.py`", "`action/tools/run_vendored_tests.py`"), None),
    ("doc: client file not in SURFACES.md", check_paths, mut_doc("`.cursor/mcp.json`", "`.cursor/mcp.jsonc`"), None),
    ("code: README heading renamed", check_paths,
     mut_src("README.md", "### After a surfaces update", "### After a table update"), None),
    ("doc: unknown commit id", check_constants,
     mut_doc("c4926499ccd36cb61a50305cf1a521c13e40fa85", "c4926499ccd36cb61a50305cf1a521c13e40fa86"), None),
    ("doc: wrong surfaces version", check_constants, mut_doc("`surfaces@2026-12`", "`surfaces@2027-03`"), None),
    ("code: surfaces moved on in pins only", check_constants, mut_src("tools/pins.py", 'SURFACES = "2026-12"',
                                                                      'SURFACES = "2027-03"'), None),
    ("code: jsonschema 4.18 pinned", check_constants,
     mut_src("tools/pins.py", '"version": "4.17.3"', '"version": "4.18.0"'), None),
    ("doc: 4.17 series limit dropped", check_constants, mut_doc("4.17 series", "4.17 line"), None),
    ("code: referencing no longer forbidden", check_constants,
     mut_src("tools/pins.py", '"referencing", ', ""), None),
    ("code: default of surfaces-update-g2 changed", check_constants,
     lambda c: c["src"].__setitem__("action.yml", re.sub(r"(  surfaces-update-g2:\n(?:    .*\n)*?    default: )'warn'",
                                                         r"\1'fail'", c["src"]["action.yml"])), None),
    ("doc: ADDED_GHA_KEYS no longer cumulative", check_constants,
     mut_doc("It is cumulative from the public v1", "It holds only this update's keys"), None),
    ("doc: E-3 recorded with another decision", check_constants,
     mut_doc("E-3 (DECISIONS D-061)", "E-3 (DECISIONS D-060)"), None),
    ("code: __version__ changed", check_constants,
     mut_src("vendor/grantlock/__init__.py", '"0.2.0"', '"0.3.0"'), None),
    ("doc: calendar month changed", check_calendar,
     mut_doc("| March, June, September and December |", "| January, April, July and October |"), None),
    ("code: SURFACES.md months changed", check_calendar,
     mut_src("SURFACES.md", "(June, December)", "(May, November)"), None),
    ("doc: decision day changed", check_calendar,
     lambda c: c.__setitem__("doc", c["doc"].replace("T0+56 days", "T0+60 days")), None),
    ("doc: threshold changed", check_calendar, mut_doc("10 or more at T0+", "5 or more at T0+"), None),
    ("doc: M4 order swapped", check_m4_order,
     lambda c: c.__setitem__("doc", _swap_m4(c["doc"])), None),
    ("doc: M4 publication approval dropped", check_m4_order,
     mut_doc("| the public repository `NagaYu/grantlock` | separate owner approval",
             "| the public repository `NagaYu/grantlock` | the owner checks the work"), None),
    ("code: Phase 2b started (licence module added)", check_m5,
     lambda c: c.__setitem__("wrapper_files", c["wrapper_files"] + ["licence.py"]), None),
    ("doc: M5 no longer says not done", check_m5, mut_doc(NOT_DONE, "**Pending.**"), None),
    ("doc: [DRAFT] banner put back", check_header, mut_doc("> How the Action", "> **[DRAFT]** How the Action"), None),
    ("doc: [DRAFT] marker put back", check_header,
     mut_doc("Not re-read since the public v1 (U-6)", "`[DRAFT: U-6 — not re-read since the public v1]`"), None),
    ("doc: a named tool back in M2", check_m2_unnamed,
     mut_doc("| KT-2c | commercial non-human-identity", "| KT-2c | GitGuardian and other commercial non-human-identity"),
     None),
    ("doc: a watch-list repository back in M2", check_m2_unnamed,
     mut_doc("pin agent or CI configuration by content hash", "pin agent or CI configuration by content hash (mcp-lock)"),
     None),
)


def _swap_m4(doc):
    rows = [r for r in doc.splitlines() if re.match(r"\| [23]\. ", r)]
    assert len(rows) == 2
    a, b = rows
    return doc.replace(a, "\0").replace(b, a.replace("| 2. ", "| 3. ")).replace("\0", b.replace("| 3. ", "| 2. "))


class TestMutations(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx = load()

    def test_every_mutation_is_detected(self):
        self.assertGreaterEqual(len(MUTATIONS), 30)
        for name, check, mutate, still_substring in MUTATIONS:
            with self.subTest(name):
                ctx = copy.deepcopy(self.ctx)
                self.assertEqual(check(ctx), [], "the unmutated copy must pass")
                mutate(ctx)
                self.assertNotEqual(ctx, self.ctx, "mutation changed nothing")
                if still_substring:
                    # A substring comparison would still pass: the old name is inside the new one.
                    blob = "".join(ctx["src"].values())
                    self.assertIn(still_substring, blob)
                self.assertNotEqual(check(ctx), [], name)


if __name__ == "__main__":
    unittest.main()
