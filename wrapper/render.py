"""Step ④ render, the text: annotations (GitHub workflow commands) and the job summary (Markdown)
(BUSINESS-PHASE1-DESIGN.md §2.1 ④, §7, §10; I-3).

Built from the verdict JSON (inventory, findings, the lock draft, the evidence JSON), the inputs, and the Action's
constants (surfaces from vendor/MANIFEST.json) only: no clock, no network, no licence state. Strings from the verdict
JSON (file names, identity ids, messages) come from the customer's repository, so they are escaped: workflow-command
data and properties per GitHub's rules (no new command can start inside one), Markdown table cells for '|', '<', '>'
and line breaks.
"""
from collections import Counter

LEVEL = {"critical": "error", "warning": "warning", "note": "notice"}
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
    return out


def header(mode, surfaces, version):
    """surfaces is None when the run stopped before the vendor check passed."""
    head = ["## GrantLock — `%s`" % cell(mode), ""]
    if surfaces is None:
        return head
    return head + ["surfaces@%s · detector grantlock %s (vendored; vendor/MANIFEST.json verified)"
                   % (cell(surfaces), cell(version or "?")), ""]


def inventory_lines(inventory, aggregate_g4=True):
    entries = inventory.get("entries") or []
    kinds = Counter(e["component"]["kind"] for e in entries)
    lines = ["**Inventory**: %d bindings, %d identities." % (len(entries), len({e["identity_id"] for e in entries}))]
    if kinds:
        lines += ["", "| component kind | bindings |", "|---|---|"]
        lines += ["| %s | %d |" % (cell(k), n) for k, n in sorted(kinds.items())]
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
        out.append("| %s | %s | %s | %s | %s |" % (f["class"], f["severity"], cell(loc), cell(f["identity_id"]),
                                                  cell(f["message"])))
    return out


def check_summary(findings_doc, result, opts, code):
    s = findings_doc["summary"]
    rows = result["rows"]
    counted = [r for r in rows if r["counted"]]
    excl = [r for r in rows if r["excluded"]]
    su = [r for r in rows if r["surfaces_update"]]
    g4agg = [r for r in rows if r["g4_aggregated"]]
    lines = ["**Gate: %s** — %d critical finding(s) counted (exit %d)." % ("FAIL" if code else "pass",
                                                                         len(counted), code), "",
             "Verdict JSON: %d critical, %d warning, %d note; lockfile %s." % (
                 s["critical"], s["warning"], s["note"],
                 "in sync" if s["lock_in_sync"] else "out of date (run `grantlock lock` to accept changes)")]
    notes = []
    if excl:
        notes.append("Left out of the gate and the annotations by `exclude-paths`: %d finding(s), %d critical "
                     "(still in the verdict JSON)." % (len(excl), sum(1 for r in excl if r["finding"]["severity"]
                                                                      == "critical")))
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
                     "`surfaces-update-g2: fail` give the CLI's result)." % s["exit_code"])
    if notes:
        lines += [""] + ["- " + n for n in notes]
    if counted:
        lines += ["", "### Counted by the gate", ""] + _finding_rows(counted)
    if su:
        lines += ["", "### surfaces-update", ""] + _finding_rows(su)
    return lines


def first_run_summary(inventory, lock_doc):
    return (["**First run**: %d entries drafted for `grantlock.json`." % len(lock_doc.get("entries") or []), ""]
            + list(FIRST_RUN_STEPS[:1]) + [""] + list(FIRST_RUN_STEPS[1:4]) + ["", FIRST_RUN_STEPS[4], ""]
            + inventory_lines(inventory))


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
