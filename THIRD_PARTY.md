# GrantLock Action — Third-party software

> The four licence files below were read from the bundled files on 2026-12-05; versions, sources and hashes are
> those recorded in `vendor/MANIFEST.json`.

## Bundled in `vendor/`

The detector needs PyYAML and jsonschema. jsonschema 4.17.3 is the last series that does not need `referencing` and
`rpds-py` (a Rust extension); it needs attrs and pyrsistent. All four are bundled as pure-Python modules, without
compiled extensions, and are used by the bundled detector only (the wrapper uses the Python standard library).

| Path | Software | Version | Source (as recorded in `vendor/MANIFEST.json`) | Files | Licence | Licence file (sha256) |
|---|---|---|---|---|---|---|
| `vendor/yaml/` | PyYAML | 6.0.3 | The pure-Python modules and licence file of the PyYAML 6.0.3 wheel, checked against its `RECORD`; no C extension (`_yaml`), so `yaml.__with_libyaml__` is false | 18 | MIT | `vendor/yaml/LICENSE` (`8d3928f9dc4490fd635707cb88eb26bd764102a7282954307d3e5167a577e8a4`) |
| `vendor/jsonschema/` | jsonschema | 4.17.3 | `jsonschema-4.17.3-py3-none-any.whl` from PyPI (sha256 `a870ad254da1a8ca84b6a2905cac29d265f805acc57af304784962a2aa6508f6`), files checked against its `RECORD`; `tests/` and `benchmarks/` not bundled | 32 | MIT | `vendor/jsonschema/COPYING` (`4f92a015a13c4d1a040bef018aa13430b4f1bc73b41b16bb846c346766de7439`) |
| `vendor/attr/`, `vendor/attrs/` | attrs | 25.4.0 | `attrs-25.4.0-py3-none-any.whl` from PyPI (sha256 `adcf7e2a1fb3b36ac48d97835bb6d8ade15b8dcce26aba8bf1d14847b57a3373`), files checked against its `RECORD` | 32 | MIT | `vendor/attrs/LICENSE` (`882115c95dfc2af1eeb6714f8ec6d5cbcabf667caff8729f42420da63f714e9f`) |
| `vendor/pyrsistent/` | pyrsistent | 0.20.0 | `pyrsistent-0.20.0-py3-none-any.whl` from PyPI (sha256 `c55acc4733aad6560a7f5f818466631f07efc001fd023f34a6c203f8b6df0f0b`), files checked against its `RECORD`; the pure-Python wheel has no `pvectorc`; `_pyrsistent_version.py` is not imported and not bundled | 20 | MIT | `vendor/pyrsistent/LICENSE.mit` (`3fd3d3d1ab9c733ee453fbf3bbbaa845440d0d8c20d7b5a039d2e46a2ed7fc01`) |

Copyright lines, as they appear in the licence files:

- PyYAML: "Copyright (c) 2017-2021 Ingy döt Net", "Copyright (c) 2006-2016 Kirill Simonov".
- jsonschema: "Copyright (c) 2013 Julian Berman".
- attrs: "Copyright (c) 2015 Hynek Schlawack and the attrs contributors".
- pyrsistent: "Copyright (c) 2023 Tobias Gustafsson".

The full licence text of each is in the licence file named in the table; those files are part of the bundle and are
checked against `vendor/MANIFEST.json` before every run.

`vendor/jsonschema/schemas/` holds the JSON Schema meta-schemas (drafts 3 to 2020-12) as shipped inside the
jsonschema wheel. Whether they carry terms of their own, apart from jsonschema's licence, has not been checked.
Whether the bundled PyYAML modules are byte-identical to the PyPI sdist and to the other 6.0.3 wheels has not been
checked.

## Not third-party

| Path | What | Licence |
|---|---|---|
| `vendor/grantlock/` | The GrantLock detector, version 0.2.0: public v1 (`NagaYu/grantlock` `f454046`, tree `058b1baf`) with the changes E-1 to E-3 recorded in `vendor/MANIFEST.json`. Byte-identical to `grantlock/` of the public release `v0.2.0` of `NagaYu/grantlock` (commit `f275b23`, tree `aa805d3d`), checked 2026-12-07 | Proprietary, all rights reserved. Used in this Action under `EULA.md` |
| `vendor/LICENSE` | A record copy of the public repository's `LICENSE` (`NagaYu/grantlock` `f454046`) | — |
| `wrapper/`, `action.yml`, the documents | The Action's own code and documents | Proprietary, all rights reserved. Used under `EULA.md` |

## Used, not bundled

| Action | Pinned commit | Release | Licence |
|---|---|---|---|
| `actions/setup-python` | `6d4fd22b20465ccc0f7354476588e8df7c9ca0e0` | v7.1.0 | MIT (the `LICENSE` file at the pinned commit, read 2026-12-07) |

It is fetched by the GitHub runner when the Action runs and is not copied into this repository. It installs Python
3.12 on the runner; Python is not part of this repository.

## Names of other products

The documents name products and specifications (GitHub Actions, GitHub Agentic Workflows, the Model Context
Protocol and its clients, Kubernetes, Terraform, Docker Compose, NIST SP 800-53, SOC 2) to say which files are read
and what the output refers to. No source code of those products is in this repository.
