"""T-8a tests (BUSINESS-PHASE1-DESIGN.md §4.2, §8.2, §9, §10, §13, §14.1 T-8a; BUSINESS-GATE0.md §3.3): the free
documents README.md, SURFACES.md, EULA.md and THIRD_PARTY.md checked against the design, the implementation
(action.yml, wrapper/, the bundled detector) and vendor/MANIFEST.json.

  python3 -B -m pytest action/tests/test_t8a_docs.py -p no:cacheprovider     (from the development repository's root)

  Markers    a plain '> ' status banner at the top of every document (no [DRAFT] since publication, 2026-12-07); no
             marker left (count pinned below at 0); no legal item of design §13 placed (all resolved 2026-12-07)
  Wording    the "do not use" phrases of design §9.4 are absent; no paid terms, price or Polar (T-8b, T-10, T-11);
             the same over the whole action.yml (T-12)
  GATE 2     the disclosure is in README.md: GATE 2 still FAIL with the v2 numbers, and for 0.3.0 (D-076) both the
             v3 FAIL and the v4 PASS with its limits (the source text stays in the development repository);
             published numbers only
  Surfaces   SURFACES.md tables = the bundled detector's tables and wrapper/surfaces.py (resolves the T-2 skip)
  README     modes, inputs, defaults, outputs, exit codes, exclude-paths, what is not read = action.yml and wrapper/
  Bundle     THIRD_PARTY.md = vendor/MANIFEST.json and the bundled licence files
  Mutations  each check fails on a broken in-memory copy (tests that the checks can fail)

Every check is a function returning a list of problems; the tests assert that the list is empty for the real
documents and not empty for each mutation. GRANTLOCK_ACTION_DIR selects another copy of the action directory (as in
the T-2 tests), so a broken copy on disk can be checked too. The detector's constants are read in a child process
with the bundled packages (-E -s -B), so nothing is imported from vendor/ into this process and no __pycache__ is
written.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import unittest

sys.dont_write_bytecode = True
TESTS = os.path.dirname(os.path.abspath(__file__))
ACTION = os.path.abspath(os.environ.get("GRANTLOCK_ACTION_DIR") or os.path.dirname(TESTS))
DEV_REPO = os.path.dirname(os.path.dirname(TESTS))
VENDOR = os.path.join(ACTION, "vendor")
DESIGN = os.path.join(DEV_REPO, "BUSINESS-PHASE1-DESIGN.md")
PUBLIC_README = os.path.join(os.path.dirname(DEV_REPO), "GrantLock-public", "README.md")
# The source of the 0.3.0 disclosure text: a report in the development repository (export_action.py replaces this
# block in the Action repository, where the comparison is skipped).
DISCLOSURE_SOURCE = None   # the comparison with the source text runs in the development repository
EARLIER_EULAS = []   # the comparison with earlier products' EULAs runs in the development repository
BASELINE_TREE = "058b1bafec598115f14059b582d96d02ed83d64b"
ACTION_REPO = "NagaYu/grantlock-action"     # R-25, decided in T-12 (2026-12-05)
# T-12 publication (2026-12-07): the EULA's first sentence, and the disclosure kept next to it.
EULA_APPLIES = ("This licence applies to the Action as published in `%s`, from its first public release (`v1`)."
                % ACTION_REPO)
EULA_NO_LAWYER = "No lawyer has read this licence, and it gives no legal advice."
DOCS = ("README.md", "SURFACES.md", "EULA.md", "THIRD_PARTY.md")
sys.path.insert(0, ACTION)
from wrapper import __main__ as wmain  # noqa: E402
from wrapper import gate, paths, render, surfaces  # noqa: E402

# ------------------------------------------------------------------------------------------------ pinned expectations
# Marker count per document: {kind: count}. Changing a document's markers means changing this table on purpose.
# T-12 publication (owner decisions 2026-12-07): every [LEGAL REVIEW …] marker resolved as owner-approved and removed
# (README 4, SURFACES 1, EULA 12, THIRD_PARTY 2), and every [DRAFT] marker resolved (README 4, SURFACES 5, EULA 5,
# THIRD_PARTY 5, banners included): owner decisions, measurements of 2026-12-07, or a plain statement of what was not
# checked. BUSINESS-PHASE2-12-PUBLICATION.md lists each one.
EXPECTED_MARKERS = {
    "README.md": {"DRAFT": 0, "LEGAL REVIEW": 0},
    "SURFACES.md": {"DRAFT": 0, "LEGAL REVIEW": 0},
    "EULA.md": {"DRAFT": 0, "LEGAL REVIEW": 0},
    "THIRD_PARTY.md": {"DRAFT": 0, "LEGAL REVIEW": 0},
}
# Design §13: the items that concern the free Action, and where each is placed. Until 2026-12-07 they were placed
# as markers (L-1, L-2, L-6, L-7: README + EULA; L-4: SURFACES + EULA + THIRD_PARTY; L-8: EULA ×2; L-10: EULA +
# THIRD_PARTY); the owner's decision of 2026-12-07 resolved them, so none is placed now.
FREE_LEGAL = {
    "L-1": {},    # NIST SP 800-53 in the evidence pack
    "L-2": {},    # SOC 2 in the evidence pack
    "L-4": {},    # third-party specification tables
    "L-6": {},    # values never read; privacy
    "L-7": {},    # surfaces binding, GATE 2 disclosure, false positives / misses
    "L-8": {},    # EULA vs the public LICENSE and gating (§2); transfer (§8)
    "L-10": {},   # bundled third-party software
}
# Paid or outside the Action's documents: P5 audits (L-3), GrantBench (L-5), the org lock (L-9),
# demand measurement (L-11), direct-billed audits (L-12).
NOT_FREE_LEGAL = ("L-3", "L-5", "L-9", "L-11", "L-12")

# Design §9.4 "使わない" and the paid scope of T-8b / T-10 / T-11, as patterns over flattened text (case-insensitive).
BANNED = {
    "over-privilege detection (§9.4)": r"over-?privileg|over-?permission|excessive (permission|privilege|scope)|過大権限",
    "agent configuration lockfile (§9.4)": r"agent\w*[- ](config\w*[- ])?lock ?files?\b|lock ?files? for (your |an? )?"
                                           r"(ai[- ])?agent|エージェント設定のロックファイル",
    "stopping / blocking PRs (§9.4, P2 frozen)": r"\b(block|stop|prevent|halt)(s|ed|ing)?\b[^.]{0,20}\b(pull requests?|"
                                                 r"prs?|merges?)\b|PR を止める|PRを止める|ブロック",
    "step-0 B numbers (§9.4)": r"\b(62|55|188|11 of 17)\b",
    "track record in organisations (§9.4)": r"trusted by|used by \d|proven (in|at|by)|helped (teams|organi[sz]ations|"
                                            r"companies)|組織で役立",
}
PAID_TOPICS = r"\bpolar\b|US\$|\$\s?240|\bprice\b|\bpricing\b|per github (account|organi[sz]ation)|LICENSE-PAID-TERMS"
DESIGN_GATE_LINES_SKIP = "[PHASE 2: results]"


# ------------------------------------------------------------------------------------------------ helpers
def skip_without_design(tc):
    """T-12: the §9.1 text comes from the design, which stays in the development repository."""
    if not os.path.exists(DESIGN):
        tc.skipTest("needs the development repository's BUSINESS-PHASE1-DESIGN.md (not part of the Action repository)")


def read(name, base=ACTION):
    with open(os.path.join(base, name), encoding="utf-8") as fh:
        return fh.read()


def docs():
    return {d: read(d) for d in DOCS}


def flat(text):
    return re.sub(r"\s+", " ", re.sub(r"(?m)^>[ \t]?", "", text)).strip()


def section(text, heading):
    m = re.search(r"^(#{1,6}) %s\n(.*?)(?=^#{1,%d} |\Z)" % (re.escape(heading), 6), text, re.S | re.M)
    if not m:
        return None
    level = len(m.group(1))
    m2 = re.search(r"^#{1,6} %s\n(.*?)(?=^#{1,%d} |\Z)" % (re.escape(heading), level), text, re.S | re.M)
    return m2.group(1)


def cells(line):
    return [c.strip() for c in re.split(r"(?<!\\)\|", line.strip())[1:-1]]


def tables(block):
    out, cur = [], None
    for line in (block or "").splitlines() + [""]:
        if line.startswith("|"):
            if cur is None:
                cur = [cells(line), [], False]
            elif re.match(r"^\|(\s*:?-+:?\s*\|)+\s*$", line):
                cur[2] = True
            elif cur[2]:
                cur[1].append(cells(line))
        elif cur is not None:
            out.append((cur[0], cur[1]))
            cur = None
    return out


def table(block, *header):
    for head, rows in tables(block):
        if tuple(head[:len(header)]) == header:
            return rows
    return None


def ticks(text):
    return re.findall(r"`([^`]+)`", text)


MARKER_START = re.compile(r"\[(DRAFT|LEGAL REVIEW|UNSET|PHASE 2|TODO)\b")


def markers(text):
    """Every [DRAFT…], [LEGAL REVIEW…], [UNSET…], [PHASE 2…], [TODO…] with its full text (nested brackets allowed)."""
    out = []
    for m in MARKER_START.finditer(text):
        depth, i = 0, m.start()
        while i < len(text):
            if text[i] == "[":
                depth += 1
            elif text[i] == "]":
                depth -= 1
                if depth == 0:
                    break
            i += 1
        out.append(text[m.start():i + 1] if depth == 0 else text[m.start():m.start() + 60] + " (unclosed)")
    return out


_CONST = {}


def detector_constants():
    """The bundled detector's tables and action.yml, read in a child process with the bundled packages."""
    if not _CONST:
        prog = r"""
import json, sys
sys.path[0] = sys.argv[1]
import yaml
from grantlock import inventory, model, owners
from grantlock.parsers import compose, dotenv, gha, k8s, terraform
def s(x): return sorted(x)
print(json.dumps({
  "GHA_SCOPES": list(model.GHA_SCOPES),
  "GHA_SCOPE_LEVELS": {k: list(v) for k, v in model.GHA_SCOPE_LEVELS.items()},
  "AUTH_ACTIONS": {k: {"provider": v["provider"], "static": s(v["static_inputs"]), "subject": list(v["subject_inputs"])}
                   for k, v in gha.AUTH_ACTIONS.items()},
  "FEDERATION_ANNOTATIONS": k8s.FEDERATION_ANNOTATIONS,
  "K8S_KINDS": s(k8s.WORKLOAD_KINDS | k8s.RBAC_ROLE_KINDS | k8s.RBAC_BINDING_KINDS),
  "TF_PRINCIPALS": terraform._PROVIDER_OF,
  "TF_STATIC": {k: v[0] for k, v in terraform.STATIC_KEY_TYPES.items()},
  "TF_CONSUMERS": s(terraform.CONSUMER_TYPES),
  "TF_PROVIDER_BLOCKS": s(terraform.PROVIDER_CREDENTIALS),
  "ENV_TEMPLATES": s(dotenv.TEMPLATE_SUFFIXES),
  "COMPOSE_NON_ENV": s(compose._NON_ENV),
  "SKIP_DIRS": s(inventory.SKIP_DIRS),
  "SKIP_JSON": s(inventory.SKIP_JSON),
  "MAX_BYTES": inventory.MAX_BYTES,
  "CODEOWNERS": list(owners.CODEOWNERS_LOCATIONS),
  "VERSION": __import__("grantlock").__version__,
  "ACTION_YML": yaml.safe_load(open(sys.argv[2], encoding="utf-8")),
}))
"""
        p = subprocess.run([sys.executable, "-E", "-s", "-B", "-c", prog, VENDOR, os.path.join(ACTION, "action.yml")],
                           capture_output=True, text=True, check=True)
        _CONST.update(json.loads(p.stdout))
    return _CONST


