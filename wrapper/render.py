"""Step ④ render, the text: annotations (GitHub workflow commands) and the job summary (Markdown)
(BUSINESS-PHASE1-DESIGN.md §2.1 ④, §7, §10; I-3).

Built from the verdict JSON (inventory, findings, the lock draft, the evidence JSON), the inputs, and the Action's
constants (surfaces from vendor/MANIFEST.json) only: no clock, no network, no licence state. Strings from the verdict
JSON (file names, identity ids, messages) and error messages come from the customer's repository, so they are escaped:
workflow-command data and properties per GitHub's rules (no new command can start inside one); in the Markdown summary
each such string is one code span (`code`, `code_cell`), inside which links, images, @-mentions, autolinks, entities
and HTML are plain text (Action audit A-7). `cell` is for the Action's own constants and enumerated values.
The log copy of the summary is written between `::stop-commands::` and its resume token (wrapper/__main__.py).
"""
import hashlib
import re
from collections import Counter

LEVEL = {"critical": "error", "warning": "warning", "note": "notice"}
FIRST_RUN_ANNOTATION = ("No grantlock.json: nothing was checked and this run passes. A draft is in output "
                        "lock-preview-path; review it and commit it as grantlock.json. If this change removed "
                        "grantlock.json, the same message is shown: set require-lock: true once the lock is committed.")
DETECTOR_ERROR_TEXT = ("The detector could not judge this tree, so the gate was not evaluated. This is never covered "
                       "by `on-error`: a file the detector cannot read must not turn the gate off. Run "
                       "`grantlock check` locally on the same tree to see the cause.")
FIRST_RUN_STEPS = (
    "No `grantlock.json` in the repository yet, so nothing was checked and the run passes (exit 0).",
    "1. Download the drafted lockfile (output `lock-preview-path`; for example with actions/upload-artifact), "
    "or run `grantlock lock` in your checkout.",
    "2. Review the entries: every identity, scope and owner listed is what this repository runs as today.",
    "3. Commit it as `grantlock.json` at the repository root.",
    "After your first `grantlock lock`, pull requests fail only when they introduce a new critical change "
    "(a new or widened production identity). Existing state is reported as warnings.",
)


def _esc_data(s):
    return str(s).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _esc_prop(s):
    return _esc_data(s).replace(":", "%3A").replace(",", "%2C")


def command(level, message, file=None, line=None, title=None):
    props = []
    if file:
        props.append("file=" + _esc_prop(file))
    if line:
        props.append("line=%d" % int(line))
    if title:
        props.append("title=" + _esc_prop(title))
    return "::%s%s::%s" % (level, (" " + ",".join(props)) if props else "", _esc_data(message))


def cell(s):
    return (str(s).replace("\\", "\\\\").replace("|", "\\|").replace("<", "&lt;").replace(">", "&gt;")
            .replace("\r", " ").replace("\n", " "))


def code(s, table=False):
    """`s` as one Markdown code span (A-7): line breaks become spaces; the backtick fence is longer than any run of
    backticks in `s`, padded with a space when `s` starts or ends with one. In a table cell (`table`) '|' is written
    '\\|', as GFM tables require even inside a code span."""
    s = str(s).replace("\r", " ").replace("\n", " ")
    fence = "`" * (max((len(x) for x in re.findall(r"`+", s)), default=0) + 1)
    pad = " " if s.startswith("`") or s.endswith("`") or not s.strip() else ""
    if table:
        s = s.replace("|", "\\|")
    return "%s%s%s%s%s" % (fence, pad, s, pad, fence)


def code_cell(s):
    return code(s, table=True)


def stop_token(text):
    """The resume token for `::stop-commands::` around the log copy of `text` (A-7): derived from `text` itself, so
    deterministic, and not a string `text` can contain."""
    return "grantlock-" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def annotations(result, opts):
    out = []
    for r in result["rows"]:
        if not r["annotate"]:
            continue
        f = r["finding"]
        su_warn = r["surfaces_update"] and opts["surfaces_update_g2"] == "warn"
        level = "warning" if su_warn else LEVEL.get(f["severity"], "notice")
        title = "GrantLock %s (%s)%s" % (f["class"], f["severity"], " [surfaces-update]" if su_warn else "")
        out.append(command(level, f["message"], file=f.get("file"), line=f.get("line"), title=title))
    for r in result.get("floor_rows", []):
        f = r["finding"]
        title = "GrantLock %s (critical under the default policy; %s under grantlock.policy.json)" % (
            f["class"], r["tree_severity"])
        out.append(command("error", f["message"], file=f.get("file"), line=f.get("line"), title=title))
    return out


def header(mode, surfaces, version):
    """surfaces is None when the run stopped before the vendor check passed."""
    head = ["## GrantLock — %s" % code(mode), ""]
    if surfaces is None:
        return head
    return head + ["surfaces@%s · detector grantlock %s (vendored; vendor/MANIFEST.json verified)"
                   % (cell(surfaces), code(version or "?")), ""]


def inventory_lines(inventory, aggregate_g4=True):
    entries = inventory.get("entries") or []
    kinds = Counter(e["component"]["kind"] for e in entries)
    lines = ["**Inventory**: %d bindings, %d identities." % (len(entries), len({e["identity_id"] for e in entries}))]
    if kinds:
        lines += ["", "| component kind | bindings |", "|---|---|"]
        lines += ["| %s | %d |" % (code_cell(k), n) for k, n in sorted(kinds.items())]
    unowned = sum(1 for e in entries if e.get("owner") is None)
    if entries and unowned == len(entries):
        lines += ["", "No CODEOWNERS: %d bindings have no owner (G4)" % unowned]
    elif unowned:
        lines += ["", "%d of %d bindings have no owner (G4)." % (unowned, len(entries))]
    return lines


