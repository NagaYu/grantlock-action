"""Values fixed by the design and by T-0 (BUSINESS-PHASE1-DESIGN.md §2.3 (4), §3.1, §3.5, §4.3; BUSINESS-PHASE2-0.md
§5.3 V-6; E-3: DECISIONS D-061). Development tooling only (never run by the Action).

build_vendor.py refuses to build, and verify_source.py fails, when the source or MANIFEST.json disagrees with these.
Changing one of them is a design change (a new exception E-3 or later, a dependency version, a surfaces update),
decided by the owner, not a tooling change.
"""

DEV_REPO_LABEL = "GrantLock (development, local)"

# Baseline: public v1. The commit lives in the public repository (local clone ../GrantLock-public); its grantlock/
# tree is also in the development repository's object database (783a677:grantlock).
PUBLIC_REPO = "NagaYu/grantlock"
BASELINE_COMMIT = "f454046bced6c6026dfe3b5c9f794b822aa38707"
BASELINE_GRANTLOCK_TREE = "058b1bafec598115f14059b582d96d02ed83d64b"
BASELINE_NOTE = "public v1; GATE 2 FAIL (holdout v2), fix round 2 applied, not re-gated"

# The exception commit's grantlock/ = baseline + E-1 + E-2 (T-0 report §5.3) + E-3 (D-061, BUSINESS-PHASE2-1 §7)
# + E-4 (0.3.0, D-076). Before E-3 the tree was d7b5aea1170c3ccf6cc0b447d995f2447dc0c40f; after E-3 (v0.2.0) it was
# aa805d3dab798e9beed8940a391a85a048fa4cd5.
SOURCE_GRANTLOCK_TREE = "bc49101996b492dc3865c2a535c0918c9ae735d5"
GRANTLOCK_FILES = 21

# The exceptions apply in order (D-076): each one's baseline_blobs are the blobs as the previous exceptions left them
# (for a file no earlier exception touched, the baseline tree's blob). A file may appear in several exceptions.
EXCEPTIONS = (
    {"id": "E-1",
     "paths": ["grantlock/model.py", "grantlock/parsers/gha.py"],
     "baseline_blobs": {"grantlock/model.py": "38616038410d0a2fa324870fefe80c20c3060119",
                        "grantlock/parsers/gha.py": "1149fe909076618231b1bad2bf300450f23e2c82"},
     "blobs": {"grantlock/model.py": "a2bf4a6c491b6d6639b169e56ff39a71b46bf872",
               "grantlock/parsers/gha.py": "406d1ceb815510bd4ece323f7882289c8d4bcccd"},
     "reason": "BUSINESS-GATE0 C5 (GHA permission keys 13 -> 17); DECISIONS D-054"},
    {"id": "E-2",
     "paths": ["grantlock/__init__.py"],
     "baseline_blobs": {"grantlock/__init__.py": "00a4cecb741348942664aeec7a5f1b4016a002d6"},
     "blobs": {"grantlock/__init__.py": "d4178174f49934f63bc7d5a0ce8e6c2b973a4d95"},
     "reason": "BUSINESS-PHASE1-DESIGN R-4 as changed at ratification (__version__ 0.1.0 -> 0.2.0); DECISIONS D-060"},
    {"id": "E-3",
     "paths": ["grantlock/schemas.py"],
     "baseline_blobs": {"grantlock/schemas.py": "504b90e4d97d7c441d23b026dfb0a2b678a4fdb1"},
     "blobs": {"grantlock/schemas.py": "7d3f146d90a62e700421cc03b84dfadcfd7d2f30"},
     "reason": "BUSINESS-PHASE2-1 U-3 (jsonschema 4.17.3 cannot resolve nested $ref under urn: $id; the five "
               "$id become https://example.invalid/grantlock/schema/<type>/1.0); DECISIONS D-061"},
    {"id": "E-4",
     "paths": ["grantlock/__init__.py", "grantlock/model.py", "grantlock/parsers/common.py",
               "grantlock/parsers/compose.py", "grantlock/parsers/gha.py", "grantlock/parsers/k8s.py",
               "grantlock/parsers/mcp.py", "grantlock/parsers/terraform.py"],
     "baseline_blobs": {"grantlock/__init__.py": "d4178174f49934f63bc7d5a0ce8e6c2b973a4d95",
                        "grantlock/model.py": "a2bf4a6c491b6d6639b169e56ff39a71b46bf872",
                        "grantlock/parsers/common.py": "cdd854e5922c728fde0bb2990f463b033642db33",
                        "grantlock/parsers/compose.py": "b7a7bb8a99a2e8ed39f6e94d15eef37c9528e31a",
                        "grantlock/parsers/gha.py": "406d1ceb815510bd4ece323f7882289c8d4bcccd",
                        "grantlock/parsers/k8s.py": "79c3ae6ab07cfd3c83d79032661071927f84fa94",
                        "grantlock/parsers/mcp.py": "6dca3a59f76c3a653971aa278eab713a0d9809c9",
                        "grantlock/parsers/terraform.py": "6d0640f093fa2d02804818912380d87e77e8223a"},
     "blobs": {"grantlock/__init__.py": "fcaa862174bd248c6e68e653962c63fd7d0c6241",
               "grantlock/model.py": "7290876d4fef3b18bb54a59424919f0b61c312de",
               "grantlock/parsers/common.py": "c5a0a0e3f054813ed9997c577cdac00a84763e26",
               "grantlock/parsers/compose.py": "4b2b767cc987ec6b38ddfab54275e8c89eca17c1",
               "grantlock/parsers/gha.py": "81e1d01c68c69270d29528124c32f20261aa74cd",
               "grantlock/parsers/k8s.py": "136ca0ab8826594b8ab70e7469e9a58ccef8a194",
               "grantlock/parsers/mcp.py": "089e1230d2fd40164bbe527a0a8decf0d3dd2ba4",
               "grantlock/parsers/terraform.py": "875996f665d956e3eb13d12288897c610b4bd3c5"},
     "reason": "release 0.3.0: fix round 3 (DECISIONS D-062 to D-065) and fix round 4 (D-069 to D-072), the detector "
               "scored on sealed holdout v4 (8c79212, D-075), plus __version__ 0.2.0 -> 0.3.0; DECISIONS D-076"},
)