def manifest():
    with open(os.path.join(VENDOR, "MANIFEST.json"), encoding="utf-8") as fh:
        return json.load(fh)


def sha256_file(p):
    with open(p, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


# ------------------------------------------------------------------------------------------------ checks
def check_markers(texts):
    problems = []
    for name, text in texts.items():
        lines = text.split("\n")
        if len(lines) < 3 or not lines[0].startswith("# ") or lines[1] or not lines[2].startswith("> ") \
                or lines[2].startswith("> **[DRAFT]**"):
            problems.append("%s: does not open with a plain '> ' banner (no [DRAFT] since publication)" % name)
        found = markers(text)
        count = {"DRAFT": 0, "LEGAL REVIEW": 0}
        for mk in found:
            if mk in ("[DRAFT …]", "[DRAFT: …]", "[LEGAL REVIEW …]"):      # the banner naming the convention, not a marker
                continue
            if re.fullmatch(r"\[DRAFT\]", mk) or re.fullmatch(r"\[DRAFT: .*\S\]", mk, re.S):
                count["DRAFT"] += 1
            elif re.fullmatch(r"\[LEGAL REVIEW( L-\d+)?: .*\S\]", mk, re.S):
                count["LEGAL REVIEW"] += 1
            else:
                problems.append("%s: marker of a form not used in these documents: %r" % (name, mk[:60]))
        if count != EXPECTED_MARKERS.get(name):
            problems.append("%s: markers %r, expected %r" % (name, count, EXPECTED_MARKERS.get(name)))
    placed = {}
    for name, text in texts.items():
        for mk in markers(text):
            m = re.match(r"\[LEGAL REVIEW (L-\d+):", mk)
            if m:
                where = placed.setdefault(m.group(1), {})
                where[name] = where.get(name, 0) + 1
    for item, where in FREE_LEGAL.items():
        if placed.get(item, {}) != where:
            problems.append("%s placed %r, expected %r" % (item, placed.get(item, {}), where))
    for item in NOT_FREE_LEGAL:
        if item in placed:
            problems.append("%s (not a free item) placed in %s" % (item, sorted(placed[item])))
    for item in set(placed) - set(FREE_LEGAL) - set(NOT_FREE_LEGAL):
        problems.append("%s is not an item of design §13" % item)
    return problems


def check_wording(texts):
    problems = []
    for name, text in texts.items():
        body = flat(text)
        for what, pat in BANNED.items():
            for m in re.finditer(pat, body, re.I):
                problems.append("%s: %s: %r" % (name, what, body[max(0, m.start() - 30):m.end() + 30]))
        for m in re.finditer(PAID_TOPICS, body, re.I):
            problems.append("%s: paid terms / price / Polar belong to T-8b, T-10, T-11: %r"
                            % (name, body[max(0, m.start() - 30):m.end() + 30]))
    return problems


def design_gate_block():
    text = read("BUSINESS-PHASE1-DESIGN.md", DEV_REPO)
    m = re.search(r"### 9\.1 .*?```markdown\n(.*?)```", text, re.S)
    return m.group(1)


# 0.3.0 (D-076): the accuracy record keeps the heading and the v2 FAIL, and adds holdout v3 (FAIL) and v4 (PASS)
# with the limits of the evidence. The source of the 0.3.0 text is DISCLOSURE_SOURCE (development repository); its
# bullets after the first are required verbatim when that file is present. The design's §9.1 text described v0.2.0.
GATE2_REQUIRED = (
    "**The formal GATE 2 result is still FAIL.** On sealed holdout v2 (written by a second independent author) recall "
    "was within the bar (G2 7/8, G3 7/8, G7 8/8; mean 91.7%), but **5 of 16 clean cases produced false positives** "
    "(limit: 5%).",
    "holdout v3 (160 cases, rules D-062 to D-065 only): **failed** the pre-registered bar, because inline-secret (G1) "
    "recall was 7/10 against 80%.",
    "holdout v4 (160 cases, the 0.3.0 rules): **passed** the same bar.",
    "A pass of this bar is not a GATE 2 pass.",
    "9/10 is consistent with a true recall as low as about 61%. G1 and G7 are each one miss away from the bar.",
    "Known gap found by v4:",
    "Neither comes from an independent author.",
    "What this means for you: the free `check` gate is the same gate as the CLI. It fails only on new critical "
    "findings, and the false-positive record above applies to it.",
)
GATE2_DISCLOSURE = (
    "Disclosure: GrantLock failed its sealed GATE 2 (holdout v2: 5 of 16 clean cases had false positives against a 5% "
    "limit; recall was within the bar), and GATE 2 stays failed. The detection rules in this version (detector 0.3.1, "
    "the same rules as 0.3.0) then failed one new sealed corpus (holdout v3: inline-secret recall 7/10) and passed "
    "the next (holdout v4), with one case to spare in two classes; neither corpus was written by an independent "
    "author.")
NUMBER = r"\b\d+/\d+\b|\d+(?:\.\d+)?%"


def source_bullets():
    """The bullets of the source's English disclosure text (flattened, nested ones separately), or None without it."""
    if DISCLOSURE_SOURCE is None or not os.path.exists(DISCLOSURE_SOURCE[0]):
        return None
    m = re.search(re.escape(DISCLOSURE_SOURCE[1]) + r".*?\n((?:> [^\n]*\n)+)", read(DISCLOSURE_SOURCE[0], "/"), re.S)
    if not m:
        return []
    quote = re.sub(r"(?m)^> ?", "", m.group(1))
    return [flat(re.sub(r"^\s*- ", "", b)) for b in re.split(r"\n(?=\s*- )", quote) if b.strip()]


def check_gate2(readme):
    """The accuracy record (0.3.0): the heading, GATE 2 still FAIL with the v2 numbers, v3 FAIL and v4 PASS with the
    limits, the README's opening disclosure, published numbers only, and the bundled release as in MANIFEST."""
    problems = []
    body = flat(readme)
    if "[PHASE 2" in readme:
        problems.append("README.md: the [PHASE 2: …] placeholder is still there")
    sec = section(readme, "Accuracy record: GATE 2 is FAIL (disclosed)")
    if sec is None:
        return problems + ["README.md: no 'Accuracy record: GATE 2 is FAIL (disclosed)' section"]
    fsec = flat(sec)
    for p in GATE2_REQUIRED:
        if p not in fsec:
            problems.append("README.md: accuracy record text missing: %r" % p[:80])
    source = source_bullets()
    if source == []:
        problems.append("the disclosure source text was not found")
    for b in (source or [])[1:]:
        if b not in fsec:
            problems.append("README.md: disclosure source text missing: %r" % b[:80])
    if GATE2_DISCLOSURE not in body:
        problems.append("README.md: the opening disclosure paragraph is missing")
    # no new numbers: every fraction / percentage in the section is a published one
    published = set()
    if os.path.exists(DESIGN):
        published |= set(re.findall(NUMBER, flat(design_gate_block())))
    if os.path.exists(PUBLIC_README):
        published |= set(re.findall(NUMBER, read(PUBLIC_README, "/")))
    if source:
        published |= set(re.findall(NUMBER, " ".join(source)))
    for n in set(re.findall(NUMBER, fsec)) - published:
        problems.append("README.md: number %r in the accuracy record is not a published one" % n)
    mf = manifest()
    if [e["id"] for e in mf["exceptions"]] != ["E-1", "E-2", "E-3", "E-4", "E-5"] or "plus five recorded changes" not in body:
        problems.append("README.md: the number of changes to v1 does not match vendor/MANIFEST.json")
    rel = mf.get("public_release") or {}
    if "commit `%s`, release `%s`" % ((rel.get("commit") or "")[:7], rel.get("tag")) not in fsec:
        problems.append("README.md: the bundled release is not MANIFEST's public_release")
    return problems


def check_surfaces(text):
    c = detector_constants()
    problems = []
    if "`surfaces@%s`" % surfaces.SURFACES not in text.split("\n", 1)[0]:
        problems.append("SURFACES.md: the title does not name surfaces@%s" % surfaces.SURFACES)
    if manifest()["surfaces"] != surfaces.SURFACES or '"surfaces": "%s"' % surfaces.SURFACES not in text:
        problems.append("SURFACES.md / MANIFEST / wrapper/surfaces.py disagree on the surfaces version")
    rows = table(section(text, "GitHub Actions `permissions:` keys"), "Key", "Levels", "Public v1 (`f454046`)",
                 "`surfaces@2026-12`")
    if rows is None:
        return problems + ["SURFACES.md: no GitHub Actions key table"]
    keys = [ticks(r[0])[0] for r in rows]
    if keys != c["GHA_SCOPES"]:
        problems.append("SURFACES.md: keys %r != GHA_SCOPES %r" % (keys, c["GHA_SCOPES"]))
    for r in rows:
        k = ticks(r[0])[0]
        lv = [x.strip() for x in r[1].split(",")]
        if lv != c["GHA_SCOPE_LEVELS"].get(k):
            problems.append("SURFACES.md: %s levels %r != %r" % (k, lv, c["GHA_SCOPE_LEVELS"].get(k)))
        added = r[3] == "added"
        if added != (k in surfaces.ADDED_GHA_KEYS) or (r[2] == "no") != added or r[3] not in ("added", "unchanged"):
            problems.append("SURFACES.md: %s row (%s / %s) disagrees with ADDED_GHA_KEYS" % (k, r[2], r[3]))
    if len(rows) != 17 or "17 keys" not in text:
        problems.append("SURFACES.md: not 17 keys")
    n_read = sum(1 for v in c["GHA_SCOPE_LEVELS"].values() if "read" in v)
    if "(%d keys)" % n_read not in flat(text):
        problems.append("SURFACES.md: the read-all count is not %d" % n_read)
    removed = "Removed from the table: `repository-projects`"
    b = subprocess.run(["git", "-C", DEV_REPO, "show", BASELINE_TREE + ":model.py"], capture_output=True, text=True)
    if b.returncode == 0:
        m = re.search(r"GHA_SCOPES = \[(.*?)\]", b.stdout, re.S)
        old = re.findall(r'"([a-z-]+)"', m.group(1))
        gone = sorted(set(old) - set(c["GHA_SCOPES"]))
        removed = "Removed from the table: " + ", ".join("`%s`" % k for k in gone)
        if tuple(sorted(set(c["GHA_SCOPES"]) - set(old))) != surfaces.ADDED_GHA_KEYS or len(old) != 13:
            problems.append("public v1 table vs ADDED_GHA_KEYS")
    if removed not in text:
        problems.append("SURFACES.md: missing %r" % removed)
    # federated authentication actions
    rows = table(section(text, "GitHub Actions: federated authentication actions"), "Action (`uses:`)", "Provider")
    got = {ticks(r[0])[0]: {"provider": r[1], "static": sorted(ticks(r[2])), "subject": ticks(r[3])}
           for r in rows or []}
    if got != c["AUTH_ACTIONS"]:
        problems.append("SURFACES.md: federated actions table != gha.AUTH_ACTIONS")
    # Kubernetes
    k8s = section(text, "Kubernetes (with a reservation)") or ""
    rows = table(k8s, "Annotation", "Provider") or []
    if {ticks(r[0])[0]: r[1] for r in rows} != c["FEDERATION_ANNOTATIONS"]:
        problems.append("SURFACES.md: Kubernetes annotations != k8s.FEDERATION_ANNOTATIONS")
    kinds = set(ticks(k8s.split("Workload-identity")[0]))
    if kinds != set(c["K8S_KINDS"]) | {"ServiceAccount", "Secret", "SealedSecret"}:
        problems.append("SURFACES.md: Kubernetes kinds %r" % sorted(kinds ^ (set(c["K8S_KINDS"]) |
                                                                              {"ServiceAccount", "Secret",
                                                                               "SealedSecret"})))
    # Terraform
    tf = section(text, "Terraform (with a reservation)") or ""
    parts = tf.split("Static keys:")
    if len(parts) != 2:
        problems.append("SURFACES.md: Terraform section has no 'Static keys:' table")
        parts = [tf, ""]
    if {ticks(r[0])[0]: r[1] for r in table(parts[0], "Resource type", "Provider") or []} != c["TF_PRINCIPALS"]:
        problems.append("SURFACES.md: Terraform principals != terraform._PROVIDER_OF")
    if {ticks(r[0])[0]: r[1] for r in table(parts[1], "Resource type", "Provider") or []} != c["TF_STATIC"]:
        problems.append("SURFACES.md: Terraform static keys != terraform.STATIC_KEY_TYPES")
    cons = re.search(r"Consumers \(resources that run as a principal\):(.*?)\n\n", tf, re.S)
    if not cons or sorted(ticks(cons.group(1))) != c["TF_CONSUMERS"]:
        problems.append("SURFACES.md: Terraform consumers != terraform.CONSUMER_TYPES")
    blocks = re.search(r"Provider blocks (.*?):", tf)
    if not blocks or sorted(ticks(blocks.group(1))) != c["TF_PROVIDER_BLOCKS"]:
        problems.append("SURFACES.md: Terraform provider blocks != terraform.PROVIDER_CREDENTIALS")
    # .env, compose, files never read
    env = section(text, "`.env` and docker-compose") or ""
    tmpl = re.search(r"Template files \((.*?)\)", env, re.S)
    if not tmpl or sorted(t[len(".env."):] for t in ticks(tmpl.group(1))) != c["ENV_TEMPLATES"]:
        problems.append("SURFACES.md: .env templates != dotenv.TEMPLATE_SUFFIXES")
    non_env = re.search(r"unless any piece is (.*?)\.\n", env, re.S)
    if not non_env or sorted(ticks(non_env.group(1))) != c["COMPOSE_NON_ENV"]:
        problems.append("SURFACES.md: compose non-environment parts != compose._NON_ENV")
    never = re.search(r"\.\s+((?:`[^`]+`,?\s*(?:and\s+)?)+)are never read as configuration", flat(text))
    if not never or sorted(ticks(never.group(1))) != c["SKIP_JSON"]:
        problems.append("SURFACES.md: files never read != inventory.SKIP_JSON")
    return problems


def check_readme_vs_implementation(readme):
    c = detector_constants()
    yml = c["ACTION_YML"]
    problems = []
    # modes
    rows = table(section(readme, "Modes"), "`mode`", "What it does") or []
    modes = [ticks(r[0])[0] for r in rows]
    if tuple(modes) != wmain.FREE_MODES:
        problems.append("README.md: modes %r != FREE_MODES" % modes)
    if not all("`%s`" % m in section(readme, "Modes") for m in wmain.PAID_MODES):
        problems.append("README.md: the paid modes are not named as unavailable")
    # inputs
    inp = section(readme, "Inputs") or ""
    rows = table(inp, "Input", "Default", "Meaning") or []
    listed = {ticks(r[0])[0]: r[1] for r in rows}
    paid_list = re.search(r"Inputs of the paid modes, not used in this version:(.*)$", flat(inp))
    paid = set(ticks(paid_list.group(1))) if paid_list else set()
    if set(listed) | paid != set(yml["inputs"]) or set(listed) & paid:
        problems.append("README.md: inputs %r != action.yml %r" % (sorted(set(listed) | paid), sorted(yml["inputs"])))
    for name, default in listed.items():
        want = yml["inputs"].get(name, {}).get("default")
        if name == "exclude-paths":
            continue
        got = ticks(default)[0] if ticks(default) else ""
        if default == "`` (empty)":
            got = ""
        if got != want:
            problems.append("README.md: default of %s is %r, action.yml %r" % (name, got, want))
    # exclude-paths: the default lines in action.yml, in paths.DEFAULT and in the quick start
    if tuple(yml["inputs"]["exclude-paths"]["default"].split()) != paths.DEFAULT:
        problems.append("action.yml exclude-paths default != paths.DEFAULT")
    qs = re.search(r"exclude-paths: \|\n(.*?)\n      - ", readme, re.S)
    lines = [l.strip() for l in (qs.group(1) if qs else "").splitlines()]
    pats = [l for l in lines if l and not l.startswith("#")]
    if tuple(pats[:9]) != paths.DEFAULT:
        problems.append("README.md: the quick start does not repeat the nine defaults first")
    if paths.parse("\n".join(lines))[1] or len(pats) <= 9:
        problems.append("README.md: the quick start's own exclude-paths lines are missing or invalid")
    if not all(x in flat(readme) for x in ("**Setting the input replaces the default.**", '`exclude-paths: ""`')):
        problems.append("README.md: how to add your own exclude-paths is not explained")
    # outputs
    rows = table(section(readme, "Outputs"), "Output", "Content") or []
    outs = set()
    for r in rows:
        outs |= set(ticks(r[0]))
    if outs != set(yml["outputs"]):
        problems.append("README.md: outputs %r != action.yml %r" % (sorted(outs), sorted(yml["outputs"])))
    # exit codes and the CLI difference
    ex = section(readme, "Exit codes") or ""
    codes = {r[0]: r[1] for r in table(ex, "Situation", "Action") or []}
    want = {gate.EXIT_GATE, gate.EXIT_PASS, gate.EXIT_INPUT}
    got = set()
    for v in codes.values():
        got |= {int(x) for x in re.findall(r"\b\d+\b", v)}
    # Action fix: 9 rows (the detector error, A-1) and 4 differences (policy-severity, A-5)
    if got != want or len(codes) != 9 or not any(k.startswith("The detector could not judge the tree") and
                                                 "never covered by `on-error`" in v for k, v in codes.items()):
        problems.append("README.md: exit-code table %r" % codes)
    cli = table(ex, "", "`grantlock check` (CLI)", "The Action") or []
    if [r[0] for r in cli] != ["No `grantlock.json`", "A critical finding under `exclude-paths`",
                               "A `surfaces-update` G2", "A critical finding that `grantlock.policy.json` lowers"]:
        problems.append("README.md: the CLI / Action difference table (§7.3) is not complete")
    if "### What a pull request can change" not in ex or "`require-lock: true`" not in flat(ex):
        problems.append("README.md: what a pull request can change (Action audit A-3, A-5) is not explained")
    if '`exclude-paths: ""` and `surfaces-update-g2: fail`' not in flat(ex):
        problems.append("README.md: how to get the CLI's exit code is missing")
    # first run, G4, what is not read, values, network
    body = flat(readme)
    if render.FIRST_RUN_STEPS[4] not in body:
        problems.append("README.md: the §10 sentence on the first lock is missing")
    if "No CODEOWNERS: N bindings have no owner (G4)" not in body or \
            not all("`%s`" % p in body for p in c["CODEOWNERS"]):
        problems.append("README.md: the G4 / CODEOWNERS text does not match the wrapper and the detector")
    m = re.search(r"and the directories (.*?) anywhere in the tree", body)
    if not m or sorted(ticks(m.group(1))) != c["SKIP_DIRS"]:
        problems.append("README.md: directories not read != inventory.SKIP_DIRS")
    if c["MAX_BYTES"] != 2 * 1024 * 1024 or "files over 2 MiB" not in body:
        problems.append("README.md: the size limit does not match inventory.MAX_BYTES")
    for phrase in ("never values", "No secret values, no slices of values, no hashes of values.",
                   "**The Action's own code makes no network request**", "neither does the bundled detector",
                   "Nothing about your repository is sent anywhere."):
        if phrase not in body:
            problems.append("README.md: missing %r" % phrase)
    if "`surfaces@%s`" % surfaces.SURFACES not in body:
        problems.append("README.md: the surfaces version is not named")
    pin = next(s for s in yml["runs"]["steps"] if s.get("id") == "py")["uses"]
    if pin.split("@")[1] not in read("THIRD_PARTY.md"):
        problems.append("THIRD_PARTY.md: the setup-python pin differs from action.yml")
    problems += check_quick_start(readme)
    return problems


def check_quick_start(readme):
    """T-12: the quick start names this Action's repository at @v1 and pins every other action to a full commit SHA."""
    problems = []
    uses = re.findall(r"(?m)^\s*(?:- )?uses: (\S+)", section(readme, "Quick start") or "")
    own = [u for u in uses if u.split("@")[0] == ACTION_REPO]
    if own != [ACTION_REPO + "@v1"]:
        problems.append("README.md: the quick start does not use %s@v1 once: %r" % (ACTION_REPO, uses))
    for u in uses:
        if u.split("@")[0] != ACTION_REPO and not re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", u):
            problems.append("README.md: quick-start action not pinned to a commit SHA: %r" % u)
    return problems


def check_third_party(text):
    problems = []
    mf = manifest()
    rows = table(section(text, "Bundled in `vendor/`"), "Path", "Software", "Version") or []
    by_name = {r[1]: r for r in rows}
    files = mf["files"]
    for tp in mf["third_party"]:
        r = by_name.get(tp["name"])
        if r is None:
            problems.append("THIRD_PARTY.md: %s missing" % tp["name"])
            continue
        if r[2] != tp["version"] or r[5] != tp["licence"]:
            problems.append("THIRD_PARTY.md: %s %s/%s != MANIFEST %s/%s" % (tp["name"], r[2], r[5], tp["version"],
                                                                          tp["licence"]))
        if sorted(ticks(r[0])) != sorted("vendor/" + d for d in tp["dirs"]):
            problems.append("THIRD_PARTY.md: %s paths" % tp["name"])
        if int(r[4]) != tp["files"] or int(r[4]) != sum(1 for f in files if f["path"].split("/")[0] + "/" in tp["dirs"]):
            problems.append("THIRD_PARTY.md: %s file count %s != %s" % (tp["name"], r[4], tp["files"]))
        lic = ticks(r[6])
        if len(lic) != 2:
            problems.append("THIRD_PARTY.md: %s licence file cell" % tp["name"])
            continue
        path, digest = lic[0], lic[1]
        entry = next((f for f in files if "vendor/" + f["path"] == path), None)
        if entry is None or entry["sha256"] != digest or sha256_file(os.path.join(ACTION, path)) != digest:
            problems.append("THIRD_PARTY.md: %s licence file %s hash" % (tp["name"], path))
        wheel = re.search(r"sha256 ([0-9a-f]{64})", tp["source"])
        if wheel and wheel.group(1) not in r[3]:
            problems.append("THIRD_PARTY.md: %s wheel hash != MANIFEST" % tp["name"])
    if set(by_name) != {tp["name"] for tp in mf["third_party"]}:
        problems.append("THIRD_PARTY.md: bundled list %r != MANIFEST" % sorted(by_name))
    if "version 0.3.1" not in text or detector_constants()["VERSION"] != "0.3.1":
        problems.append("THIRD_PARTY.md: detector version")
    return problems


def check_eula(text):
    problems = []
    heads = re.findall(r"(?m)^## (\d+)\. ", text)
    if heads != [str(i) for i in range(1, 11)]:
        problems.append("EULA.md: sections %r" % heads)
    body = flat(text)
    for d in sorted(os.listdir(VENDOR)):
        if os.path.isdir(os.path.join(VENDOR, d)) and d != "grantlock" and "`vendor/%s/`" % d not in body:
            problems.append("EULA.md: bundled third-party directory vendor/%s/ not named" % d)
    for phrase in ("`vendor/LICENSE`", "**commercial use included**", "**Gate on its output.**",
                   "**This document is the only permission to run this Action",
                   "It does not change the public repository's `LICENSE`", "`surfaces@2026-12`",
                   "5 of 16 clean cases produced false positives"):
        if phrase not in body:
            problems.append("EULA.md: missing %r" % phrase)
    if "No license is granted" not in read(os.path.join("vendor", "LICENSE")):
        problems.append("vendor/LICENSE no longer says what EULA.md describes")
    # T-12 publication (2026-12-07): the licence applies from the first public release, and says so first.
    m = re.match(r"# [^\n]*\n\n((?:>[^\n]*\n)+)", text)
    banner = flat(m.group(1)) if m else ""
    if not banner.startswith(EULA_APPLIES):
        problems.append("EULA.md: the banner does not open with %r" % EULA_APPLIES)
    for m in re.finditer(r"does not apply yet|has not (?:yet )?been released|not (?:yet )?released", body, re.I):
        problems.append("EULA.md: says it does not apply: %r" % body[max(0, m.start() - 30):m.end() + 30])
    if EULA_NO_LAWYER not in banner:
        problems.append("EULA.md: the banner no longer says %r" % EULA_NO_LAWYER)
    return problems


def shingles(text, n=12):
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {" ".join(words[i:i + n]) for i in range(len(words) - n + 1)}


def check_not_copied(text):
    """No 12-word run shared with an earlier product's EULA, except runs that are also in this product's own public
    LICENSE (vendor/LICENSE) or in a bundled MIT licence (the standard warranty and liability wording)."""
    problems = []
    common_wording = shingles(read(os.path.join("vendor", "LICENSE")) + " " + read("vendor/yaml/LICENSE"))
    mine = shingles(re.sub(r"\[(DRAFT|LEGAL REVIEW)[^\]]*\]", " ", text)) - common_wording
    for p in EARLIER_EULAS:
        if os.path.exists(p):
            common = mine & shingles(read(p, "/"))
            if common:
                problems.append("EULA.md shares %d 12-word runs with %s, e.g. %r" % (
                    len(common), os.path.relpath(p, os.path.dirname(DEV_REPO)), sorted(common)[0]))
    return problems


# ------------------------------------------------------------------------------------------------ tests
ACTION_DESCRIPTION = ("Checks what your AI agent stack runs as \u2014 credentials, scopes, CI tokens, MCP secrets "
                      "\u2014 against the record you approved")   # owner's wording, 2026-12-05 (T-8a)


def check_action_yml_wording(text):
    """T-12: the whole action.yml (name, descriptions of inputs and outputs, comments) is shown to users too."""
    return check_wording({"action.yml": text})


def check_action_description(description):
    """action.yml's description is customer-facing too: the owner's wording, and none of the §9.4 phrases."""
    problems = check_wording({"action.yml description": description})
    if description != ACTION_DESCRIPTION:
        problems.append("action.yml: description %r is not the approved wording" % description)
    return problems


class TestDocuments(unittest.TestCase):
    def test_markers(self):
        self.assertEqual(check_markers(docs()), [])

    def test_wording(self):
        self.assertEqual(check_wording(docs()), [])

    def test_gate2_disclosure(self):
        skip_without_design(self)
        self.assertEqual(check_gate2(read("README.md")), [])

    def test_surfaces_md(self):
        self.assertEqual(check_surfaces(read("SURFACES.md")), [])

    def test_readme_vs_implementation(self):
        self.assertEqual(check_readme_vs_implementation(read("README.md")), [])

    def test_third_party(self):
        self.assertEqual(check_third_party(read("THIRD_PARTY.md")), [])

    def test_eula(self):
        self.assertEqual(check_eula(read("EULA.md")), [])

    def test_eula_not_copied_from_earlier_products(self):
        if not any(os.path.exists(p) for p in EARLIER_EULAS):
            self.skipTest("the earlier products' EULA.md are not next to this repository")
        self.assertEqual(check_not_copied(read("EULA.md")), [])

    def test_surfaces_md_is_present(self):
        """The T-2 test skipped until SURFACES.md existed; it must run now."""
        self.assertTrue(os.path.exists(os.path.join(ACTION, "SURFACES.md")))
        text = read("SURFACES.md")
        for k in surfaces.ADDED_GHA_KEYS:
            self.assertIn("`%s`" % k, text)

    def test_action_description(self):
        self.assertEqual(check_action_description(detector_constants()["ACTION_YML"]["description"]), [])

    def test_action_yml_wording(self):
        self.assertEqual(check_action_yml_wording(read("action.yml")), [])

    def test_no_paid_documents_written(self):
        for name in ("LICENSE-PAID-TERMS.md",):   # DEVELOPMENT.md: written by T-9 (test_t9_development.py)
            self.assertFalse(os.path.exists(os.path.join(ACTION, name)), name + " belongs to T-8b")


def sub(text, old, new, count=1):
    assert old in text, old[:60]
    return text.replace(old, new, count)


class TestMutations(unittest.TestCase):
    """Each check must fail on a broken copy (in memory; the files are not touched)."""

    def assertCaught(self, problems, label):
        self.assertTrue(problems, "mutation not caught: " + label)

    def test_marker_mutations(self):
        base = docs()
        cases = {
            "placeholder left": ("README.md", lambda t: t + "\n`[PHASE 2: results]`\n"),
            "L-8 marker placed back": ("EULA.md", lambda t: t + "\n`[LEGAL REVIEW L-8: transfer of the rights.]`\n"),
            "unnumbered LEGAL REVIEW placed back": ("SURFACES.md", lambda t: t + "\n`[LEGAL REVIEW: governing law.]`\n"),
            "L-9 (paid) placed": ("README.md", lambda t: t + "\n`[LEGAL REVIEW L-9: org lock.]`\n"),
            "unset form": ("EULA.md", lambda t: t + "\n`[UNSET: POLAR_ORGANIZATION_ID]`\n"),
            "extra DRAFT": ("SURFACES.md", lambda t: t + "\n`[DRAFT: something]`\n"),
            "DRAFT banner put back": ("THIRD_PARTY.md", lambda t: sub(t, "> The four licence", "> **[DRAFT]** The four licence")),
            "banner removed": ("SURFACES.md", lambda t: sub(t, "> This file says", "This file says")),
        }
        for label, (name, f) in cases.items():
            texts = dict(base)
            texts[name] = f(texts[name])
            self.assertCaught(check_markers(texts), label)

    def test_wording_mutations(self):
        base = docs()
        for label, add in {"over-privilege": "GrantLock detects over-privileged tokens.",
                           "Japanese": "過大権限の検出",
                           "agent lockfile": "The lockfile for your AI agent configuration.",
                           "block PRs": "It blocks pull requests that widen scopes.",
                           "stop merges": "Stops risky merges.",
                           "B number": "62 identities are shared across repositories.",
                           "track record": "Trusted by platform teams.",
                           "price": "A licence costs US$240.",
                           "Polar": "Licences are sold through Polar."}.items():
            texts = dict(base)
            texts["README.md"] = texts["README.md"] + "\n" + add + "\n"
            self.assertCaught(check_wording(texts), label)

    def test_gate2_mutations(self):
        skip_without_design(self)
        t = read("README.md")
        for label, f in {
            "5/16 removed": lambda t: sub(t, "**5 of 16 clean cases produced false positives**", "**some clean cases"
                                                                                                    " produced false positives**"),
            "still FAIL weakened": lambda t: sub(t, "**The formal GATE 2 result is still FAIL.**",
                                                 "**The formal GATE 2 result was FAIL.**"),
            "v3 FAIL removed": lambda t: sub(t, "**failed** the pre-registered bar", "did not meet the bar"),
            "v4 limits removed": lambda t: sub(t, "9/10 is consistent with a true recall as low as about 61%.", ""),
            "margin removed": lambda t: sub(t, "G1 and\n  G7 are each one miss away from the bar.", ""),
            "independence removed": lambda t: sub(t, "Neither comes from an independent author.", ""),
            "not GATE 2 removed": lambda t: sub(t, "A pass of this bar is not a GATE 2 pass.", ""),
            "known gap removed": lambda t: sub(t, "- Known gap found by v4:", "- Found by v4:"),
            "new number": lambda t: sub(t, "G1 9/10; G7 9/10;", "G1 9/10; G7 9/10; clean 2/17;"),
            "placeholder back": lambda t: sub(t, "G1 9/10; G7 9/10;", "`[PHASE 2: results]`;"),
            "one change": lambda t: sub(t, "plus five recorded changes", "plus one change"),
            "other release": lambda t: sub(t, "release `v0.3.1`), which is v1", "release `v0.3.0`), which is v1"),
            "§9.2 paragraph": lambda t: sub(t, "Disclosure: GrantLock failed", "GrantLock failed"),
            "v3 left out of the disclosure": lambda t: sub(t, "failed one new\nsealed corpus (holdout v3: inline-secret "
                                                              "recall 7/10) and passed", "passed"),
        }.items():
            self.assertCaught(check_gate2(f(t)), label)

    def test_surfaces_mutations(self):
        t = read("SURFACES.md")
        for label, f in {
            "row dropped": lambda t: sub(t, "| `attestations` | read, write | no | added |\n", ""),
            "levels changed": lambda t: sub(t, "| `id-token` | write | yes |", "| `id-token` | read, write | yes |"),
            "wrong added": lambda t: sub(t, "| `actions` | read, write | yes | unchanged |",
                                         "| `actions` | read, write | no | added |"),
            "removed key": lambda t: sub(t, "Removed from the table: `repository-projects`", "Removed: nothing"),
            "version": lambda t: sub(t, "`surfaces@2026-12`", "`surfaces@2027-03`"),
            "federated input": lambda t: sub(t, "| `credentials_json` |", "| `credentials` |"),
            "k8s annotation": lambda t: sub(t, "`iam.gke.io/gcp-service-account` | gcp", "`iam.gke.io/x` | gcp"),
            "tf consumer": lambda t: sub(t, "`aws_apprunner_service`, ", ""),
            "tf static": lambda t: sub(t, "| `aws_iam_access_key` | aws |\n", ""),
            "env template": lambda t: sub(t, "`.env.tpl`)", "`.env.tpl`, `.env.bak`)"),
            "compose": lambda t: sub(t, "`base` or `common`", "`base`, `common` or `prod`"),
            "skip json": lambda t: sub(t, "`composer.lock`,\n`grantlock.json`", "`grantlock.json`"),
        }.items():
            self.assertCaught(check_surfaces(f(t)), label)

    def test_readme_mutations(self):
        t = read("README.md")
        for label, f in {
            "input row dropped": lambda t: re.sub(r"(?m)^\| `previous-lock` .*\n", "", t),
            "default changed": lambda t: sub(t, "| `g4-annotations` | `aggregate` |", "| `g4-annotations` | `each` |"),
            "paid input forgotten": lambda t: sub(t, "`retired-repos`, ", ""),
            "output dropped": lambda t: re.sub(r"(?m)^\| `evidence-dir` .*\n", "", t),
            "mode dropped": lambda t: re.sub(r"(?m)^\| `scan` \| The inventory .*\n", "", t),
            "exit code": lambda t: sub(t, "| `mode: check` or `evidence` with no `grantlock.json` (first run) | 0 (",
                                       "| `mode: check` or `evidence` with no `grantlock.json` (first run) | 3 ("),
            "detector error row": lambda t: re.sub(r"(?m)^\| The detector could not judge the tree.*\n", "", t),
            "CLI difference": lambda t: re.sub(r"(?m)^\| A `surfaces-update` G2 .*\n", "", t),
            "policy difference": lambda t: re.sub(r"(?m)^\| A critical finding that `grantlock.policy.json` .*\n", "", t),
            "pull request section": lambda t: sub(t, "### What a pull request can change", "### Changes"),
            "default line": lambda t: sub(t, "            **/testdata/**\n", "", 1),
            "own paths": lambda t: sub(t, "            bench/**\n            holdout*/**\n", ""),
            "skip dir": lambda t: sub(t, "`.next` and `.terraform`", "`.next`"),
            "values": lambda t: sub(t, "no hashes of values", "no copies of values"),
            "network": lambda t: sub(t, "**The Action's own code makes no network request**", "The Action"),
            "first run": lambda t: sub(t, "Existing state is reported as warnings.", "", 1),
            "repository placeholder": lambda t: sub(t, "uses: NagaYu/grantlock-action@v1",
                                                    "uses: <owner>/<action-repo>@v1"),
            "unpinned action": lambda t: sub(t, "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
                                             "actions/checkout@v7"),
            "own action not at v1": lambda t: sub(t, "uses: NagaYu/grantlock-action@v1", "uses: NagaYu/grantlock-action@main"),
        }.items():
            self.assertCaught(check_readme_vs_implementation(f(t)), label)

    def test_third_party_and_eula_mutations(self):
        t = read("THIRD_PARTY.md")
        for label, f in {
            "version": lambda t: sub(t, "| PyYAML | 6.0.3 |", "| PyYAML | 6.0.2 |"),
            "licence hash": lambda t: sub(t, "4f92a015a13c4d1a040bef018aa13430b4f1bc73b41b16bb846c346766de7439",
                                          "0" * 64),
            "file count": lambda t: sub(t, "| 20 | MIT |", "| 21 | MIT |"),
            "row dropped": lambda t: re.sub(r"(?m)^\| `vendor/pyrsistent/` .*\n", "", t),
        }.items():
            self.assertCaught(check_third_party(f(t)), label)
        y = read("action.yml")
        for label, f in {"input description": lambda y: sub(y, "Glob patterns, one per line,",
                                                             "Blocks pull requests on over-privileged tokens. Glob patterns, one per line,"),
                         "comment": lambda y: "# An agent configuration lockfile.\n" + y,
                         "price": lambda y: sub(y, "org (paid)", "org (paid, US$240)")}.items():
            self.assertCaught(check_action_yml_wording(f(y)), label)
        for label, d in {"old wording": "Lockfile check for what your AI agent stack runs as: credentials.",
                         "agent lockfile": ACTION_DESCRIPTION + ". An agent configuration lockfile."}.items():
            self.assertCaught(check_action_description(d), label)
        e = read("EULA.md")
        for label, f in {
            "section dropped": lambda e: sub(e, "## 9. GitHub Marketplace", "## GitHub Marketplace"),
            "gating": lambda e: sub(e, "**Gate on its output.**", "Use its output."),
            "dir": lambda e: sub(e, "`vendor/attr/`, ", ""),
            "not applying yet (the wording before publication)": lambda e: sub(
                e, "from its first public release\n> (`v1`).",
                "from its first public release\n> (`v1`). This licence does not apply yet; the Action has not\n"
                "> been released."),
            "applicability sentence replaced": lambda e: sub(
                e, "This licence applies to the Action as published in",
                "This licence does not apply yet; the Action has not been released. It will apply to the Action as "
                "published in"),
            "applicability sentence dropped": lambda e: sub(
                e, "> This licence applies to the Action as published in `NagaYu/grantlock-action`, from its first "
                   "public release\n> (`v1`).\n>\n", ""),
            "another release": lambda e: sub(e, "public release\n> (`v1`)", "public release\n> (`v2`)"),
            "no-lawyer sentence dropped": lambda e: sub(
                e, "> No lawyer has read this licence, and it gives no legal advice.", "> It gives no legal advice."),
        }.items():
            self.assertCaught(check_eula(f(e)), label)
        if any(os.path.exists(p) for p in EARLIER_EULAS):
            earlier = next(read(p, "/") for p in EARLIER_EULAS if os.path.exists(p))
            para = next(p for p in earlier.split("\n\n") if len(re.findall(r"\w+", p)) > 30 and "[" not in p)
            self.assertCaught(check_not_copied(e + "\n\n" + para), "copied paragraph")


if __name__ == "__main__":
    unittest.main()
