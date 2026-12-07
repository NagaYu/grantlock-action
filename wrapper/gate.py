"""Step ④ render, the decisions: which findings the gate counts and which get an annotation
(BUSINESS-PHASE1-DESIGN.md §7.3, §10, §3.3; I-3).

Everything here is a function of the verdict JSON (findings and the head inventory of the same tree) and the inputs.
The verdict JSON is only read, never changed.

Per finding:
  excluded        its `file` matches `exclude-paths` (§10): not counted by the gate, no annotation
  surfaces_update a G2 of this Action's surfaces update (§3.3, wrapper/surfaces.py); with `surfaces-update-g2: warn`
                  (default) not counted by the gate and annotated as a warning; with `fail` it is an ordinary G2
  g4_aggregated   a G4 while no item of the inventory has an owner (no CODEOWNERS), with `g4-annotations: aggregate`
                  (default): no annotation; the summary has one line instead (§10). The gate is not affected
  counted         severity critical and neither excluded nor (surfaces_update with warn)

Action exit code of mode check with a lock (§7.3): 1 when at least one finding is counted, else 0.
"""
from . import paths, surfaces

EXIT_PASS = 0
EXIT_GATE = 1
EXIT_INPUT = 2


def all_unowned(inventory):
    """§10: every inventory item has no owner (and there is at least one)."""
    entries = (inventory or {}).get("entries") or []
    return bool(entries) and all(e.get("owner") is None for e in entries)


def classify(findings_doc, inventory, opts):
    """-> {"rows": [{"finding", "excluded", "surfaces_update", "g4_aggregated", "counted", "annotate"}],
           "g4_all_unowned", "unowned_bindings"}"""
    inv_index = surfaces.inventory_index(inventory)
    aggregate_g4 = opts["g4_annotations"] == "aggregate" and all_unowned(inventory)
    rows = []
    for f in findings_doc["findings"]:
        excl = paths.excluded(opts["exclude_paths"], f.get("file") or "")
        su = surfaces.is_surfaces_update(f, inv_index)
        su_free = su and opts["surfaces_update_g2"] == "warn"
        g4agg = aggregate_g4 and f["class"] == "G4"
        counted = f["severity"] == "critical" and not excl and not su_free
        rows.append({"finding": f, "excluded": excl, "surfaces_update": su, "g4_aggregated": g4agg,
                     "counted": counted, "annotate": not excl and not g4agg})
    entries = (inventory or {}).get("entries") or []
    return {"rows": rows, "g4_all_unowned": all_unowned(inventory),
            "unowned_bindings": sum(1 for e in entries if e.get("owner") is None)}


def exit_code(result):
    return EXIT_GATE if any(r["counted"] for r in result["rows"]) else EXIT_PASS
