# GrantLock Action — developer notes and quarterly maintenance

> How the Action is kept current after release:
> the surfaces tables (M1), the competing tools (M2), the demand measurement (M3), raising the detector version (M4)
> and, after Phase 2b, Polar (M5). Sources: `BUSINESS-PHASE1-DESIGN.md` §3.3, §3.6, §4.3, §4.4, §11, §14 (T-9, T-13,
> T-14) and `BUSINESS-GATE0.md` §4, §5 (development repository).
> `action/tests/test_t9_development.py` checks the file names, commands and constants in this file against the
> repository.

Every step that publishes something — a push to the public repository `NagaYu/grantlock`, a push or tag in the Action
repository, a message outside this project — needs the owner's approval for that step. Approving a commit is not
approving its publication. Nothing in this procedure spends money.

## Layout (what the procedures touch)

| Path | What |
|---|---|
| `action/vendor/` | the bundled detector (`vendor/grantlock/`, the exception commit's tree), PyYAML, jsonschema, attrs, pyrsistent, `vendor/LICENSE` and `vendor/MANIFEST.json`. Never edited by hand |
| `action/tools/pins.py` | the values fixed by the design: baseline, exceptions, source tree, `SURFACES`, the third-party versions and wheel digests. `build_vendor.py` and `verify_source.py` refuse anything else |
| `action/tools/build_vendor.py` | writes `vendor/` and `vendor/MANIFEST.json` from the exception commit (development tool) |
| `action/tools/verify_source.py` | check 2 of design §3.5: the vendored detector is the exception commit's tree and differs from the public baseline only in the exception files |
| `action/wrapper/vendor_check.py` | check 1 of design §3.5: every vendored file is what MANIFEST records (also run by the Action before the detector) |
| `action/wrapper/surfaces.py` | `SURFACES` and `ADDED_GHA_KEYS`, the `surfaces-update` rule (`surfaces.is_surfaces_update`) |
| `action/tools/run_detector_tests_vendored.py` | the detector's whole test suite against `vendor/` only (U-3) |
| `action/SURFACES.md` | the `surfaces@YYYY-MM` tables with their dates and sources; "Re-checks without a change" |
| `DECISIONS.md`, `MAINTENANCE-<YYYY>-Q<k>.md` | in the development repository (see "Where records go") |

## Commands

All from the development repository's root unless stated (in the Action repository, `action/` is the root). Each was run on 2026-12-05 against the current tree
(`BUSINESS-PHASE2-9.md` §3 gives the results).

The Action's tests and the detector's tests:

```bash
python3 -B -m pytest action/tests -p no:cacheprovider
```

```bash
python3 -B -m pytest tests -p no:cacheprovider
```

Check 1 (the bundle against MANIFEST) and check 2 (the bundle against git and the public baseline):

```bash
(cd action && python3 -E -s -B -m wrapper.vendor_check vendor)
```

```bash
python3 -I -B action/tools/verify_source.py
```

Rebuilding `vendor/` into a scratch directory and comparing it with the committed bundle (must be byte-identical):

```bash
python3 -I -B action/tools/build_vendor.py --commit 062e2dd14539edd2dd0fbe91a9c2ee58fe116326 --pyyaml-site <site-packages with PyYAML 6.0.3> --wheels action/tools/wheels --out <scratch>/vendor
```

```bash
diff -r action/vendor <scratch>/vendor
```

The same rebuild as a test (skipped unless the wheels' directory is given):

```bash
GRANTLOCK_VENDOR_WHEELS=action/tools/wheels python3 -B -m pytest action/tests/test_vendor_identity.py -p no:cacheprovider
```

The detector's tests with the bundled dependencies only (an interpreter with pytest and no yaml / jsonschema of its
own, for example a Python 3.12 venv with pytest only):

```bash
<python3.12 venv with pytest only> -B action/tools/run_detector_tests_vendored.py
```

The T-2 mutants (each broken wrapper must fail the T-2 tests):

```bash
python3 -B action/tools/mutants.py
```

The three pinned wheels are committed in `action/tools/wheels/` (P-8). Recovery, if a wheel there is missing:
download it again from PyPI into `action/tools/wheels/` (network; download needs the owner's approval) and check
its sha256 against `pins.WHEELS` before using it. `build_vendor.py` also refuses a wheel whose sha256 is not the one
in `pins.WHEELS`:

```bash
pip download --no-deps --only-binary=:all: --platform any --implementation py --python-version 3.12 --abi none jsonschema==4.17.3 attrs==25.4.0 pyrsistent==0.20.0
```

## Calendar

| When | What |
|---|---|
| March, June, September and December | M1 for GitHub Actions and the MCP clients; M1 for Terraform (new IAM resource types only); M2 |
| June and December | M1 for Kubernetes and docker-compose |
| T0+28 days and T0+56 days (UTC) | M3 (T0 = the day the Action repository is public with its README visible) |
| When M1 finds a change, or a defect is accepted | M4 |
| Each quarter after Phase 2b has started | M5 |

The months are targets, not promises (design §4.4); `SURFACES.md` ("Following the platforms") says the same.

## M1. Following the surfaces (design §4.3, §4.4)

### M1.1 What to re-read

Record in the quarter's record, for every row: the source (URL or `gh api` path), the date read (UTC), and
"no change" or the change.

| Surface | Frequency | Primary source | Compare with |
|---|---|---|---|
| GitHub Actions `permissions:` | each quarter | GitHub Docs, "Workflow syntax for GitHub Actions", `permissions` (the URL in `SURFACES.md`) | the keys and levels: `model.GHA_SCOPES`, `model.GHA_SCOPE_LEVELS`; the `read-all` / `write-all` expansion in `gha.normalize_permissions` |
| GitHub Actions federated authentication actions | each quarter | each action's `action.yml` at its latest release (`aws-actions/configure-aws-credentials`, `google-github-actions/auth`, `azure/login`, `pypa/gh-action-pypi-publish`); new federating actions | the detector's table of actions and input names. Not re-read since the public v1 (U-6) |
| gh-aw (compiled `.lock.yml` only) | each quarter | gh-aw documentation, frontmatter reference | whether compiled workflows still carry `permissions`, `env` and `secrets.*` where the GHA parser reads them (U-5) |
| MCP client configuration | each quarter | each client's own documentation for its file name, top-level key and JSONC handling (Claude Code `.mcp.json`, VS Code `.vscode/mcp.json`, Cursor `.cursor/mcp.json`, Claude Desktop `claude_desktop_config.json`, Gemini CLI `.gemini/settings.json`); new clients | the five formats in `SURFACES.md` and SPEC §3.1. Record each documentation URL at the first run |
| Terraform | each quarter, IAM only | the release notes of `hashicorp/terraform-provider-aws`, `-google`, `-azurerm` and `-azuread` since the last run (`gh api repos/hashicorp/terraform-provider-aws/releases`, and so on): "New Resource" entries for roles, policies, bindings, keys, service accounts and credentials | the Terraform tables in `SURFACES.md` |
| Kubernetes | June and December | Kubernetes RBAC (`rbac.authorization.k8s.io/v1`), ServiceAccount, and the workload-identity annotations of EKS (IRSA), GKE and Azure | the Kubernetes tables in `SURFACES.md` |
| docker-compose | June and December | the Compose Specification: `secrets`, `env_file`, `environment` | the compose rules in `SURFACES.md` |

Reading is read-only (documentation pages, `gh api` metadata). No repository content of a third party is downloaded.

### M1.2 When nothing changed

Add a row to "Re-checks without a change" in `SURFACES.md` (date, surfaces re-read, sources) and record it. The
surfaces version and the Action version do not change. Publishing that `SURFACES.md` edit is an Action repository
push (owner approval).

### M1.3 When a table changed

A change to a table is a change to the detector, so it is an exception like E-1 (design §3.1, §4.4). In order:

1. **Record and decide.** Write the difference in the quarter's record. The owner decides whether to follow it now.
   The decision is a new entry in `DECISIONS.md` (as D-054 for E-1).
2. **Exception commit** in the development repository: the detector change, its tests, and the E-1 style
   verification (design §3.4, V-1 to V-7: the unit tests, the recorded change of existing expectations, the regrading
   of the frozen dev, dev-ext and the disclosed holdouts as a regression check — never a GATE 2 verdict — the verdict
   JSON difference listed, determinism, the tree comparison). The commit is made after the owner has checked it.
3. **The public repository first** (design §3.6): the exception commit goes to `NagaYu/grantlock` before the Action
   bundles it. This is a separate owner approval (the first time: T-13).
4. **Rebuild the bundle**: add the new exception to `pins.EXCEPTIONS`, set `pins.SOURCE_GRANTLOCK_TREE` (and
   `pins.GRANTLOCK_FILES` if the file count changed) and the new `pins.SURFACES`; then run `build_vendor.py --commit
   <new exception commit>`. MANIFEST is regenerated by that run, never edited. Then check 1, check 2, the rebuild
   comparison, the vendored detector tests and the Action's tests (see "Commands").
5. **The surfaces version**: `surfaces.SURFACES` and `SURFACES.md` (title, tables, dates, sources) move from
   `surfaces@2026-12` (this version) to the new `surfaces@YYYY-MM`. If GitHub Actions keys were added, `surfaces.ADDED_GHA_KEYS` changes with them (below).
6. **Release** the Action as in M4.

### M1.4 The `surfaces-update` G2 warning

- What it is (design §3.3): after a table update, a lock made with the older table makes `check` report a G2 for
  every key the update added to a `read-all` / `write-all` expansion. The Action marks such a G2 `surfaces-update`.
  With `surfaces-update-g2: warn` (the default) the gate does not count it; with `surfaces-update-g2: fail` it counts
  like any G2. The verdict JSON is never changed.
- A G2 is marked only when all of: every scope in `details.added_scopes` has a key in `surfaces.ADDED_GHA_KEYS`; there
  is no `details.scope_source_change`; and the same item in the head inventory has a `scope_source` in
  `surfaces.EXPANDED_SOURCES` (`read-all`, `write-all`). Nothing else is marked.
- `surfaces.ADDED_GHA_KEYS` is, by its definition and its test, the vendored detector's GitHub Actions keys minus the
  public v1's keys (`git` object `058b1bafec598115f14059b582d96d02ed83d64b`). It is cumulative from the public v1
  (owner decision, 2026-12-05): a later update that adds keys adds them to the same constant and keeps every key
  added since the public v1, not only its own; a removed key is never in it.
- The rule covers GitHub Actions keys only. A new MCP client format, a new Terraform resource type or a new
  federating action produces ordinary findings that count. The release notes of such a version tell users to run
  `grantlock lock` again and commit the result (as `README.md`, "After a surfaces update").

### M1.5 The bundled jsonschema stays in the 4.17 series

- The bundle is pure Python (R-10). jsonschema 4.18 and later need `referencing` and `rpds-py` (a Rust extension),
  so they cannot be bundled this way. `pins.THIRD_PARTY_TOP_LEVEL` lists `referencing`, `rpds` and
  `jsonschema_specifications`, and `run_detector_tests_vendored.py` fails if any of them is imported.
- E-3 (DECISIONS D-061) exists because jsonschema 4.17.3 cannot resolve a nested `$ref` under a `urn:` `$id`: the five
  schemas' `$id` became `https://example.invalid/grantlock/schema/<type>/1.0`. jsonschema 4.17.3 also fetches a
  reference it cannot resolve locally with `urlopen`, so every `$ref` must stay local (`tests/test_e3_schema_ids.py`;
  the T-7a network tests).
- Any detector change that adds or edits a schema must keep both properties and pass under the bundled jsonschema
  4.17.3 (`run_detector_tests_vendored.py`). Moving to jsonschema 4.18 or later is a design change (R-10), decided by
  the owner, not a maintenance step.

## M2. Competing tools (each quarter; Gate 0 §4)

Re-read the public pages and repository metadata (stars, last push, releases) of every tool on the watch list, and
record per tool: the date, the URL, and "no change" or the change. The watch list — the named tools, what each was
recorded as doing at Gate 0 (2026-12-05) and what would change that — is kept in the development repository
(`M2-WATCHLIST.md`), not in this file.

Every tool on the list belongs to one category:

| Category | What belongs to it |
|---|---|
| KT-2a | features of the CI platform itself: workflow lockfiles, workflow frontmatter, built-in permission checks |
| KT-2b | open-source projects that pin agent or CI configuration by content hash |
| KT-2c | commercial non-human-identity and secret governance products |
| KT-2c′ | scanners that report broad permissions as a state: workflow linters, posture scorecards, Kubernetes and infrastructure-as-code scanners |

Each change is compared with three things this Action does: a value-free record of the identities a repository
declares; the change against that approved record (G2, G7, G8); and one identity → permission → target → owner →
lifespan graph across surfaces.

A change that bears on any of the three is written in `DECISIONS.md` as a new entry whose title ends with
`[PENDING OWNER]`, giving: the category, the date and URL, a one-sentence quotation, which of the three it touches,
and what re-evaluating that category would need. The owner decides; until then nothing else changes. Any other change
goes in the quarter's record only.

## M3. Demand (design §11; T-14)

Measured twice, with the owner's approval each time (an external read; T-14): T0+28 days (reference, not used for the
decision) and T0+56 days (the decision). The rule is fixed before publication and not changed afterwards.

1. **Query.** GitHub REST `search/code` with `"NagaYu/grantlock-action@" path:.github/workflows`: design §11's query,
   written in once the Action repository's name was decided (R-25, T-12, 2026-12-05). It is never changed.
2. **Metadata only**: repository name, fork flag, path and blob SHA. No file content, no text-match, no raw download.

```bash
gh api -X GET search/code -f q='"NagaYu/grantlock-action@" path:.github/workflows' -f per_page=100 --paginate --jq '.items[] | [.repository.full_name, (.repository.fork | tostring), .path, .sha] | @tsv' > <scratch>/m3-<YYYY-MM-DD>.tsv
```

```bash
gh api -X GET search/code -f q='"NagaYu/grantlock-action@" path:.github/workflows' --jq '.total_count'
```

3. **Count repositories**, not files: distinct `full_name`, excluding the owner's own repositories (`NagaYu`), forks,
   and paths not directly under `.github/workflows/`:

```bash
awk -F'\t' 'tolower($1) !~ /^nagayu\// && $2 == "false" && $3 ~ /^\.github\/workflows\/[^\/]+$/ {print $1}' <scratch>/m3-<YYYY-MM-DD>.tsv | sort -u | wc -l
```

4. **Record** in the record of the quarter that contains the measurement date: the query, the UTC time, `total_count`,
   the rows fetched, the number excluded for each reason, the count, and the counted repository names (metadata
   only). The TSV itself is not committed.
5. **Decision material.** 10 or more at T0+56 days: material for the owner's decision to start Phase 2b (the CI
   licence, T-3 to T-6). Fewer than 10: the CI licence is not built; the free Action and one-off audits may continue.
