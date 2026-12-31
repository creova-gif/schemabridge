> **Open core** — Apache-2.0 core, enterprise governance in `ee/`. Working software, no release published yet.
> From the same practice as the instruments: [`keelway-verify`](https://github.com/creova-gif/keelway/tree/main/pkgs/keelway-evidence) · [`attestline`](https://github.com/creova-gif/attestline)

<p align="center">
  <img src="docs/assets/banner.png" alt="schemabridge — every field has a contract." width="1280">
</p>

<p align="center">
  <a href="https://github.com/creova-gif/schemabridge/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/creova-gif/schemabridge/actions/workflows/ci.yml/badge.svg"></a>
  <img alt="Python ≥3.12" src="https://img.shields.io/badge/python-%E2%89%A53.12-4F46E5">
  <a href="LICENSE"><img alt="Apache-2.0 core" src="https://img.shields.io/badge/license-Apache--2.0%20core-4F46E5"></a>
  <img alt="122 tests" src="https://img.shields.io/badge/tests-122%20passing-4F46E5">
  <img alt="eval corpus 28/28" src="https://img.shields.io/badge/eval%20corpus-28%2F28-4F46E5">
</p>

**schemabridge** is a deterministic data-contract CI gate: lint YAML data
contracts, detect breaking SQL/Parquet/JSON schema evolutions, and tag PII
columns before ingestion — locally, in seconds, with machine-readable exit
codes. A field either maps or the contract fails; it never silently drops.

## Quickstart (<2 min)

```bash
pip install "git+https://github.com/creova-gif/schemabridge"  # or: pip install -e . in this repo
schemabridge init contract.yaml   # writes a valid skeleton
schemabridge check contract.yaml  # lint + PII scan in one gate
```

You'll see lint findings, PII tags, and an exit code your CI can gate on.

## Commands

| Command | What it does | Exit codes |
|---------|--------------|------------|
| `schemabridge init [path]` | Write a minimal valid contract (`--dialect sql\|parquet\|json`, `--force` to overwrite) | 0, 3 |
| `schemabridge lint <file>` | Rule check: unknown types, bad names, container shape, constraint validity, ReDoS-suspect patterns | 0 clean / 1 warnings / 2 errors |
| `schemabridge pii <file>` | Name/description PII heuristics (`--write` tags columns atomically, `--fail-on-pii` → exit 2) | 0 / 2 |
| `schemabridge diff <old> <new>` | Classify every change SAFE/WARNING/BREAKING; verdict drives exit | 0 SAFE / 1 WARNING / 2 BREAKING |
| `schemabridge check <file>` | lint + PII always; diff when `--baseline <old>` is passed — one gate command | 3 > 2 > 1 > 0 |

## Output & exit contract

- Exit codes: `0` clean, `1` warnings, `2` breaking/policy, `3` usage.
  `check` applies precedence 3 > 2 > 1 > 0.
- `--format text|json|sarif` (SARIF on `lint|diff|check` only), `--json`
  aliases `--format json`.
- Errors print `path:line: rule: message (got X, expected Y); fix: <cmd>`
  on stderr.
- Deterministic: sorted findings, no colors (`NO_COLOR`/non-TTY same
  bytes), no timestamps unless `--timestamps`.

## Useful flags

- `--strict` — warnings exit 2.
- `--fail-on-pii` — PII findings escalate to exit 2.
- `--require-version-bump` — unchanged `version:` is a policy failure (exit 2).
- `--config <path>` / `SCHEMABRIDGE_CONFIG` / `.schemabridge.yaml`
  discovery (cwd walk-up, stops at the first `.git`/`pyproject.toml`
  directory) — `severity_overrides` remaps lint/PII severities
  bidirectionally (overridden findings are marked `overridden: true`;
  **diff severities are never overridable**), `pii_patterns` adds custom
  regexes, `audit: <path>` enables the chained log (confined to the
  config directory).
- `--audit <path>` — append hash-chained, tamper-evident audit records
  (mode 0600, opt-in).
- `pii --write` — the only mutating flag; writes are atomic
  (tmp + rename; a crash leaves the original intact) and preserve
  comments/key order.

## Contract schema

```yaml
name: orders-contract
version: 1.0.0        # semver
dataset: orders
owner: data@example.com
format: sql           # sql | parquet | json
columns:
  - name: id
    type: INT
    nullable: false
    required: true
    pii: false        # or a category: email|ssn|phone|dob|...
    description: Primary key.
    constraints: {enum: [...], min_length: N, max_length: N, pattern: "..."}
    fields: [...]     # struct children
    items: {...}      # array element spec
    values: {...}     # map value spec
```

Nested changes are reported with `parent.child`, `items[].field`,
`values[].field` paths — see [docs/path-grammar.md](docs/path-grammar.md).

## What counts as BREAKING

Column removed · type narrowed · `nullable true→false` ·
`required false→true` · constraint tightened (enum shrink, maxLength down,
pattern added, minLength up) · type-family change · PII flag removed ·
required column added. Full table: `docs/plans/2026-12-11-full-build-plan.md` §5.2;
lattice edge rules: [ADR-001](docs/adr/ADR-001-type-lattice.md).

## Open-core boundary

Apache-2.0 core (`src/schemabridge/`); license-gated `ee/` features load
only through `src/schemabridge/_ee.py` — absent ee package = clean skip
on soft hooks, exit 3 on explicit `schemabridge ee` calls. CI proves it:
`rm -rf ee && pytest` stays green. See
[ADR-002](docs/adr/ADR-002-open-core-boundary.md).

## Development

```bash
pip install -e ".[dev]"
pytest                                   # full suite
mv ee /tmp/ee && pytest && mv /tmp/ee ee  # ee-absent layout (same as CI)
python benchmarks/run_benchmarks.py      # corpus benchmark -> benchmarks/results/latest.json
```

---

<p align="center"><sub>Read, mapped, checked, shipped. — the gate does the talking.</sub></p>