SURFACES = "2026-12"

# The exception commit as published in the public repository (T-13, 2026-12-05; P-2). Its grantlock/ is the source
# tree above; build_vendor.py checks both values against the public clone before writing MANIFEST public_release.
# None before the first publication.
# 0.3.0 (2026-12-12, D-076): v0.2.0 was {"commit": "f275b239efcbb331148aec75e4fa1036c03d5f2c", "tag": "v0.2.0"}.
PUBLIC_RELEASE = {"commit": "2194ab70b3cf0c1b31ae75c4a72680bafaf89e6e", "tag": "v0.3.0"}

# vendor/LICENSE: the public repository's LICENSE (record copy), read from the local clone's object database.
PUBLIC_LICENSE_COMMIT = BASELINE_COMMIT
PUBLIC_LICENSE_BLOB = "4086497c494bb42850bc89fdc68c458abeb0c606"

# Third-party code (§2.3 (4), U-3). PyYAML: the installed 6.0.3 wheel's pure-Python modules, checked against its
# RECORD and against the FlagParity build. The rest: py3-none-any wheels from PyPI, pinned by the wheel sha256
# (equal to PyPI's published digest, checked 2026-12-05), every file checked against the wheel's RECORD.
PYYAML_VERSION = "6.0.3"
PYYAML_FILES = 18   # 17 pure-Python modules + LICENSE (no C extension, no _yaml shim)

WHEELS = (
    {"name": "jsonschema", "version": "4.17.3", "licence": "MIT",
     "wheel": "jsonschema-4.17.3-py3-none-any.whl",
     "sha256": "a870ad254da1a8ca84b6a2905cac29d265f805acc57af304784962a2aa6508f6",
     "packages": ["jsonschema"],
     "exclude_prefixes": ["jsonschema/tests/", "jsonschema/benchmarks/"],
     "licence_file": ("jsonschema-4.17.3.dist-info/licenses/COPYING", "jsonschema/COPYING"),
     "note": "the last series before referencing / rpds-py (Rust); tests/ and benchmarks/ are not vendored"},
    {"name": "attrs", "version": "25.4.0", "licence": "MIT",
     "wheel": "attrs-25.4.0-py3-none-any.whl",
     "sha256": "adcf7e2a1fb3b36ac48d97835bb6d8ade15b8dcce26aba8bf1d14847b57a3373",
     "packages": ["attr", "attrs"],
     "exclude_prefixes": [],
     "licence_file": ("attrs-25.4.0.dist-info/licenses/LICENSE", "attrs/LICENSE"),
     "note": "jsonschema 4.17.3 requires attrs>=17.4.0"},
    {"name": "pyrsistent", "version": "0.20.0", "licence": "MIT",
     "wheel": "pyrsistent-0.20.0-py3-none-any.whl",
     "sha256": "c55acc4733aad6560a7f5f818466631f07efc001fd023f34a6c203f8b6df0f0b",
     "packages": ["pyrsistent"],
     "exclude_prefixes": [],
     "licence_file": ("pyrsistent-0.20.0.dist-info/LICENSE.mit", "pyrsistent/LICENSE.mit"),
     "note": "jsonschema 4.17.3 requires pyrsistent>=0.14.0 (not 0.17.0-0.17.2); the pure-Python wheel has no "
             "pvectorc, so pyrsistent uses its Python PVector; _pyrsistent_version.py is not imported and not vendored"},
)

# Third-party top-level names the detector reaches (directly or through jsonschema). The U-3 runner refuses to import
# any of these from outside vendor/; the last three are jsonschema >= 4.18's dependencies and must not appear at all.
THIRD_PARTY_TOP_LEVEL = ("yaml", "_yaml", "jsonschema", "attr", "attrs", "pyrsistent",
                         "referencing", "rpds", "jsonschema_specifications")
