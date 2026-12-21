"""Step ④ render, the decisions: which findings the gate counts and which get an annotation
(BUSINESS-PHASE1-DESIGN.md §7.3, §10, §3.3; I-3).

Everything here is a function of the verdict JSON (findings and the head inventory of the same tree) and the inputs.
The verdict JSON is only read, never changed.

Per finding:
  excluded        its `file` matches `exclude-paths` (§10) and its identity has no binding outside `exclude-paths`,
                  neither in the head inventory nor in the committed lock: not counted by the gate, no annotation
  kept            its `file` matches `exclude-paths` but its identity is also bound outside them (Action audit A-4:
                  a grant placed in a test directory still widens the real identity): treated as not excluded
  surfaces_update a G2 of this Action's surfaces update (§3.3, wrapper/surfaces.py); with `surfaces-update-g2: warn`
                  (default) not counted by the gate and annotated as a warning; with `fail` it is an ordinary G2
  g4_aggregated   a G4 while no item of the inventory has an owner (no CODEOWNERS), with `g4-annotations: aggregate`
                  (default): no annotation; the summary has one line instead (§10). The gate is not affected
  counted         severity critical and neither excluded nor (surfaces_update with warn)

With `policy-severity: floor` and a grantlock.policy.json in the tree (A-5), the verdict under the default policy is
classified the same way; each of its counted findings that is not counted under the tree's policy (same
`finding_id`) is a `floor` row: counted and annotated. The tree's policy can make the gate stricter, not looser.

Action exit code of mode check with a lock (§7.3): 1 when at least one finding (or floor row) is counted, else 0.
"""
from . import paths, surfaces

EXIT_PASS = 0
EXIT_GATE = 1
EXIT_INPUT = 2


def all_unowned(inventory):
    """§10: every inventory item has no owner (and there is at least one)."""
    entries = (inventory or {}).get("entries") or []
    return bool(entries) and all(e.get("owner") is None for e in entries)


def bound_outside(patterns, *docs):
    """Identity ids with at least one binding (inventory or lock entry) whose component file is not excluded."""
    out = set()
    for d in docs:
        for e in (d or {}).get("entries") or []:
            if not paths.excluded(patterns, (e.get("component") or {}).get("file") or ""):
                out.add(e.get("identity_id"))
    return out


def _rows(findings_doc, opts, inv_index, aggregate_g4, outside):
    rows = []
    for f in findings_doc["findings"]:
        by_path = paths.excluded(opts["exclude_paths"], f.get("file") or "")
        kept = by_path and f.get("identity_id") in outside
        excl = by_path and not kept
        su = surfaces.is_surfaces_update(f, inv_index)
        su_free = su and opts["surfaces_update_g2"] == "warn"
        g4agg = aggregate_g4 and f["class"] == "G4"
        counted = f["severity"] == "critical" and not excl and not su_free
        rows.append({"finding": f, "excluded": excl, "kept": kept, "surfaces_update": su, "g4_aggregated": g4agg,
                     "counted": counted, "annotate": not excl and not g4agg})
    return rows


def classify(findings_doc, inventory, opts, lock=None, default_doc=None):
    """-> {"rows": [{"finding", "excluded", "kept", "surfaces_update", "g4_aggregated", "counted", "annotate"}],
           "floor_rows": [{"finding" (from the default-policy verdict), "tree_severity", ...}],
           "g4_all_unowned", "unowned_bindings"}"""
    inv_index = surfaces.inventory_index(inventory)
    aggregate_g4 = opts["g4_annotations"] == "aggregate" and all_unowned(inventory)
    outside = bound_outside(opts["exclude_paths"], inventory, lock)
    rows = _rows(findings_doc, opts, inv_index, aggregate_g4, outside)
    floor_rows = []
    if default_doc is not None:
        counted_ids = {r["finding"]["finding_id"] for r in rows if r["counted"]}
        tree_sev = {}
        for r in rows:
            tree_sev.setdefault(r["finding"]["finding_id"], r["finding"]["severity"])
        for r in _rows(default_doc, opts, inv_index, aggregate_g4, outside):
            fid = r["finding"]["finding_id"]
            if r["counted"] and fid not in counted_ids:
                counted_ids.add(fid)
                floor_rows.append(dict(r, tree_severity=tree_sev.get(fid, "off"), annotate=True))
    entries = (inventory or {}).get("entries") or []
    return {"rows": rows, "floor_rows": floor_rows, "g4_all_unowned": all_unowned(inventory),
            "unowned_bindings": sum(1 for e in entries if e.get("owner") is None)}


def exit_code(result):
    return EXIT_GATE if any(r["counted"] for r in result["rows"] + result.get("floor_rows", [])) else EXIT_PASS