6. **Limits** (recorded with each count): code search covers default branches only, private repositories are not
   visible, `total_count` is approximate, the index lags. All of these undercount, so 10 or more is at least 10.
   Stars, issues and audit enquiries are reference signals, not the decision.

## M4. Raising the detector version (design §3.6, §3.7)

The Action's verdict must stay byte-identical to the public command line (I-1), so the order is fixed:

| Step | Where | Approval |
|---|---|---|
| 1. Exception commit (M1.3 steps 1–2) | the development repository | the owner checks the work, then the commit is made |
| 2. Publish the exception commit | the public repository `NagaYu/grantlock` | separate owner approval (publication; the first time is T-13) |
| 3. Rebuild the bundle (M1.3 step 4) and fill in `public_release` | the development repository, `action/vendor/` | the owner checks the work, then the commit is made |
| 4. Release the Action (commit, tag) | the Action repository | separate owner approval (publication; the first time is T-12) |

- After step 2, check that `git -C ../GrantLock-public rev-parse <commit>:grantlock` equals
  `pins.SOURCE_GRANTLOCK_TREE`. Check 2 compares MANIFEST's `public_release` with the source tree once it is filled
  in. `public_release` is filled in by the rebuild, never by hand: set `pins.PUBLIC_RELEASE` to the published
  commit and its tag, then rerun `build_vendor.py --commit`. The build refuses unless, in the public clone, the tag
  names the commit and the commit's `grantlock/` is `pins.SOURCE_GRANTLOCK_TREE`; `verify_source.py` check 5 then
  compares MANIFEST's commit and tag with `pins.PUBLIC_RELEASE`. First done in T-13 (tag `v0.2.0`); then for 0.3.0
  (tag `v0.3.0`) and 0.3.1 (tag `v0.3.1`).
