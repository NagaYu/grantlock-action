# GrantLock Action

> This README covers the **free** part of the Action only; the paid modes are not part of this version. Nothing here
> is legal advice.

GrantLock records what your agent stack runs as — API keys, OAuth scopes, CI tokens, MCP secrets, cloud roles — as
names and scopes, never values, and checks every change against the record you approved (`grantlock.json`).

After your first `grantlock lock`, pull requests fail only when they introduce a new critical change (a new or
widened production identity). Existing state is reported as warnings.

The free Action runs every check on one repository, gates CI on new critical changes, and writes JSON, SARIF and an
evidence pack. It reads only the checked-out files and makes no network request of its own.

Disclosure: GrantLock failed its sealed GATE 2 (holdout v2: 5 of 16 clean cases had false positives against a 5%
limit; recall was within the bar), and GATE 2 stays failed. The detection rules in this version (detector 0.3.1,
the same rules as 0.3.0) then failed one new
sealed corpus (holdout v3: inline-secret recall 7/10) and passed the next (holdout v4), with one case to spare in two
classes; neither corpus was written by an independent author. Details:
[Accuracy record](#accuracy-record-gate-2-is-fail-disclosed).

## Quick start

Add a workflow such as `.github/workflows/grantlock.yml`:

```yaml
name: grantlock
on:
  pull_request:
  push:
    branches: [main]
permissions:
  contents: read
jobs:
  grantlock:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1          # v7.0.1
      - id: grantlock
        uses: NagaYu/grantlock-action@v1
        with:
          # The defaults, repeated (setting exclude-paths replaces them) ...
          exclude-paths: |
            **/fixtures/**
            **/__fixtures__/**
            **/testdata/**
            **/examples/**
            **/example/**
            **/samples/**
            **/sample/**
            **/test/**
            **/tests/**
            # ... and your own: where you keep example or test configuration under other names
            bench/**
            holdout*/**
      - if: always() && steps.grantlock.outputs.lock-preview-path != ''
        uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9   # v7.0.2
        with:
          name: grantlock-lock-draft
          path: ${{ steps.grantlock.outputs.lock-preview-path }}
```

1. **First run.** With no `grantlock.json` in the repository, the Action drafts one (output `lock-preview-path`; the
   upload step above keeps it as an artifact) and **passes** with a warning. Nothing is checked yet.
2. **Review and commit.** Every identity, scope and owner in the draft is what the repository runs as today. Commit
   it as `grantlock.json` at the repository root (or run `grantlock lock` in your checkout and commit that). Then
   set `require-lock: true`: without it, a pull request that deletes `grantlock.json` is treated as a first run and
   passes (see [What a pull request can change](#what-a-pull-request-can-change)).
3. **From then on**, `mode: check` compares the checkout with the committed `grantlock.json`. To accept a change in
   grants, a person runs `grantlock lock` again and commits the lockfile diff; that diff is the review surface. The
   Action never writes into your working tree.

### `exclude-paths`: adding your own paths

Fixtures and example configuration are read like real configuration, so they can produce findings. `exclude-paths`
leaves findings under the matching paths out of **the Action's gate and annotations only**; the verdict JSON, SARIF
and evidence pack still contain every finding.

- The default is the nine directory names above, at any depth (`**/<name>/**`).
- **Setting the input replaces the default.** To add a path, repeat the nine default lines and add yours, as in the
  quick start. `exclude-paths: ""` turns exclusion off (the gate counts every finding, like the CLI).
- One pattern per line, relative to the repository root. Blank lines and lines starting with `#` are ignored; a
  leading `./` is dropped. Matching is per path segment and case-sensitive: `**` is zero or more whole segments (a
  trailing `/**` is everything inside the directory), `*`, `?` and `[...]` match within one segment. An absolute
  pattern, a backslash, a `.` or `..` segment, or `**` alone is an input error (exit 2).
- **Not excluded: grants to real identities.** A finding under `exclude-paths` still counts when its identity is also
  bound outside `exclude-paths`, in the checkout or in `grantlock.json` — for example a Kubernetes binding placed in
  `deploy/test/` that gives `cluster-admin` to a production ServiceAccount declared in `deploy/prod/`. The job summary
  gives the number of such findings. Fixtures that define their own identities stay excluded.
- **Limit:** the detector still sees the excluded files. If a fixture and a real file use the same identity, the real
  file's side can get a G5 (shared identity) finding, and it is not excluded.

## Modes

| `mode` | What it does | Exit |
|---|---|---|
| `check` (default) | With `grantlock.json`: `grantlock check` (JSON, and SARIF with `sarif: true`), the gate, annotations and a job summary. Without it: the first run (draft and pass) | see [Exit codes](#exit-codes) |
| `scan` | The inventory only (`grantlock scan`) | 0 |
| `lock-preview` | Drafts `grantlock.json` as an output file (never into the working tree; you commit it) | 0 |
| `evidence` | The evidence pack, JSON and Markdown (`grantlock evidence`); with `previous-lock`, a summary of the lock difference. Without `grantlock.json`: the first run | 0 |

`org` and `org-lock` are declared in `action.yml` and are not available in this version: they stop with exit 2 and
run nothing.

## Inputs

| Input | Default | Meaning |
|---|---|---|
| `mode` | `check` | One of the modes above |
| `sarif` | `true` | `mode: check`: also write the SARIF 2.1.0 of `grantlock check --format sarif` |
| `exclude-paths` | the nine directory names (above) | Glob patterns left out of the gate and the annotations only |
| `g4-annotations` | `aggregate` | `aggregate`: when no binding has an owner (no CODEOWNERS), the G4 findings become one summary line instead of one annotation each. `each`: one annotation per G4 finding |
| `surfaces-update-g2` | `warn` | `warn`: a G2 caused only by this Action's surfaces table update is marked `surfaces-update` and not counted by the gate ([below](#after-a-surfaces-update)). `fail`: counted like any G2 |
| `fail-on` | `` (empty) | `mode: check`: empty or `critical`, both meaning "critical findings fail the run". Any other value is an input error |
| `on-error` | `warn` | An internal error of the wrapper: `warn` reports it and exits 0; `fail` exits 2. Never covered by this: a bundle mismatch, and a detector that could not judge the tree (both exit 2) |
| `require-lock` | `false` | `false`: no `grantlock.json` is a first run (exit 0). `true`: no `grantlock.json` is an input error (exit 2), so a change that deletes the lock fails. Set it once the lock is committed |
| `policy-severity` | `floor` | `mode: check` with a `grantlock.policy.json` in the checkout. `floor`: a finding that is critical under the default policy counts even if the policy lowers it; the policy can make the gate stricter, not looser. `tree`: the gate follows the policy, like the CLI |
| `previous-lock` | `` (empty) | `mode: evidence`: an earlier `grantlock.json` in the workspace (a path that leads outside it is an input error), for the lock-difference summary |

Inputs of the paid modes, not used in this version: `licence-key` (accepted, never used and never passed to the
detector; the run is free), `on-licence-loss`, `repos`, `repos-file`, `max-repos`, `org-baseline`, `org-policy`,
`org-secrets-file`, `retired-repos`, `previous-report`, `analyzed-at`.

## Outputs

| Output | Content |
|---|---|
| `exit-code` | The Action's exit code (below) |
| `gate` | `pass` or `fail`; empty when the gate was not evaluated |
| `surfaces` | `surfaces@2026-12`, the surfaces table this version is pinned to (`SURFACES.md`) |
| `inventory-path` | The inventory JSON (`grantlock scan`) |
| `findings-path` | `mode: check` with a lock: the findings JSON (`grantlock check --format json`) |
| `sarif-path` | `mode: check` with a lock and `sarif: true`: the SARIF 2.1.0 file |
| `lock-preview-path` | `mode: lock-preview`, and the first run: the drafted `grantlock.json` |
| `evidence-dir` | `mode: evidence`: the directory with `grantlock-evidence.json` and `grantlock-evidence.md` |
| `licence-state`, `org-graph-path`, `org-lock-path`, `org-trend-path` | Paid modes; always empty in this version |

Every file is written under the runner's temporary directory, never into the working tree. The inventory, findings,
SARIF, lock draft and evidence files are byte-for-byte what the public CLI (`python3 -m grantlock …`) writes for the
same tree on Linux or macOS; the Action adds the annotations and the job summary on top and does not change those
files. They are the same bytes on Linux, Windows and macOS runners (UTF-8, LF line endings): the Action runs the
detector in Python's UTF-8 mode with LF output, whereas the public CLI run directly on Windows prints CRLF line
endings in the system code page and can fail on non-ASCII names. To upload the
SARIF to code scanning, pass `sarif-path` to `github/codeql-action/upload-sarif`, which needs
`security-events: write` in that job.

File paths with a space, `#`, `%`, `,`, `:` or a line break are percent-encoded in the SARIF `uri`, and each
location in `grantlock-evidence.md` is a code span, so a `|` or a backtick in a path does not break the table row.
This holds from `v1.1.1` (detector 0.3.1); with detector 0.3.0 (`v1.1.0`) and earlier, such a SARIF `uri` was not
encoded (code scanning could place the result wrongly or reject the upload; not tried) and such an evidence row could
break.

## Exit codes

| Situation | Action |
|---|---|
| `mode: check`: at least one critical finding outside `exclude-paths` and not a `surfaces-update` G2 | 1 |
| `mode: check`: otherwise | 0 |
| `mode: check` or `evidence` with no `grantlock.json` (first run) | 0 (2 with `require-lock: true`) |
| `mode: scan`, `lock-preview`, `evidence` | 0 |
| Input error: an invalid input value, a lock or policy file the detector rejects, a `grantlock.json` or `grantlock.policy.json` that is a symbolic link, a `grantlock.json` that is not a regular file, a CODEOWNERS file that leads outside the workspace, a missing `previous-lock` file or one outside the workspace | 2 |
| The detector could not judge the tree: it crashed on a file (an internal error, exit 3 from the detector, or an uncaught exception), was stopped, gave no result within 10 minutes, or its own output failed its schema | 2 (never covered by `on-error`) |
| `mode: org` or `org-lock` in this version | 2 |
| The bundled detector does not match `vendor/MANIFEST.json` | 2 (the detector is not run) |
| Internal error of the wrapper itself | 0 with a warning (`on-error: warn`), 2 with `on-error: fail` |

### The CLI and the Action can exit differently

The gate is the CLI's gate, read from the same findings JSON, with four differences by default:

| | `grantlock check` (CLI) | The Action |
|---|---|---|
| No `grantlock.json` | 2 (`MissingLockfile`) | 0, with a drafted lockfile (first run); 2 with `require-lock: true` |
| A critical finding under `exclude-paths` | counted (1) | not counted, unless its identity is also bound outside `exclude-paths` |
| A `surfaces-update` G2 | counted (1) | not counted (`surfaces-update-g2: warn`) |
| A critical finding that `grantlock.policy.json` lowers | not counted (the policy applies) | counted (`policy-severity: floor`) |

With `exclude-paths: ""` and `surfaces-update-g2: fail` (and `policy-severity: tree` when the checkout has a policy),
a run with a lock exits as the CLI does. When the two differ, the job summary says so and gives the CLI's exit code.
When the detector cannot judge the tree (an internal error), the bundled CLI 0.3.1 exits 3 with a traceback and prints
no verdict; the Action reports a detector error and exits 2. (CLI 0.3.0 and earlier exited 1 in that case, the code of
a critical finding.)

### What a pull request can change

Under `on: pull_request` the checkout — `grantlock.json`, `grantlock.policy.json`, CODEOWNERS and the workflow file
that runs this Action — is the pull request's version. The Action reads the lock and the policy from it, as the CLI
does, so a change to them is part of the change under review:

- **Deleting `grantlock.json`** looks like a first run and passes, unless `require-lock: true` is set. A
  `grantlock.json` that is a directory or a symbolic link always fails (exit 2).
- **Adding or editing `grantlock.policy.json`** cannot lower the gate below the default policy while
  `policy-severity: floor` (the default) is set; it can raise it.
- **Editing the workflow** can change these inputs or remove the step. The Action cannot see that.

Review rules on these files (for example CODEOWNERS entries for `grantlock.json`, `grantlock.policy.json` and
`.github/workflows/`) are what make a change to them visible to a person; the lockfile diff is the review surface.

## What is recorded — and what never is

- The inventory, lockfile, findings, SARIF and evidence pack contain only variable and secret **names**, providers,
  the storage class (`vault_ref`, `env`, `inline`, `federated`), lifespans, normalised scopes, owners and, for an
  inline literal, a **format class** from a fixed table (for example `openai_key`).
- **No secret values, no slices of values, no hashes of values.** `.env` files are read for names only. Kubernetes
  Secret `data` is never base64-decoded. Terraform literals are classified and discarded.
- The annotations and the job summary are built from those files and repeat only what they contain (file paths,
  identity names, scopes, messages).
- Because it does not read values, "the same identity" means "the same declared name", not "the same secret value".

## The network

- **The Action's own code makes no network request** in the free modes, and neither does the bundled detector: the
  wrapper uses the Python standard library only, and the detector reads files and writes its output. This was
  checked with the operating system denying all network access to the run, on macOS (business Phase 2a, T-7a) and
  on GitHub's hosted Linux, Windows and macOS runners (T-12: a network namespace without interfaces, a firewall rule
  blocking the interpreter, a sandbox profile): every output was byte-identical to a normal run.
- `actions/setup-python` (pinned in `action.yml`) installs Python 3.12 on the runner and may download it. That is
  GitHub's action, not this Action's code.
- Nothing about your repository is sent anywhere. The detector reads no clock either: the same tree, lock and policy
  give the same bytes.
- `licence-key` is not used by this version and is never passed to the detector.

## What is checked

| Class | Meaning | Severity |
|---|---|---|
| G1 | Inline secret value in configuration (recorded as a format class, never the value) | warning |
| G2 | Scope or permission added to an existing identity | critical in production, else warning |
| G3 | Wildcard or admin-level grant (`write-all`, `*`, admin or owner roles) | critical in production when newly introduced, else warning |
| G4 | Identity without an owner (no CODEOWNERS entry and no declared owner) | warning |
| G5 | One identity consumed by several components | warning |
| G6 | Long-lived static key where federation or short-lived credentials exist | warning |
| G7 | New identity not declared in `grantlock.json` | critical in production, else warning |
| G8 | Dormant grant: an identity in `grantlock.json` that no component uses any more | warning |

Severities follow the public CLI (`SPEC.md` in `NagaYu/grantlock`). "Production" is a deterministic naming
heuristic (environment names, hosts, roles and components matching `prod|production|prd|live`), and its evidence is
in every finding. Severities and patterns can be overridden in `grantlock.policy.json`, which the detector reads from
the repository root.

- **G4 without CODEOWNERS.** With no CODEOWNERS file (`.github/CODEOWNERS`, `CODEOWNERS` or `docs/CODEOWNERS`) every
  binding is unowned. By default the Action folds those G4 findings into one summary line ("No CODEOWNERS: N bindings
  have no owner (G4)"). The findings JSON keeps each one.
- **Every `secrets.*` is a credential.** A secret whose name does not look like a credential (an OTLP endpoint, for
  example) is still an identity and can produce G5 when several jobs use it. Jobs of one workflow sharing a secret
  (for example a compiled gh-aw `.lock.yml`) also count as G5. The Action does not drop these; if one is wrong for
  you, override its severity or pattern in `grantlock.policy.json`.

### Surfaces and what is not read

The detector reads the surfaces listed in `SURFACES.md` (`surfaces@2026-12`), with the date and source of each table:

- **Pinned:** MCP client configuration (`.mcp.json`, `.vscode/mcp.json`, `.cursor/mcp.json` and other `mcp.json`,
  `claude_desktop_config.json`, `.gemini/settings.json`), GitHub Actions workflows (`.github/workflows/*.yml` and
  `*.yaml`), `.env` and `.env.*` (names only), docker-compose files.
- **Bundled with a reservation:** Kubernetes manifests and Terraform (sealed holdout v2 found misses on both
  surfaces), and GitHub Agentic Workflows read only as their compiled `.lock.yml`, as GitHub Actions (not measured on
  any holdout).
- **Not read:** Codex's `config.toml` and every other TOML file; gh-aw's `.md` frontmatter; configuration examples
  inside README files; files over 2 MiB; symbolic links; `package-lock.json` and `composer.lock`; and the directories
  `.git`, `node_modules`, `.venv`, `venv`, `__pycache__`, `dist`, `build`, `vendor`, `.tox`, `.mypy_cache`,
  `.pytest_cache`, `target`, `.next` and `.terraform` anywhere in the tree (your own `vendor/` directory included).

### After the update to `v1.1.1` (detector 0.3.1)

`v1.1.1` bundles detector 0.3.1 and changes the wrapper. Detector 0.3.1 changes no detection rule: against a
`grantlock.json` made by 0.3.0 it reports the same findings (`generator.version` in every output now reads `0.3.1`),
so the lockfile does not need to be re-made. What can change the result of a run that passed with `v1.1.0`:

| Change | Effect |
|---|---|
| A configuration file the detector could not read (a value of the wrong type, deep nesting, an empty name) | 0.3.0 crashed, and the Action exited 0 with a warning (`on-error: warn`, the default). 0.3.1 reads it, so the run gets a verdict, which can be 1 |
| A detector error (it crashed, was stopped, timed out, or its output failed its schema) | always exit 2; `on-error: warn` no longer turns it into 0 |
| A `grantlock.policy.json` in the checkout that lowers a critical finding | counted by default (`policy-severity: floor`); `policy-severity: tree` restores the earlier behaviour |
| A finding under `exclude-paths` whose identity is also bound outside them | counted |
| A `production_patterns` entry that can backtrack exponentially | refused by the detector (exit 2); rewrite it without the nesting |
| `grantlock.json` or `grantlock.policy.json` that is a symbolic link or nested too deeply, a `grantlock.json` that is a directory or not UTF-8, a CODEOWNERS file that leads outside the workspace, a `previous-lock` outside the workspace | exit 2 |
| No `grantlock.json` | still a first run (exit 0), now with a warning; `require-lock: true` makes it exit 2 |
| A SARIF `uri` or evidence row for a path with special characters | encoded (above); code scanning may treat such a result as a new location |

To stay on `v1.1.0` for now, pin the Action to its commit, `27e15bb82353c87e0d24035365e0c8247264fcd6`, instead of
`@v1`.

### After the detector update to 0.3.0 (one-time findings)

`v1.1.0` bundled detector 0.3.0; the first release bundled 0.2.0. 0.3.0 reads things 0.2.0 did not,
and so the first `check` against a `grantlock.json` written by 0.2.0 can report findings once:

| Configuration | Reported once | Afterwards |
|---|---|---|
| A literal secret on a compose `command` / `entrypoint` or a Kubernetes `args` / `command` line, or in a ConfigMap | G1 and G7 (introduced); G4 as well if no owner covers the file | G1 (unchanged) |
| A literal secret inside a nested Terraform expression or block | G1 and G7 (introduced) | G1 (unchanged) |
| A stored client secret (`vault_ref`: a Kubernetes Secret or SealedSecret, `secrets.*CLIENT_SECRET`, a compose file secret, the static `client-secret` input) where federation is available | G6 (introduced) and drift `lifespan_changed` | G6 (unchanged) |
| The same without a federation context | drift `lifespan_changed` only | nothing |
| A Kubernetes Secret volume tied to a key-file variable | G7 and G8 (the identity is renamed), and G6 where it applies | as for any identity |
| A remote MCP server whose scope header is already `all` | G3 (introduced) | as for any identity |

G7 is critical in production, and G3 is critical in production when newly introduced, so the gate can fail once on
the upgrade. Re-make the lockfile with this version (`mode: lock-preview`, or `grantlock lock` from release
`v0.3.0` or later), review the diff and commit it. To stay on detector 0.2.0
for now, pin the Action to the first release's commit, `68e7707dd9b86ff3fcb5da51c8afc27b0c872088`,
instead of `@v1`.

### After a surfaces update

This version's table of GitHub Actions `permissions:` keys has 17 keys (`surfaces@2026-12`). A lockfile made with an
older table and containing a `read-all` or `write-all` workflow would show the five new keys as a G2 (scope added).
The Action marks such a G2 as `surfaces-update` and, with `surfaces-update-g2: warn`, does not count it. Re-run
`grantlock lock` and commit the result after a surfaces update.

## Evidence pack

`mode: evidence` writes `grantlock-evidence.json` and `grantlock-evidence.md`: the inventory, the findings and a
**suggestive** mapping of finding classes to NIST SP 800-53 (IA-5, AC-6) and SOC 2 (CC6.1, CC6.6). It is not an
audit, an attestation or evidence of compliance with either framework.

## Accuracy record: GATE 2 is FAIL (disclosed)

The detector in this Action is the published GrantLock CLI (`NagaYu/grantlock`, commit
`7f52a27`, release `v0.3.1`), which is v1
(`f454046`) plus five recorded changes. E-1 to E-3 came with v0.2.0: the GitHub Actions `permissions:` key table was
updated to the 17 keys documented on 2026-12-05 (`surfaces@2026-12`, see SURFACES.md); the version became 0.2.0; and
the `$id` of the five output schemas changed so that the bundled jsonschema 4.17.3 resolves them locally. E-4 is
release 0.3.0: eight changes to detection rules and the version 0.3.0. E-5 is release 0.3.1: how the detector handles
malformed or hostile input (exit 3 for an internal error, values of the wrong type read as absent, refused lock and
policy links, refused backtracking patterns, encoded SARIF and evidence locations) and the version 0.3.1; no
detection rule changed, and on the disclosed corpora and the sealed holdouts its outputs are the same as 0.3.0's
apart from the version. `vendor/MANIFEST.json` lists all five. The record below applies to 0.3.1 as to 0.3.0.

- **The formal GATE 2 result is still FAIL.** On sealed holdout v2 (written by a second independent author) recall
  was within the bar (G2 7/8, G3 7/8, G7 8/8; mean 91.7%), but **5 of 16 clean cases produced false positives**
  (limit: 5%). Holdout v2 has since been seen, so GATE 2 cannot be re-run on it.
- The single compose rule behind those five was narrowed in fix round 2, and version 0.3.0 applies the same rule on
  every surface.
- Version 0.3.0 changes eight detection rules (recorded as D-062 to D-065 and D-069 to D-072). It was scored twice,
  each time once, on new sealed corpora pre-registered before they were generated:
  - holdout v3 (160 cases, rules D-062 to D-065 only): **failed** the pre-registered bar, because inline-secret (G1)
    recall was 7/10 against 80%.
  - holdout v4 (160 cases, the 0.3.0 rules): **passed** the same bar. Clean false positives 0 of 60 (95% upper bound
    4.9%); G1 9/10; G7 9/10; G2, G3, G4, G5, G6, G8 10/10 each.
- The bar for v3 and v4: clean false positives ≤ 5%; G2, G3 and G7 each ≥ 80% and their mean ≥ 90%; G4, G5, G6 and
  G8 each ≥ 80%; G1 ≥ 80%; strict matching on class, file and component. A pass of this bar is not a GATE 2 pass.
- With 10 cases per class these are small samples: 9/10 is consistent with a true recall as low as about 61%. G1 and
  G7 are each one miss away from the bar.
- Known gap found by v4: a credential whose name is not on GrantLock's list (for example Redis `--requirepass`
  with a plain password, or a variable named `*_SDK_KEY`) is not detected unless the value has a known shape.
- Holdout v3 was written in the same session that made the fixes; holdout v4 in a separate session of the same
  model family. Neither comes from an independent author.

What this means for you: the free `check` gate is the same gate as the CLI. It fails only on new critical findings,
and the false-positive record above applies to it.

Full records: `reports/phase2.md`, `reports/phase2-fix.md`, `reports/phase2-fix2.md` and the README's "Changes in
v0.3.0" and "Changes in v0.3.1" in `NagaYu/grantlock`. Holdout corpora are not published.

## How the Action runs

- A composite action. `actions/setup-python` installs Python 3.12 (not added to the job's `PATH`). The wrapper runs
  with `-E -s -B -X utf8` (Python's UTF-8 mode) from the Action's own directory.
- Before every run the wrapper checks every bundled file against `vendor/MANIFEST.json` (git blob and sha256). A
  mismatch exits 2 and the detector is not started.
- The detector runs in separate processes with an empty temporary working directory, the checkout given as an
  absolute `--repo`, and the bundle first on its import path; your files are never on the import path. It reads
  `grantlock.json` and `grantlock.policy.json` from the repository root, as the CLI does. Each detector command has
  10 minutes; one that takes longer is stopped and the run exits 2.
- Text from your repository (file names, identity names, messages) appears in the job summary as code, so Markdown
  links, images and @-mentions in it are not rendered. The copy of the summary in the job log is written with
  workflow commands stopped, so no line of it is read as a command.
- Use `on: pull_request`. Do not run this Action under `pull_request_target`: that event runs with your
  repository's secrets and a write token, checking out a fork's code there is unsafe, and the Action needs neither.

## Licences

- Running this Action is permitted by [`EULA.md`](EULA.md) (free use, commercial use included, gating included).
  The public repository `NagaYu/grantlock` and its `LICENSE` (record copy in `vendor/LICENSE`) permit viewing for
  evaluation only; `EULA.md` does not change that.
- Third-party software bundled in `vendor/` keeps its own licence: [`THIRD_PARTY.md`](THIRD_PARTY.md).
- What the detector judges, and as of when: [`SURFACES.md`](SURFACES.md).