def _finding_rows(rows):
    out = ["| class | severity | location | identity | message |", "|---|---|---|---|---|"]
    for r in rows:
        f = r["finding"]
        loc = "%s:%s" % (f["file"], f["line"]) if f.get("line") else f["file"]
        out.append("| %s | %s | %s | %s | %s |" % (cell(f["class"]), cell(f["severity"]), code_cell(loc),
                                                  code_cell(f["identity_id"]), code_cell(f["message"])))
    return out


def check_summary(findings_doc, result, opts, code):
    s = findings_doc["summary"]
    rows = result["rows"]
    floor = result.get("floor_rows", [])
    counted = [r for r in rows if r["counted"]]
    excl = [r for r in rows if r["excluded"]]
    kept = [r for r in rows if r.get("kept")]
    su = [r for r in rows if r["surfaces_update"]]
    g4agg = [r for r in rows if r["g4_aggregated"]]
    lines = ["**Gate: %s** — %d critical finding(s) counted (exit %d)." % ("FAIL" if code else "pass",
                                                                         len(counted) + len(floor), code), "",
             "Verdict JSON: %d critical, %d warning, %d note; lockfile %s." % (
                 s["critical"], s["warning"], s["note"],
                 "in sync" if s["lock_in_sync"] else "out of date (run `grantlock lock` to accept changes)")]
    notes = []
    if excl:
        notes.append("Left out of the gate and the annotations by `exclude-paths`: %d finding(s), %d critical "
                     "(still in the verdict JSON)." % (len(excl), sum(1 for r in excl if r["finding"]["severity"]
                                                                      == "critical")))
    if kept:
        notes.append("Kept in the gate although under `exclude-paths`: %d finding(s), %d critical — their identity is "
                     "also bound outside `exclude-paths` (in this tree or in `grantlock.json`), so the grant changes a "
                     "real identity." % (len(kept), sum(1 for r in kept if r["finding"]["severity"] == "critical")))
    if floor:
        notes.append("`policy-severity: floor`: %d finding(s) are critical under the default policy but not under "
                     "`grantlock.policy.json`; they are counted (a policy in the tree cannot make the gate looser; "
                     "`policy-severity: tree` follows the policy, like the CLI)." % len(floor))
    if su:
        notes.append("`surfaces-update`: %d G2 finding(s) whose added scopes all come from this Action's surfaces "
                     "update on a read-all / write-all binding — %s. Re-run `grantlock lock` to accept them." % (
                         len(su), "not counted by the gate (`surfaces-update-g2: warn`)"
                         if opts["surfaces_update_g2"] == "warn" else "counted (`surfaces-update-g2: fail`)"))
    if result["g4_all_unowned"]:
        notes.append("No CODEOWNERS: %d bindings have no owner (G4)%s" % (
            result["unowned_bindings"], "" if not g4agg else
            " — %d G4 annotation(s) folded into this line (`g4-annotations: each` to list them)" % len(g4agg)))
    if s["exit_code"] != code:
        notes.append("The CLI (`grantlock check`) would exit %d on the same verdict; this Action's gate leaves out "
                     "`exclude-paths` and `surfaces-update` findings by default (`exclude-paths: \"\"` and "
                     "`surfaces-update-g2: fail` give the CLI's result)%s." % (
                         s["exit_code"], "" if not floor else
                         ", and counts what `grantlock.policy.json` lowers (`policy-severity: tree` to follow it)"))
    if notes:
        lines += [""] + ["- " + n for n in notes]
    if counted:
        lines += ["", "### Counted by the gate", ""] + _finding_rows(counted)
    if floor:
        lines += ["", "### Lowered by grantlock.policy.json, counted under the default policy", ""] + \
            _finding_rows(floor)
    if su:
        lines += ["", "### surfaces-update", ""] + _finding_rows(su)
    return lines


FIRST_RUN_REMOVED = ("If this change removed `grantlock.json`, the run looks the same: the Action cannot tell a "
                     "removed lock from one never committed. Set `require-lock: true` once the lock is committed, and "
                     "the run fails (exit 2) when the lock is missing.")


def first_run_summary(inventory, lock_doc):
    return (["**First run**: %d entries drafted for `grantlock.json`." % len(lock_doc.get("entries") or []), ""]
            + list(FIRST_RUN_STEPS[:1]) + [""] + list(FIRST_RUN_STEPS[1:4]) + ["", FIRST_RUN_STEPS[4], ""]
            + [FIRST_RUN_REMOVED, ""] + inventory_lines(inventory))


def lock_preview_summary(inventory, lock_doc):
    return (["**Lock preview**: %d entries drafted (not written to the working tree; commit it yourself)."
             % len(lock_doc.get("entries") or []), ""] + inventory_lines(inventory))


def evidence_summary(ev):
    fs = ev.get("findings_summary") or {}
    inv = ev.get("inventory_summary") or {}
    lines = ["**Evidence pack** written (JSON and Markdown): %d findings, %d bindings, %d identities." % (
        len(ev.get("findings") or []), inv.get("bindings", 0), inv.get("identities", 0))]
    sev = fs.get("by_severity") or {}
    if sev:
        lines += ["", "By severity: " + ", ".join("%s %d" % (k, v) for k, v in sorted(sev.items()))]
    if ev.get("lock_history"):
        lines += ["", "Lock history (previous-lock): " + ", ".join(
            "%s %d" % (k, v) for k, v in sorted(ev["lock_history"].items()))]
    return lines