- The exceptions in `pins.EXCEPTIONS` apply in order: each one's before blobs are the blobs the baseline and the
  earlier exceptions leave, so a file may be in several exceptions (E-4 changes files E-1 and E-2 changed; E-5 changes files E-4 changed).
- Whether `__version__` (`grantlock/__init__.py`) changes with an exception is the owner's decision per change; E-2
  (D-060) took it to 0.2.0, E-4 (D-076) to 0.3.0, and E-5 (D-080) raised it to 0.3.1. The verdict JSON carries it (`generator.version`), so a change shows in every output.
- The Action's version and tag: releases are tagged `v1`, the major-version tag that users write in `uses:`
  (`NagaYu/grantlock-action@v1`). A compatible release moves `v1` to the new commit; a change that needs users to
  change their workflow gets `v2`. Moving or adding a tag is an Action repository push (owner approval).
- Never bundle a commit that is not in the public repository, and never change `vendor/` except through
  `build_vendor.py`.

## M5. Polar (after Phase 2b)

**Not done (未実施).** Phase 2b has not started: the Action has no licence modules, no Polar identifiers and no
network use. Until it starts there is nothing to follow.

Once Phase 2b starts (T-3), this section gets:

- the source of the licence modules (IsoCheck's Action, commit `4d5e399`, design §8.1) with each copied file's blob;
- each quarter: Polar's API change log and versioning page, read for the licence-key validation endpoint (the request
  fields, the response fields the wrapper reads, the 404 body, the status codes, 429 and `Retry-After`);
- whether T-10's sandbox measurement must be repeated: yes when any of those changed or a new API version becomes
  current; otherwise "not needed", recorded.

## Where records go

- **`MAINTENANCE-<YYYY>-Q<k>.md`** in the development repository's root: one file per calendar quarter (`k` = 1 to
  4, by the date of the run), with one section per M1 to M5 and a table per section: what was read (source, UTC
  date), the result, "no change" or the change made. A run that does not do a section says so ("not due",
  "not done: Phase 2b has not started"). The M3 measurements go in the file of the quarter containing the
  measurement date.
- **`DECISIONS.md`**: decisions only — a new exception (M1.3), a change touching the wedge (`[PENDING OWNER]`, M2),
  the owner's decision after M3.
- **`SURFACES.md`** (the Action): the latest re-check, as "Re-checks without a change", or the new tables.
