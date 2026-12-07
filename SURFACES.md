# GrantLock Action — Surfaces `surfaces@2026-12`

> This file says which configuration surfaces the bundled detector judges, and the date and source of each table it
> judges them with. `EULA.md` §6 refers to it. Nothing here is legal advice.

## What `surfaces@2026-12` means

- **One unit per Action version.** This version of the Action is pinned to `surfaces@2026-12`. The value is in
  `vendor/MANIFEST.json` (`"surfaces": "2026-12"`), in the job summary and in the step output `surfaces`. It is not in
  the verdict JSON: the detector's schemas are closed, and the verdict files stay byte-identical to the public CLI.
- **A verdict is a verdict of the detector recorded in `vendor/MANIFEST.json` against these tables.** A platform change
  after a table's date — a new permission key, a new MCP client format, a new IAM resource type — is not in the
  verdict until a new `surfaces@YYYY-MM` is released with a new version of the Action.
- **A table is dated by when its content was taken from its source**, not by a product version. Where a table was
  carried over from the public v1 detector without re-reading its source, the row says so.
- Re-checks without a change are recorded at the end of this file and do not change the version.

## Surfaces

| Surface | Treatment | Table date | Source |
|---|---|---|---|
| MCP client configuration (JSON / JSONC) | pinned | 2026-12-05 | The client file names counted in the Business Gate 0 census (GitHub code search, 2026-12-05, §2.3 of `BUSINESS-GATE0.md`); the detector's rule is the public v1's (SPEC §3.1). Each client's own documentation was not re-read for this table |
| GitHub Actions workflows | pinned | 2026-12-05 | GitHub Docs, "Workflow syntax for GitHub Actions", `permissions` (https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#permissions), read 2026-12-05 (business Phase 2a, T-0) |
| GitHub Actions: federated authentication actions | pinned | 2026-11-07 (public v1) | The detector's table as published in v1. The four actions' input names were not re-read for surfaces@2026-12 (U-6) |
| `.env` and `.env.*` (names only) | pinned | 2026-11-07 (public v1) | The detector's own naming rule (DECISIONS D-044); no third-party specification |
| docker-compose | pinned | 2026-11-07 (public v1) | Compose Specification (`secrets`, `env_file`, `environment`) as modelled in v1 (D-024, D-049). The date the Compose Specification was read for v1 is not recorded |
| Kubernetes manifests | bundled with a reservation | 2026-11-07 (public v1) | `rbac.authorization.k8s.io/v1`, ServiceAccount, Secret, and the cloud providers' workload-identity annotations, as modelled in v1 (D-026, D-040, D-042) |
| Terraform | bundled with a reservation | 2026-11-07 (public v1) | Resource types of the `aws`, `google`, `azurerm` and `azuread` providers, as modelled in v1 (D-028, D-041, D-043). Provider versions are not pinned |
| GitHub Agentic Workflows (gh-aw) | bundled with a reservation: the compiled `.lock.yml` only, read as GitHub Actions | 2026-12-05 | gh-aw documentation (https://github.github.com/gh-aw/), read 2026-12-05 (T-0, U-5); GitHub changelog 2026-10-28 (general availability) |
| Codex `config.toml` (`[mcp_servers]`) and other TOML | out of scope | — | The detector has no TOML parser |
| gh-aw `.md` frontmatter | out of scope | — | Not parsed; only the compiled `.lock.yml` is read |
| Configuration examples inside README files | out of scope | — | D-037 |

"Bundled with a reservation": Kubernetes and Terraform are the surfaces where sealed holdout v2 found misses (nested
Terraform maps; service-account key files mounted from a Kubernetes Secret volume). gh-aw has no case in GrantBench or
in any holdout, so it has not been measured. Remote MCP servers that set toolsets by HTTP header are a known miss
within the pinned MCP surface. The accuracy record is in `README.md`.

## GitHub Actions `permissions:` keys

17 keys. "Levels" are the levels the key accepts other than `none`. `read-all` gives every key that accepts `read` at
`read` (15 keys); `write-all` gives every key that accepts `write` at `write` and `vulnerability-alerts` at `read`. An
explicit `permissions:` mapping is recorded key by key as written, including keys not in this table.

| Key | Levels | Public v1 (`f454046`) | `surfaces@2026-12` |
|---|---|---|---|
| `actions` | read, write | yes | unchanged |
| `artifact-metadata` | read, write | no | added |
| `attestations` | read, write | no | added |
| `checks` | read, write | yes | unchanged |
| `code-quality` | read, write | no | added |
| `contents` | read, write | yes | unchanged |
| `copilot-requests` | write | no | added |
| `deployments` | read, write | yes | unchanged |
| `discussions` | read, write | yes | unchanged |
| `id-token` | write | yes | unchanged |
| `issues` | read, write | yes | unchanged |
| `packages` | read, write | yes | unchanged |
| `pages` | read, write | yes | unchanged |
| `pull-requests` | read, write | yes | unchanged |
| `security-events` | read, write | yes | unchanged |
| `statuses` | read, write | yes | unchanged |
| `vulnerability-alerts` | read | no | added |

Removed from the table: `repository-projects` (in public v1, not in the documentation read on 2026-12-05). It is no
longer part of the `read-all` / `write-all` expansion; an explicit `repository-projects:` key is still recorded as
written.

- Public v1 expanded `read-all` / `write-all` to all 13 of its keys at one level, including `id-token: read`. From
  `surfaces@2026-12` the expansion follows the levels above. Whether `write-all` grants `id-token: write` is not stated
  in the documentation; the detector assumes it does (the broader reading).
- A lockfile made before `surfaces@2026-12` with a `read-all` / `write-all` workflow shows the five added keys as a G2
  on the next `check`. The Action marks it `surfaces-update` (`README.md`, "After a surfaces update").

## GitHub Actions: federated authentication actions

| Action (`uses:`) | Provider | Inputs read as long-lived credentials | Inputs that name a federated principal |
|---|---|---|---|
| `aws-actions/configure-aws-credentials` | aws | `aws-access-key-id`, `aws-secret-access-key`, `aws-session-token` | `role-to-assume` |
| `google-github-actions/auth` | gcp | `credentials_json` | `service_account`, `workload_identity_provider` |
| `azure/login` | azure | `creds`, `client-secret` | `client-id` |
| `pypa/gh-action-pypi-publish` | pypi | `password` | — (trusted publishing) |

## MCP client configuration

| File | Top-level key | Format |
|---|---|---|
| `.mcp.json` | `mcpServers` | JSON |
| `.vscode/mcp.json` | `servers` | JSONC |
| `.cursor/mcp.json` and other `mcp.json` | `mcpServers` | JSON / JSONC |
| `claude_desktop_config.json` | `mcpServers` | JSON |
| `.gemini/settings.json` | `mcpServers` | JSON |

The detector's rule does not depend on the file name: any `*.json` file with a top-level `mcpServers` object, or with
`mcp` in its name and a top-level `servers` object, is read as MCP configuration. Files of that shape under other
names are read, but only the five forms above are named as supported. `package-lock.json`, `composer.lock`,
`grantlock.json` and `grantlock.policy.json` are never read as configuration.

## `.env` and docker-compose

- `.env` and `.env.<anything>`: names only, never values. Template files (`.env.example`, `.env.sample`,
  `.env.template`, `.env.tmpl`, `.env.dist`, `.env.defaults`, `.env.default`, `.env.schema`, `.env.tpl`) declare
  names; any other `.env*` file uses them (D-044).
- Compose files: `compose.yml`, `compose.yaml`, `docker-compose.yml`, `docker-compose.yaml`, and the same names with a
  middle part (`compose.<part>.yml`, for example `docker-compose.prod.yml`). The first dot-separated piece of the
  middle part is read as the environment, unless any piece is `override`, `local`, `example`, `sample`, `template`,
  `base` or `common`.

## Kubernetes (with a reservation)

- Kinds: `Role`, `ClusterRole`, `RoleBinding`, `ClusterRoleBinding`, `ServiceAccount`, `Secret` and `SealedSecret`, and the workloads
  `Pod`, `Deployment`, `StatefulSet`, `DaemonSet`, `ReplicaSet`, `Job`, `CronJob`, `ReplicationController`.
- Workload-identity annotations on a ServiceAccount:

| Annotation | Provider |
|---|---|
| `eks.amazonaws.com/role-arn` | aws |
| `iam.gke.io/gcp-service-account` | gcp |
| `azure.workload.identity/client-id` | azure |

## Terraform (with a reservation)

Principals:

| Resource type | Provider |
|---|---|
| `aws_iam_role` | aws |
| `aws_iam_user` | aws |
| `google_service_account` | gcp |
| `azurerm_user_assigned_identity` | azure |
| `azuread_service_principal` | azure |

Static keys:

| Resource type | Provider |
|---|---|
| `aws_iam_access_key` | aws |
| `google_service_account_key` | gcp |
| `azuread_application_password` | azure |
| `azuread_service_principal_password` | azure |

Consumers (resources that run as a principal): `aws_lambda_function`, `aws_ecs_task_definition`,
`aws_iam_instance_profile`, `aws_eks_pod_identity_association`, `aws_codebuild_project`, `aws_sfn_state_machine`,
`aws_batch_compute_environment`, `aws_apprunner_service`, `google_cloud_run_service`, `google_cloud_run_v2_service`,
`google_cloudfunctions_function`, `google_cloudfunctions2_function`, `google_container_node_pool`,
`google_compute_instance`, `azurerm_linux_web_app`, `azurerm_windows_web_app`, `azurerm_container_app`,
`azurerm_linux_function_app`, `azurerm_kubernetes_cluster`.

Provider blocks `aws`, `google` and `azurerm`: static credential attributes are one long-lived identity per block;
federated forms (`assume_role`, `assume_role_with_web_identity`, `impersonate_service_account`, `use_oidc`, `use_msi`)
are an ephemeral identity.

## Following the platforms

Targets, not promises (design §4.4): GitHub Actions and MCP clients each quarter (March, June, September, December);
Terraform each quarter for new IAM resource types only; Kubernetes and Compose once or twice a year (June, December).
A change to any table is a change to the detector: it is published in `NagaYu/grantlock` first, then released here
as a new `surfaces@YYYY-MM` with a new version of the Action. The procedure is in `DEVELOPMENT.md` (M1).

## Re-checks without a change

None yet.
