"""The surfaces table this Action version is pinned to, as far as the wrapper needs it (BUSINESS-PHASE1-DESIGN.md
§3.2, §3.3, §4.3).

SURFACES is the value vendor/MANIFEST.json records (`surfaces`); the wrapper reads the MANIFEST's value and the tests
check that it equals this constant.

ADDED_GHA_KEYS are the GitHub Actions `permissions:` keys that this Action's surfaces update (E-1, surfaces@2026-12)
added to the table of the public v1 (13 keys -> 17): the "docs にだけある" row of design §3.2.1. The tests check this
constant against the vendored detector's GHA_SCOPES minus the public v1's GHA_SCOPES (git object 058b1baf), and
against the design's table; SURFACES.md (T-8a) must carry the same five keys.

A G2 is a `surfaces-update` G2 (§3.3) when
  * its details.added_scopes is not empty and every scope's key (the part before ':') is one of ADDED_GHA_KEYS,
  * it has no details.scope_source_change, and
  * the same binding (identity_id, component.id) in the head inventory has scope_source "read-all" or "write-all".
Decided from the verdict JSON and these constants only (I-3).
"""

SURFACES = "2026-12"
ADDED_GHA_KEYS = ("artifact-metadata", "attestations", "code-quality", "copilot-requests", "vulnerability-alerts")
EXPANDED_SOURCES = ("read-all", "write-all")


def inventory_index(inventory):
    return {(e["identity_id"], e["component"]["id"]): e for e in (inventory or {}).get("entries", [])}


def is_surfaces_update(finding, inv_index):
    if finding.get("class") != "G2":
        return False
    d = finding.get("details") or {}
    added = d.get("added_scopes") or []
    if not added or d.get("scope_source_change"):
        return False
    if not all(isinstance(s, str) and s.split(":", 1)[0] in ADDED_GHA_KEYS for s in added):
        return False
    e = inv_index.get((finding.get("identity_id"), (finding.get("component") or {}).get("id")))
    return e is not None and e.get("scope_source") in EXPANDED_SOURCES
