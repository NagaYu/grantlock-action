# GrantLock Action — Licence for Free Use

> This licence applies to the Action as published in `NagaYu/grantlock-action`, from its first public release
> (`v1`).
>
> The public GrantLock repository (`NagaYu/grantlock`) is visible so that it can be read and evaluated. Its `LICENSE`
> (record copy: `vendor/LICENSE`) grants no licence beyond viewing the materials for evaluation. **This document is
> the only permission to run this Action, and the GrantLock detector bundled in it, without a paid licence.** It does
> not change the public repository's `LICENSE`, and it gives no permission for the public repository itself.
>
> No lawyer has read this licence, and it gives no legal advice.

Copyright (c) 2026 NagaYu. All rights reserved.

## 1. Scope

This licence covers your use of the GrantLock GitHub Action (`NagaYu/grantlock-action`, "the
Action") in its free modes (`check`, `scan`, `lock-preview`, `evidence`). The Action consists of:

- the wrapper in `wrapper/` and `action.yml`;
- the GrantLock detector in `vendor/grantlock/` ("the bundled detector"): the public GrantLock CLI v1 with the
  changes recorded in `vendor/MANIFEST.json`;
- the documents in this repository, including `SURFACES.md`;
- third-party software in `vendor/yaml/`, `vendor/jsonschema/`, `vendor/attr/`, `vendor/attrs/` and
  `vendor/pyrsistent/`, which is licensed to you by its authors under its own licence (`THIRD_PARTY.md`). This
  licence does not limit anything those licences allow.

The paid modes (`org`, `org-lock`) are not covered by this licence.

## 2. What you may do

1. Run the Action, unmodified, as a step in GitHub Actions workflows of any repository, at no charge.
2. Use it for any purpose, **commercial use included**: in repositories of companies and other organisations, in
   private repositories, and in work you are paid for.
3. **Gate on its output.** You may use the Action's exit code to fail a job, a required status check or a deployment.
   You may keep the files it writes (inventory, findings, SARIF, lock draft, evidence pack), its annotations, job
   summary and step outputs, read them with other tools, upload the SARIF to code scanning, and act on any of them.
4. Commit the lock draft the Action writes (as `grantlock.json`) to your repository. The lockfile describes your
   repository and is yours.

The bundled detector may be run only by the Action, as part of a run of the Action.

## 3. What you may not do

- Run the bundled detector, or a copy of it, other than through the Action. Outside the Action, including the public
  command line `python3 -m grantlock`, the public repository's `LICENSE` applies.
- Copy the bundled detector out of the Action, or distribute the Action, the bundled detector or a modified version
  of either, except through what GitHub itself provides for public repositories.
- Change the Action so that it runs the paid modes, or run a changed copy for that purpose.
- Delete or alter any notice of copyright, licence or attribution. This includes `vendor/LICENSE` and every
  third-party licence file that `THIRD_PARTY.md` lists.

These limits are conditions of this licence. The code is public and nothing enforces them technically.

## 4. Ownership

This licence permits use; it is not a sale. The Action, the bundled detector and the documents in this repository
stay with the copyright holder, and every right not granted in §2 is reserved.

`SURFACES.md` lists tables taken from third-party specifications and documentation (MCP client file formats, GitHub
Actions syntax and permission keys, Kubernetes, Terraform, the Compose Specification) with their sources. Those
specifications belong to their owners; this licence grants nothing in them.

## 5. Your data

- **Values are never read into the output.** The detector records names, providers, storage classes, lifespans,
  scopes, owners and, for an inline literal, a format class from a fixed table. It never records a secret value, a
  slice of a value or a hash of a value (`README.md`, "What is recorded — and what never is").
- **The Action's own code makes no network request in the free modes**, and the bundled detector makes none and reads
  no clock. Nothing about your repository is sent anywhere. Everything the Action writes stays on the runner, in your
  workflow's job summary, annotations and step outputs, and in whatever you choose to upload.
- `actions/setup-python`, which the Action uses to install Python 3.12, may download Python. It is GitHub's action,
  under its own terms.
- The `licence-key` input is accepted and not used by this version of the Action.

## 6. What a verdict is; no warranty; limitation of liability

**What a verdict is.** A verdict is computed by the detector recorded in `vendor/MANIFEST.json` against the tables of
`surfaces@2026-12` (`SURFACES.md`), from the files in the checked-out tree. It covers the surfaces listed there and no
others. It reads declarations, not values, so "the same identity" means the same declared name, not the same secret.
A platform change after a table's date is not in the verdict. A pass means that no counted finding was produced from
those files; it does not mean that the configuration is safe or least-privileged. A verdict may be wrong, and it may
miss things.

**GATE 2.** The detector failed its pre-registered GATE 2: on sealed holdout v2, 5 of 16 clean
cases produced false positives (limit 5%); recall was within the bar. GATE 2 stays failed. Later sealed corpora: v3
failed and v4 passed their pre-registered bars for version 0.3.0; see README. Neither was written by an independent
author, and the samples are small. Known misses remain. The record is in `README.md` ("Accuracy record: GATE 2 is
FAIL").

**The evidence pack** maps finding classes to NIST SP 800-53 and SOC 2 controls as a suggestion. It is not an audit,
an attestation or evidence of compliance.

THE ACTION AND THE BUNDLED DETECTOR ARE PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED. NO
WARRANTY IS GIVEN THAT A VERDICT IS ACCURATE OR COMPLETE, OR THAT THE ACTION IS FIT FOR YOUR PURPOSE.

TO THE EXTENT THE APPLICABLE LAW ALLOWS, IN NO EVENT SHALL THE COPYRIGHT HOLDER BE LIABLE FOR ANY CLAIM, DAMAGES OR
OTHER LIABILITY ARISING FROM, OUT OF OR IN CONNECTION WITH THIS ACTION. THIS INCLUDES LOSS CAUSED BY A FALSE POSITIVE,
BY A MISSED FINDING, AND BY PASSING OR FAILING A JOB OR A DEPLOYMENT BECAUSE OF THE ACTION'S OUTPUT.

## 7. End of this licence

This licence ends automatically if you do something §3 does not allow; you must then stop using the Action. Later
versions of the Action may come on other terms or without a free mode.

## 8. Transfer of the copyright

If the copyright in GrantLock is transferred, this licence continues for the versions of the Action published before
the transfer.

## 9. GitHub Marketplace

The Action is not listed on GitHub Marketplace.

## 10. Contact

Questions about this licence: https://nagayu-portfolio.nagayu.workers.dev/en (the contact page given in the public
repository's `LICENSE`).
