<!-- /autoplan restore point: "/Users/justinmafie/Documents/Documents/antigravity/schemabridge/.gstack/tmp/autoplan/schemabridge-autoplan-restore-20261211.md" -->
## Implementation plan
# SchemaBridge — Full Build Plan (v1 → Month-3 Moat Milestone)

Status: DRAFT (autoplan review input)
Date: 2026-12-11
Sources: PROJECT_SPEC.md, TASKS.md, docs/MOAT.md, docs/THREAT_MODEL.md, AGENTS.md

## 1. Product

SchemaBridge is an open-core CLI + library that:

1. Lints declarative YAML **data contracts** (`DataContract` / `ColumnSpec`) across SQL, Parquet, and JSON type systems.
2. Computes a **deterministic breaking-change diff** between two contract/schema versions, classifying each change SAFE / WARNING / BREAKING, with CI-friendly exit codes.
3. Tags **PII columns** via heuristic scanning before ingestion.

Open-core boundary: `src/schemabridge/` is Apache-2.0, zero limits, standalone. `ee/` holds license-gated features behind `SCHEMABRIDGE_LICENSE_KEY`. All OSS tests must pass with `ee/` deleted.

## 2. Non-goals (this milestone)

- No live warehouse connections (no reading real DB catalogs yet).
- No hosted service / multi-tenant clearinghouse (ee/ stubs only).
- No ML-based PII detection — deterministic heuristics only.
- No Protobuf contract format (moat doc names it, but YAML+JSON-schema-derived contracts first; Protobuf lands post-M3).

## 3. Foundation work

1. `git init` inside `schemabridge/` (standalone repo; `vendor/` already ignored).
2. Extend `pyproject.toml`: `[project.scripts] schemabridge = "schemabridge.cli:main"`, `requires-python = ">=3.12"`, add `pyyaml`, `typer` + `rich` (CEO decision d1), `pytest` dev extra, `py.typed` marker.
3. Fix CI: current workflow runs `pytest` before `pip install -e .`; add editable install, Python 3.12 matrix (3.12, 3.13), and the existing `rm -rf ee && pytest` OSS-isolation job.

## 4. Package architecture (`src/schemabridge/`)

```
src/schemabridge/
  __init__.py        # health() + public API surface, lazy ee hook
  models.py          # DataContract, ColumnSpec, enums (TypeSystem, ChangeKind, Verdict, LintSeverity — see §5.2)
  types.py           # cross-system type lattice + compatibility matrix (incl. DECIMAL/TIMESTAMP rules, §5.1)
  paths.py           # single path-grammar authority: emits + parses `parent.child`, `items[].field`, `values[].field`; diff, lint, pii, report and SARIF all go through it
  contract_io.py     # YAML load/save via ruamel.yaml: `typ="safe"` reads capture `.lc` line/col marks feeding the `path:line` error contract; `typ="rt"` round-trip for `--write`; strict pydantic validation, version handling
  lint.py            # contract lint rules -> LintFinding(severity, rule, path, message)
  diff.py            # diff_contracts(old, new) -> DiffReport; SAFE/WARNING/BREAKING, per-leaf-path recursion
  pii.py             # name/path/type heuristics -> PiiTag on columns
  config.py          # .schemabridge.yaml discovery (cwd walk-up) + severity overrides + custom PII patterns (validated at load)
  report.py          # human table + JSON + SARIF output for lint/diff/check results
  cli.py             # schemabridge lint|diff|pii|check|init subcommands, exit codes
  _ee.py             # optional ee/ hook: try/except ImportError; silent no-op only when no ee feature was requested
  py.typed
```

Enterprise side (`ee/`): keep `license_check.is_enterprise_enabled()`, add `ee/hooks.py` exposing `post_diff_report(payload)` (audit logging / signing stub). The hook receives a **minimal payload**, not the full report: `{contract name, version, verdict, finding counts by severity, sha256 of the canonical JSON report}` — column paths and PII tags stay OSS-side so an ee/ feature can never exfiltrate schema content. `src/` never imports `ee` directly — only via `_ee.py` guarded import. License failure semantics: silent no-op is permitted only when no ee feature was requested. When an ee feature is explicitly invoked (a flag or config key naming an ee capability) and the license check fails, `_ee.py` prints `schemabridge: ee feature <name> requires a valid SCHEMABRIDGE_LICENSE_KEY` to stderr and exits 3 — a paid feature silently not running is a failure signalled as success.

## 5. Core semantics

### 5.1 Contract model
- `DataContract{name, version, dataset, owner, columns: [ColumnSpec], format: TypeSystem}`
- `ColumnSpec{name, type: str, nullable: bool, required: bool, pii: bool|PiiCategory, description?, constraints? (enum values, min/max length, pattern)}`
- Field semantics: `nullable` = the column's value may be null; `required` = the column must be present in producer output. All four combinations are legal; diff classification keys off each field's own transition.
- Type names normalized into a canonical lattice (e.g. `INT32`, `INT64`, `DECIMAL`, `STRING`, `TIMESTAMP`, `BOOL`, `STRUCT`, `ARRAY`, `MAP`) with per-system aliases (SQL `INT/BIGINT/VARCHAR…`, Parquet logical types, JSON `integer/string/number/object/array`).
- Lattice edge rules (pinned in ADR-001): `DECIMAL(p,s) → DECIMAL(p',s')` is SAFE widening iff `p' ≥ p`, `s' ≥ s`, and integer digits grow (`p'-s' ≥ p-s`); `TIMESTAMP` precision widening (s→ms→ns) is SAFE, narrowing is BREAKING, and `TIMESTAMP ↔ DATE` is a type-family change (BREAKING); signed→wider-signed SAFE, signed→unsigned or int→float-family is a family change; `STRING ↔ VARCHAR(n)` maps to canonical `STRING` with `maxLength` treated as a constraint, not a type change.

### 5.2 Diff classification (deterministic table)
- BREAKING: column removed; type narrowed (STRING→INT); nullable true→false (producers emitting nulls break); required false→true (consumers must now supply the column); constraint tightened (enum shrink, maxLength↓, pattern added); type system family change (numeric→string); PII flag removed (silent unmasking of previously-tagged data must never pass unnoticed).
- WARNING: required true→false (contract weakening — producers may drop a field consumers may read); column rename candidate — a removed+added pair at similarity ≥0.8 emits an additional rename WARNING, never suppressing the underlying remove(BREAKING)+add(SAFE) findings; PII flag added or PII category changed (e.g. ssn→email — downstream must act).
- Rename heuristic is pinned: `rename-v1` = Jaro-Winkler similarity over normalized names (lowercase, split on `_` and camelCase boundaries, token-sorted), implemented with no third-party string dep; the algorithm version string is emitted on each rename finding (`heuristic: "rename-v1"`) so a future algorithm change is a visible report change, not silent verdict drift.
- Nested-type diffing recurses per leaf path: each struct field, array element, and map value transition is classified independently at its own `paths.py` path (`parent.child`, `items[].field`, `values[].field`); a type-family change at a parent node short-circuits its subtree into a single BREAKING finding at the parent path instead of a cascade of child findings.
- Lint and diff severities are distinct enums: `Verdict`/`ChangeSeverity` = {SAFE, WARNING, BREAKING} for diff; `LintSeverity` = {WARNING, ERROR} for lint findings (lint "BREAKING-class" findings map to `LintSeverity.ERROR`, which contributes to the verdict as BREAKING). Sharing one enum would let a lint-rule "breaking" leak into the diff trust contract.
- SAFE: column added nullable; description/comment changes; constraint loosening; compatible widening (INT32→INT64, DECIMAL precision↑, VARCHAR→STRING).
- Cross-format: `diff` requires both contracts to share the same top-level `format` type system; mismatched formats are a usage error (exit 3), not a diff.
- Report: per-change `{path, kind, severity, before, after, reason, overridden?, policy?}` + `verdict: SAFE|WARNING|BREAKING` + deterministic ordering (sorted by column path). Nested path grammar: `parent.child` for struct fields, `items[].field` for array element fields, `values[].field` for map values.
- Version semantics: diff compares structure only; `version` field mismatch is reported as an informational note, never affects verdict. `--require-version-bump` (opt-in) fails the gate with exit 2 — a verdict-level policy failure shares the BREAKING code because both must fail CI; JSON output marks it `"policy": true` so CI can distinguish it from a schema break.
- Exit-code matrix (all commands): `3` usage/parse/config errors (highest precedence) → `2` BREAKING → `1` WARNING → `0` SAFE. `--strict` remaps WARNING(1)→2. `--fail-on-pii` treats PII findings as BREAKING→2.
- PII exit semantics: `pii` findings are informational — exit 0 by default; `--fail-on-pii` exits 2. Inside `check`, PII findings contribute WARNING (exit 1); `--fail-on-pii` promotes them to exit 2.
- Output: `--format {text,json,sarif}` on `lint|diff|check` (SARIF = standard SARIF 2.1.0 for GitHub/Azure ingestion); `pii` and `init` support `{text,json}` only — `--format sarif` there is a usage error (exit 3), never a silent fallback. `--json` is a documented shorthand alias for `--format json` on every command (kubectl/gh muscle memory); `--format` is the canonical flag and the only one that accepts `sarif`. Rename threshold is pinned by golden pairs at similarity 0.79 (no rename), 0.80, and 0.81 (rename) in the `evals/` corpus.

### 5.3 PII heuristics
- Name/path rules (email, ssn, phone, dob, passport, card, address, ip, lat/long pair…) with word-boundary matching and common abbreviations.
- Type gating (only string/numeric leaf columns can be PII).
- Optional `--samples <file>` regex pass later (non-goal this milestone).
- CLI: `schemabridge pii contract.yaml` prints column PII tags and exits 0 (findings are informational); `--fail-on-pii` exits 2 when any finding exists. `severity_overrides` never change this — they affect the severity label shown in reports and inside `check`, not standalone `pii` exit behavior. `--write` annotates the file in place — explicit opt-in, the only input-contract mutation the OSS CLI performs besides `init` scaffolding. `--write` is atomic (write to `<file>.tmp` then rename); a mid-write failure leaves the original untouched and the error names the untouched path. `--write` uses ruamel `typ="rt"` round-trip mode so comments, key order, and formatting survive — a `pii --write` that reformats the user's contract would make the tool hostile to adopt.
- User-supplied regexes (`constraints.pattern`, `pii_patterns`) are a ReDoS surface: all pattern matching runs through the `regex` module with a hard 50 ms timeout per match; a timeout is reported as a lint WARNING (`pattern-timeout`), never a hang. Config load additionally rejects patterns containing nested quantifiers on unbounded groups (`(.*)*`, `(a+)+` shapes) at validation time.

### 5.4 Composite command, lint defaults & config
- `schemabridge check contract.yaml [--baseline old.yaml]` — lint + PII always; adds diff when `--baseline` is given. Single verdict + merged exit code per the matrix above; PII findings contribute WARNING→1 unless `--fail-on-pii` →2. Accepts the same `--format`, `--strict`, and `--audit` flags as the individual commands.
- `schemabridge init [path] --dialect sql|parquet|json` — writes a minimal valid contract skeleton (name, version `0.1.0`, dataset, owner, two example columns) that lints clean; refuses to overwrite an existing file without `--force`. (`--dialect` names the contract's type system; `--format` stays exclusively an output-format flag, so `init --format json` unambiguously means JSON output of `{created, dialect}`.)
- Lint default severities (before overrides): duplicate column, unknown type name, missing required contract field → BREAKING-class findings; constraint sanity (uncompilable pattern, empty enum, minLength>maxLength) → WARNING.
- `.schemabridge.yaml` — discovered by walking up from cwd to the first directory containing `.git` or `pyproject.toml`; if no config file is found there, the walk stops and defaults apply (never continues to filesystem root). `--config <path>` on every command (or `SCHEMABRIDGE_CONFIG` env var) overrides discovery — required for CI jobs running outside the repo root. `severity_overrides` remaps lint-rule and PII-pattern severities between WARNING and BREAKING — diff change-kind severities are never overridable (the classification table is the determinism trust contract). Any downgrade is marked `overridden: true` on the finding in every report; `--strict` still forces WARNING→exit 2. `pii_patterns` adds custom PII regexes. `audit: <path>` enables the hash-chained audit log (see Phase E).
- Provisional descope gates: if SARIF output fails SARIF 2.1.0 schema validation in Phase D2 tests, ship `--format {text,json}` only (d2 cut); if `severity_overrides` can't be kept deterministic in Phase D2, ship `pii_patterns` only and defer overrides (d3 cut).

## 6. Build order (from TASKS.md day 1–5, expanded; moat directive applied)

- **Phase A (day 1–3):** `git init`; models.py + types.py + paths.py + contract_io.py (ruamel safe-mode reads carry `.lc` line/col marks — this is what makes the `path:line` error contract possible; ~1 day of the phase is the mark→path mapping alone); example contracts in `examples/`; unit tests for validation (bad YAML, unknown type, dup columns, invalid enum/pattern, cap violations).
- **Phase B (day 2–3):** diff.py full classification matrix + report.py; golden-file tests per rule (one YAML pair per rule); CLI `diff`. Deterministic ordering, no timestamps by default (determinism = process-power moat proof).
- **Phase C (day 3–4):** pii.py + `schemabridge lint` (duplicate columns, unknown types, missing required fields, constraint sanity) + `pii` subcommand; exit-code tests.
- **Phase D (day 4–6):** `_ee.py` hook + OSS-isolation test (`rm -rf ee` simulation), CI matrix, ADR-001 (type lattice + severity model), ADR-002 (open-core hook seam), README quickstart (install → `init` → `check` → GitHub Actions YAML snippet, each step showing real expected output; TTHW proof: 3 commands, <2 min, no credentials or data source). Docs pages (README-linked or `docs/`): the exit-code matrix verbatim, the SAFE/WARNING/BREAKING classification table as the public trust contract (not just ADR-001), `.schemabridge.yaml` schema reference, and the nested path grammar (`parent.child`, `items[].field`, `values[].field`) — each with a copy-paste example.
- **Phase D2 (day 6–8, CEO-accepted expansions, sequential after D):** `config.py` + `.schemabridge.yaml` overrides (~3 files incl. tests); `check` composite command + `init` scaffold (~1 day each incl. tests); SARIF output in report.py (~2 files). Timeline rebaseline: expansions add ~3 days on top of day 1–6 core.
- **Phase E (moat instrumentation, day 8+):**
  - `evals/` — versioned golden diff/lint corpus + `PROVENANCE.md` manifest (proprietary-resources moat; only self-authored/synthetic fixtures, no customer data).
  - `benchmarks/` — reproducible harness: deterministic-pass-rate, latency, and failure-recovery vs. baseline (manual review + naive "LLM wrapper" diff baseline); outputs tagged `synthetic|laboratory|pilot|production` per EVALUATION_METHODOLOGY.
  - Append-only audit log: hash-chained `audit.jsonl` writer for diff verdicts + ee/ mutations (process-power moat; OSS gets the writer, ee/ gets signing/rotation). Opt-in only: `--audit <path>` or `audit: <path>` in `.schemabridge.yaml`; nothing is written by default, preserving the read-only guarantee. Path confinement: a config-file `audit:` path must resolve inside the directory containing `.schemabridge.yaml` (a config that could point the log at `~/.ssh/` or a repo-unrelated path is a usage error, exit 3); only the explicit CLI `--audit` flag may name an absolute path outside it. The writer opens `O_APPEND|O_CREAT` and holds `flock` for the write so concurrent CI jobs on a shared runner cannot interleave partial lines.
  - Security gates: STRIDE invariant tests (untrusted-YAML fuzz corpus, path traversal on file args, secret-redaction check in logs), wired into CI.
  - Update `moat_register.yaml` gates only with reproducible evidence; update TASKS.md as milestones land.
- **Phase F (M3 moat milestone):** embedded CI contract check (publishable GitHub Action), cross-org feed scorecard format v0, 3 design-partner onboarding docs, replication-challenge writeup (what a competitor + frontier agents could clone in 24h/1w/3mo).
- **Phase E–F scheduling:** milestone-gated, not day-bound — the day ranges above are indicative planning windows, not deadlines.

## 6a. Moat gate mapping (per moat_register.yaml)

| Moat | Current | Plan advances to | Evidence |
|------|---------|------------------|----------|
| process_power | M2 | M3 (verified) | benchmarks/ harness + >=99% deterministic invariant pass + zero unlogged mutations |
| proprietary_resources | M1 | M2 (prototype) | evals/ versioned corpus with provenance manifest |
| brand_trust | M2 | M3 (verified) | STRIDE controls covered by automated tests in CI |

## 7. Risk / threat-model hooks

- All external input parsed via strict Pydantic v2 (`extra="forbid"`); YAML via ruamel `typ="safe"` (billion-laughs resistant); pinned caps: input file ≤ 5 MiB, YAML nesting depth ≤ 64, total YAML nodes ≤ 200k, alias/anchor expansions ≤ 10k — a violation is a usage error (exit 3) naming the breached cap, never a hang or OOM.
- Read-only by default — CLI never mutates input contracts; `--write` flags for annotation are explicit opt-in.
- ee/ mutation/audit paths isolated behind license key; OSS path never shells out or writes outside cwd.
- Determinism: diff output sorted; no timestamps in reports unless `--timestamps` flag.
- Agent-ready error contract (all commands): every exit-3 message prints `path:line: rule: message (got <actual>, expected <valid set>); fix: <command or correction>` to stderr; `--format json` mirrors each error in `errors[]` with the same fields. Config errors name the config file path; license errors name `SCHEMABRIDGE_LICENSE_KEY`; cross-format diff errors print both `format` values. Usage/validation errors are rejected before any work (exit 3 highest precedence — never a partial result).
- Terminal behavior: `rich` honors `NO_COLOR` and non-TTY output automatically (plain text in CI logs); no color codes ever reach stderr/stdout when not attached to a terminal.

## 8. Success criteria

- `schemabridge diff old.yaml new.yaml` produces correct SAFE/WARNING/BREAKING on the golden corpus; exit codes verified in tests.
- `schemabridge check` merges lint/PII/diff verdicts with the documented exit-code precedence; `schemabridge init` scaffold lints clean; `--format sarif` output validates against the SARIF 2.1.0 schema on lint/diff/check.
- `.schemabridge.yaml` severity overrides apply to lint/PII findings only, `overridden: true` downgrades visible in reports; override + `--strict` interaction tested; diff severities proven non-overridable.
- `benchmarks/` harness runs green and STRIDE invariant tests pass in CI (moat-gate evidence for §6a).
- `pytest` green with and without `ee/`; `pip install -e .` gives working `schemabridge` CLI on 3.12/3.13.
- Public API (`from schemabridge import diff_contracts, DataContract`) stable and typed.
- ADRs 001–002 recorded; TASKS.md boxes all checked.

## 9. Open questions for review — RESOLVED (CEO Step 0, autoplan auto-decisions)

1. CLI framework: **resolved** — `typer`+`rich` (CEO d1, taste call: CLI DX matters for the CI-gate wedge; deps are small and mature).
2. PII flag removal severity: **resolved — BREAKING** (CEO d4: removal silently unmasks previously-tagged data; must never pass unnoticed).
3. Rename detection: **resolved — included** as heuristic WARNING at similarity ≥0.8, report-only, never auto-accepted (CEO d5).
4. Constraint model: **resolved — fixed field set** (enum/minLength/maxLength/pattern) under `extra="forbid"`; extensibility deferred to a versioned `constraints` schema revision (CEO d6).

<!-- autoplan-accepted:ceo -->
- Contract model: `DataContract{name, version, dataset, owner, columns[], format: TypeSystem}` and `ColumnSpec{name, type, nullable, required, pii, description?, constraints?}` with `extra="forbid"` pydantic v2 strict validation; YAML via `safe_load`; input size caps.
- Canonical type lattice over SQL/Parquet/JSON with per-system alias maps; unknown type names are lint errors, never silently coerced.
- Deterministic diff: SAFE/WARNING/BREAKING per-change classification + overall verdict; BREAKING={column removed, type narrowed, nullable→required, constraint tightened, required column added, type-family change, PII flag removed}; WARNING={suspected rename (similarity ≥0.8 → report only), PII flag added, required→nullable}; SAFE={nullable column added, description-only, constraint loosening, compatible widening}. Sorted by column path; no timestamps unless `--timestamps`.
- CLI: `schemabridge lint|diff|pii|check|init` via typer+rich (provisional d1); exit codes 0=safe,1=warning(unless --strict),2=breaking,3=usage; `--json` and `--format sarif` (provisional d2) output.
- PII heuristics: name/path rules + type gating; `--fail-on-pii` CI gate; `.schemabridge.yaml` config for severity overrides + custom patterns (provisional d3).
- OSS↔ee boundary: `src/schemabridge/` never imports `ee`; `_ee.py` guarded-import seam; pytest must pass with `ee/` deleted (CI job `rm -rf ee && pytest`); read-only defaults — no writes outside cwd without explicit opt-in flag.
- Moat instrumentation: `evals/` versioned golden corpus + PROVENANCE.md (self-authored/synthetic only); `benchmarks/` reproducible harness w/ tier tags; append-only hash-chained `audit.jsonl` (OSS writer, ee/ signing/rotation); STRIDE gates (untrusted-YAML fuzz, path traversal, secret redaction) in CI; moat_register.yaml updated only with reproducible evidence.
- Verification: golden-file test per diff rule; OSS-isolation test; CI matrix py3.12/3.13; ADR-001 (lattice+severity) and ADR-002 (ee seam); benchmark harness scaffolded in Phase D, not as day-5 afterthought.
- NOT in scope: live warehouse connections; hosted service; ML-based PII detection; Protobuf; SQL DDL / JSON Schema importers (TODOS); transitive diff (TODOS); rename auto-accept (rejected).
<!-- /autoplan-accepted:ceo -->

<!-- autoplan-accepted:dx -->
- ee license failure semantics: silent no-op only when no ee feature was requested; explicit ee invocation + failed license prints a stderr warning naming SCHEMABRIDGE_LICENSE_KEY and exits 3.
- Agent-ready error contract: every exit-3 message prints `path:line: rule: message (got X, expected one of Y); fix: <command>` to stderr; `--format json` mirrors each error in `errors[]`; config errors name the config path, license errors name the env var, cross-format diff errors print both format values; usage errors rejected before any work.
- CLI flag hygiene: `init --dialect sql|parquet|json` names the contract type system; `--format` stays exclusively the output-format flag; `--json` documented as shorthand for `--format json` on all commands.
- `pii --write` is atomic (write `<file>.tmp` then rename); mid-write failure leaves the original untouched and the error names the untouched path.
- Config override: `--config <path>` on every command or `SCHEMABRIDGE_CONFIG` env var overrides `.schemabridge.yaml` discovery for CI outside the repo root.
- Terminal behavior: `rich` honors `NO_COLOR` and non-TTY output; no color codes on stderr/stdout when not a terminal.
- Docs deliverables (Phase D): README quickstart proving TTHW <2 min (install → init → check → GitHub Actions YAML with real expected output); docs pages for exit-code matrix, SAFE/WARNING/BREAKING classification table as public trust contract, `.schemabridge.yaml` schema reference, nested path grammar.
- DX targets: TTHW Champion <2 min; magical moment = first `schemabridge check` classified table + CI exit code; diff severities non-overridable and documented as the determinism trust contract.
<!-- /autoplan-accepted:dx -->

<!-- autoplan-accepted:eng -->
- `paths.py` is the single authority for the nested path grammar (`parent.child`, `items[].field`, `values[].field`) — diff, lint, pii, report, SARIF all emit and parse through it.
- Severity model split: `Verdict`/`ChangeSeverity` {SAFE,WARNING,BREAKING} for diff; `LintSeverity` {WARNING,ERROR} for lint (ERROR contributes to verdict as BREAKING). One shared enum would let lint severities leak into the diff trust contract.
- contract_io uses ruamel.yaml: `typ="safe"` reads carry `.lc` marks feeding the `path:line` error contract; `typ="rt"` round-trip for `pii --write` preserves comments/formatting. PyYAML `safe_load` cannot satisfy the error contract.
- Input caps pinned: ≤5 MiB files, YAML depth ≤64, nodes ≤200k, alias expansions ≤10k; violations are exit-3 usage errors naming the cap.
- Rename heuristic pinned as `rename-v1` (Jaro-Winkler on normalized names, no third-party dep); `heuristic` version string emitted on each rename finding; golden pairs at 0.79/0.80/0.81 in evals/.
- Nested diff recurses per leaf path; a parent type-family change short-circuits the subtree into one BREAKING at the parent path.
- Lattice edge rules pinned in ADR-001: DECIMAL(p,s)→(p',s') SAFE iff p'≥p, s'≥s, p'-s'≥p-s; TIMESTAMP s→ms→ns widening SAFE, TIMESTAMP↔DATE BREAKING; VARCHAR(n)→STRING keeps maxLength as constraint.
- User regexes (constraints.pattern, pii_patterns) run under `regex` module 50 ms timeout → `pattern-timeout` WARNING; nested unbounded quantifiers rejected at config load.
- ee hook receives minimal payload `{contract name, version, verdict, counts by severity, sha256}` — never column paths or PII tags.
- audit.jsonl: config-file paths confined to the config's directory; only CLI `--audit` may name an external absolute path; O_APPEND + flock writes.
- Phase A rebaselined day 1–3 (~1 day for mark→path mapping).
<!-- /autoplan-accepted:eng -->
## Review record

<!-- autoplan-accepted:dx -->
- ee license failure semantics: silent no-op only when no ee feature was requested; explicit ee invocation + failed license prints a stderr warning naming SCHEMABRIDGE_LICENSE_KEY and exits 3.
- Agent-ready error contract: every exit-3 message prints `path:line: rule: message (got X, expected one of Y); fix: <command>` to stderr; `--format json` mirrors each error in `errors[]`; config errors name the config path, license errors name the env var, cross-format diff errors print both format values; usage errors rejected before any work.
- CLI flag hygiene: `init --dialect sql|parquet|json` names the contract type system; `--format` stays exclusively the output-format flag; `--json` documented as shorthand for `--format json` on all commands.
- `pii --write` is atomic (write `<file>.tmp` then rename); mid-write failure leaves the original untouched and the error names the untouched path.
- Config override: `--config <path>` on every command or `SCHEMABRIDGE_CONFIG` env var overrides `.schemabridge.yaml` discovery for CI outside the repo root.
- Terminal behavior: `rich` honors `NO_COLOR` and non-TTY output; no color codes on stderr/stdout when not a terminal.
- Docs deliverables (Phase D): README quickstart proving TTHW <2 min (install → init → check → GitHub Actions YAML with real expected output); docs pages for exit-code matrix, SAFE/WARNING/BREAKING classification table as public trust contract, `.schemabridge.yaml` schema reference, nested path grammar.
- DX targets: TTHW Champion <2 min; magical moment = first `schemabridge check` classified table + CI exit code; diff severities non-overridable and documented as the determinism trust contract.
<!-- /autoplan-accepted:dx -->
<!-- autoplan-baseline-edits:dx {"sourceSha256":"0f97937f7f5a61d3b15292533e217ee90959f3cd047c50cae9628b2308004b7d","replacements":[{"oldText":"  _ee.py             # optional ee/ hook: try/except ImportError, no-op without key","newText":"  _ee.py             # optional ee/ hook: try/except ImportError; silent no-op only when no ee feature was requested"},{"oldText":"`src/` never imports `ee` directly — only via `_ee.py` guarded import.","newText":"`src/` never imports `ee` directly — only via `_ee.py` guarded import. License failure semantics: silent no-op is permitted only when no ee feature was requested. When an ee feature is explicitly invoked (a flag or config key naming an ee capability) and the license check fails, `_ee.py` prints `schemabridge: ee feature <name> requires a valid SCHEMABRIDGE_LICENSE_KEY` to stderr and exits 3 — a paid feature silently not running is a failure signalled as success."},{"oldText":"never a silent fallback. (The `--json` flag named in CEO obligations is realized as `--format json`; `init --format json` emits `{created, format}`.) Rename threshold","newText":"never a silent fallback. `--json` is a documented shorthand alias for `--format json` on every command (kubectl/gh muscle memory); `--format` is the canonical flag and the only one that accepts `sarif`. Rename threshold"},{"oldText":"the only input-contract mutation the OSS CLI performs besides `init` scaffolding.","newText":"the only input-contract mutation the OSS CLI performs besides `init` scaffolding. `--write` is atomic (write to `<file>.tmp` then rename); a mid-write failure leaves the original untouched and the error names the untouched path."},{"oldText":"- `schemabridge init [path] --format sql|parquet|json` — writes a minimal valid contract skeleton (name, version `0.1.0`, dataset, owner, two example columns) that lints clean; refuses to overwrite an existing file without `--force`.","newText":"- `schemabridge init [path] --dialect sql|parquet|json` — writes a minimal valid contract skeleton (name, version `0.1.0`, dataset, owner, two example columns) that lints clean; refuses to overwrite an existing file without `--force`. (`--dialect` names the contract's type system; `--format` stays exclusively an output-format flag, so `init --format json` unambiguously means JSON output of `{created, dialect}`.)"},{"oldText":"the walk stops and defaults apply (never continues to filesystem root). `severity_overrides` remaps","newText":"the walk stops and defaults apply (never continues to filesystem root). `--config <path>` on every command (or `SCHEMABRIDGE_CONFIG` env var) overrides discovery — required for CI jobs running outside the repo root. `severity_overrides` remaps"},{"oldText":"ADR-002 (open-core hook seam), README quickstart.","newText":"ADR-002 (open-core hook seam), README quickstart (install → `init` → `check` → GitHub Actions YAML snippet, each step showing real expected output; TTHW proof: 3 commands, <2 min, no credentials or data source). Docs pages (README-linked or `docs/`): the exit-code matrix verbatim, the SAFE/WARNING/BREAKING classification table as the public trust contract (not just ADR-001), `.schemabridge.yaml` schema reference, and the nested path grammar (`parent.child`, `items[].field`, `values[].field`) — each with a copy-paste example."},{"oldText":"- Determinism: diff output sorted; no timestamps in reports unless `--timestamps` flag.","newText":"- Determinism: diff output sorted; no timestamps in reports unless `--timestamps` flag.\n- Agent-ready error contract (all commands): every exit-3 message prints `path:line: rule: message (got <actual>, expected <valid set>); fix: <command or correction>` to stderr; `--format json` mirrors each error in `errors[]` with the same fields. Config errors name the config file path; license errors name `SCHEMABRIDGE_LICENSE_KEY`; cross-format diff errors print both `format` values. Usage/validation errors are rejected before any work (exit 3 highest precedence — never a partial result).\n- Terminal behavior: `rich` honors `NO_COLOR` and non-TTY output automatically (plain text in CI logs); no color codes ever reach stderr/stdout when not attached to a terminal."}]} -->

Phase 2 skipped — no UI scope detected (CLI/library product).

<!-- autoplan-baseline-edits:ceo {"sourceSha256":"406b22fc6213f810e2d6df3e06cbd8efb9ac3a2bb601735fa2b38886183d8dfd","replacements":[{"oldText":"add `pyyaml`, `typer` (or argparse — eng review decides), `pytest` dev extra, `py.typed` marker.","newText":"`requires-python = \">=3.12\"`, add `pyyaml`, `typer` + `rich` (CEO decision d1), `pytest` dev extra, `py.typed` marker."},{"oldText":"  lint.py            # contract lint rules -> LintFinding(severity, rule, path, message)\n  diff.py            # diff_contracts(old, new) -> DiffReport; SAFE/WARNING/BREAKING\n  pii.py             # name/path/type heuristics -> PiiTag on columns\n  report.py          # human table + JSON output for lint/diff results\n  cli.py             # schemabridge lint|diff|pii subcommands, exit codes","newText":"  lint.py            # contract lint rules -> LintFinding(severity, rule, path, message)\n  diff.py            # diff_contracts(old, new) -> DiffReport; SAFE/WARNING/BREAKING\n  pii.py             # name/path/type heuristics -> PiiTag on columns\n  config.py          # .schemabridge.yaml discovery (cwd walk-up) + severity overrides + custom PII patterns\n  report.py          # human table + JSON + SARIF output for lint/diff/check results\n  cli.py             # schemabridge lint|diff|pii|check|init subcommands, exit codes"},{"oldText":"- `ColumnSpec{name, type: str, nullable: bool, required: bool, pii: bool|PiiCategory, description?, constraints? (enum values, min/max length, pattern)}`","newText":"- `ColumnSpec{name, type: str, nullable: bool, required: bool, pii: bool|PiiCategory, description?, constraints? (enum values, min/max length, pattern)}`\n- Field semantics: `nullable` = the column's value may be null; `required` = the column must be present in producer output. All four combinations are legal; diff classification keys off each field's own transition."},{"oldText":"- BREAKING: column removed; type narrowed (STRING→INT); nullable→required; constraint tightened (enum shrink, maxLength↓, pattern added); required column added; type system family change (numeric→string).\n- WARNING: required→nullable on producer-optional basis?, column renamed-with-high-similarity heuristic (report, not auto-accept), description-only changes? (SAFE), PII flag added (WARNING — downstream must act), PII flag removed (BREAKING? — decide: removal can silently unmask → BREAKING, flagged for eng review).\n- SAFE: nullable→required relaxed? no — see above; column added nullable; description/comment changes; constraint loosening; compatible widening (INT32→INT64, DECIMAL precision↑, VARCHAR→STRING).\n- Report: per-change `{path, kind, severity, before, after, reason}` + `verdict: SAFE|WARNING|BREAKING` + deterministic ordering (sorted by column path) + `--json`, `--exit-code` semantics: 0 safe, 1 warning (unless `--strict`), 2 breaking, 3 usage/parse errors.","newText":"- BREAKING: column removed; type narrowed (STRING→INT); nullable true→false (producers emitting nulls break); required false→true (consumers must now supply the column); constraint tightened (enum shrink, maxLength↓, pattern added); type system family change (numeric→string); PII flag removed (silent unmasking of previously-tagged data must never pass unnoticed).\n- WARNING: required true→false (contract weakening — producers may drop a field consumers may read); column rename candidate — a removed+added pair at similarity ≥0.8 emits an additional rename WARNING, never suppressing the underlying remove(BREAKING)+add(SAFE) findings; PII flag added or PII category changed (e.g. ssn→email — downstream must act).\n- SAFE: column added nullable; description/comment changes; constraint loosening; compatible widening (INT32→INT64, DECIMAL precision↑, VARCHAR→STRING).\n- Cross-format: `diff` requires both contracts to share the same top-level `format` type system; mismatched formats are a usage error (exit 3), not a diff.\n- Report: per-change `{path, kind, severity, before, after, reason, overridden?, policy?}` + `verdict: SAFE|WARNING|BREAKING` + deterministic ordering (sorted by column path). Nested path grammar: `parent.child` for struct fields, `items[].field` for array element fields, `values[].field` for map values.\n- Version semantics: diff compares structure only; `version` field mismatch is reported as an informational note, never affects verdict. `--require-version-bump` (opt-in) fails the gate with exit 2 — a verdict-level policy failure shares the BREAKING code because both must fail CI; JSON output marks it `\"policy\": true` so CI can distinguish it from a schema break.\n- Exit-code matrix (all commands): `3` usage/parse/config errors (highest precedence) → `2` BREAKING → `1` WARNING → `0` SAFE. `--strict` remaps WARNING(1)→2. `--fail-on-pii` treats PII findings as BREAKING→2.\n- PII exit semantics: `pii` findings are informational — exit 0 by default; `--fail-on-pii` exits 2. Inside `check`, PII findings contribute WARNING (exit 1); `--fail-on-pii` promotes them to exit 2.\n- Output: `--format {text,json,sarif}` on `lint|diff|check` (SARIF = standard SARIF 2.1.0 for GitHub/Azure ingestion); `pii` and `init` support `{text,json}` only — `--format sarif` there is a usage error (exit 3), never a silent fallback. (The `--json` flag named in CEO obligations is realized as `--format json`; `init --format json` emits `{created, format}`.) Rename threshold is pinned by golden pairs at similarity 0.79 (no rename), 0.80, and 0.81 (rename) in the `evals/` corpus."},{"oldText":"- CLI: `schemabridge pii contract.yaml` annotates/prints columns; `--fail-on-pii` for CI gates.","newText":"- CLI: `schemabridge pii contract.yaml` prints column PII tags and exits 0 (findings are informational); `--fail-on-pii` exits 2 when any finding exists. `severity_overrides` never change this — they affect the severity label shown in reports and inside `check`, not standalone `pii` exit behavior. `--write` annotates the file in place — explicit opt-in, the only input-contract mutation the OSS CLI performs besides `init` scaffolding.\n\n### 5.4 Composite command, lint defaults & config\n- `schemabridge check contract.yaml [--baseline old.yaml]` — lint + PII always; adds diff when `--baseline` is given. Single verdict + merged exit code per the matrix above; PII findings contribute WARNING→1 unless `--fail-on-pii` →2. Accepts the same `--format`, `--strict`, and `--audit` flags as the individual commands.\n- `schemabridge init [path] --format sql|parquet|json` — writes a minimal valid contract skeleton (name, version `0.1.0`, dataset, owner, two example columns) that lints clean; refuses to overwrite an existing file without `--force`.\n- Lint default severities (before overrides): duplicate column, unknown type name, missing required contract field → BREAKING-class findings; constraint sanity (uncompilable pattern, empty enum, minLength>maxLength) → WARNING.\n- `.schemabridge.yaml` — discovered by walking up from cwd to the first directory containing `.git` or `pyproject.toml`; if no config file is found there, the walk stops and defaults apply (never continues to filesystem root). `severity_overrides` remaps lint-rule and PII-pattern severities between WARNING and BREAKING — diff change-kind severities are never overridable (the classification table is the determinism trust contract). Any downgrade is marked `overridden: true` on the finding in every report; `--strict` still forces WARNING→exit 2. `pii_patterns` adds custom PII regexes. `audit: <path>` enables the hash-chained audit log (see Phase E).\n- Provisional descope gates: if SARIF output fails SARIF 2.1.0 schema validation in Phase D2 tests, ship `--format {text,json}` only (d2 cut); if `severity_overrides` can't be kept deterministic in Phase D2, ship `pii_patterns` only and defer overrides (d3 cut)."},{"oldText":"- **Phase D (day 4–5):** `_ee.py` hook + OSS-isolation test (`rm -rf ee` simulation), CI matrix, ADR-001 (type lattice + severity model), ADR-002 (open-core hook seam), README quickstart.","newText":"- **Phase D (day 4–6):** `_ee.py` hook + OSS-isolation test (`rm -rf ee` simulation), CI matrix, ADR-001 (type lattice + severity model), ADR-002 (open-core hook seam), README quickstart.\n- **Phase D2 (day 6–8, CEO-accepted expansions, sequential after D):** `config.py` + `.schemabridge.yaml` overrides (~3 files incl. tests); `check` composite command + `init` scaffold (~1 day each incl. tests); SARIF output in report.py (~2 files). Timeline rebaseline: expansions add ~3 days on top of day 1–6 core."},{"oldText":"- **Phase E (moat instrumentation, day 5+):**","newText":"- **Phase E (moat instrumentation, day 8+):**"},{"oldText":"- **Phase F (M3 moat milestone):** embedded CI contract check (publishable GitHub Action), cross-org feed scorecard format v0, 3 design-partner onboarding docs, replication-challenge writeup (what a competitor + frontier agents could clone in 24h/1w/3mo).","newText":"- **Phase F (M3 moat milestone):** embedded CI contract check (publishable GitHub Action), cross-org feed scorecard format v0, 3 design-partner onboarding docs, replication-challenge writeup (what a competitor + frontier agents could clone in 24h/1w/3mo).\n- **Phase E–F scheduling:** milestone-gated, not day-bound — the day ranges above are indicative planning windows, not deadlines."},{"oldText":"  - Append-only audit log: hash-chained `audit.jsonl` writer for diff verdicts + ee/ mutations (process-power moat; OSS gets the writer, ee/ gets signing/rotation).","newText":"  - Append-only audit log: hash-chained `audit.jsonl` writer for diff verdicts + ee/ mutations (process-power moat; OSS gets the writer, ee/ gets signing/rotation). Opt-in only: `--audit <path>` or `audit: <path>` in `.schemabridge.yaml`; nothing is written by default, preserving the read-only guarantee."},{"oldText":"- `schemabridge diff old.yaml new.yaml` produces correct SAFE/WARNING/BREAKING on the golden corpus; exit codes verified in tests.\n- `pytest` green with and without `ee/`; `pip install -e .` gives working `schemabridge` CLI on 3.12/3.13.\n- Public API (`from schemabridge import diff_contracts, DataContract`) stable and typed.\n- ADRs 001–002 recorded; TASKS.md boxes all checked.","newText":"- `schemabridge diff old.yaml new.yaml` produces correct SAFE/WARNING/BREAKING on the golden corpus; exit codes verified in tests.\n- `schemabridge check` merges lint/PII/diff verdicts with the documented exit-code precedence; `schemabridge init` scaffold lints clean; `--format sarif` output validates against the SARIF 2.1.0 schema on lint/diff/check.\n- `.schemabridge.yaml` severity overrides apply to lint/PII findings only, `overridden: true` downgrades visible in reports; override + `--strict` interaction tested; diff severities proven non-overridable.\n- `benchmarks/` harness runs green and STRIDE invariant tests pass in CI (moat-gate evidence for §6a).\n- `pytest` green with and without `ee/`; `pip install -e .` gives working `schemabridge` CLI on 3.12/3.13.\n- Public API (`from schemabridge import diff_contracts, DataContract`) stable and typed.\n- ADRs 001–002 recorded; TASKS.md boxes all checked."},{"oldText":"## 9. Open questions for review\n\n1. CLI framework: `typer`+`rich` vs stdlib `argparse`+`rich`-free (dependency minimalism vs DX).\n2. PII flag removal severity: BREAKING vs WARNING.\n3. Rename detection: include heuristic WARNING, or out of scope for v1 determinism?\n4. Constraint model: fixed field set (enum/minLength/maxLength/pattern) vs open `dict` (extensibility vs forbid-strictness).","newText":"## 9. Open questions for review — RESOLVED (CEO Step 0, autoplan auto-decisions)\n\n1. CLI framework: **resolved** — `typer`+`rich` (CEO d1, taste call: CLI DX matters for the CI-gate wedge; deps are small and mature).\n2. PII flag removal severity: **resolved — BREAKING** (CEO d4: removal silently unmasks previously-tagged data; must never pass unnoticed).\n3. Rename detection: **resolved — included** as heuristic WARNING at similarity ≥0.8, report-only, never auto-accepted (CEO d5).\n4. Constraint model: **resolved — fixed field set** (enum/minLength/maxLength/pattern) under `extra=\"forbid\"`; extensibility deferred to a versioned `constraints` schema revision (CEO d6)."}]} -->



### CEO Step 0 — Mode & Landscape

Mode: SELECTIVE EXPANSION (autoplan-forced). Review depth: implementation-ready (plan targets a concrete build; Sections 1–10 reviewed, 11 SKIPPED — no UI scope).

**Plain-prose thesis:** Schema drift and silent PII ingestion break data pipelines and create compliance exposure, and today there is no offline, deterministic gate that catches either before merge. The core mechanism is a single canonical type lattice over SQL/Parquet/JSON contracts plus a deterministic change-classification table that yields SAFE/WARNING/BREAKING verdicts with CI exit codes, and a heuristic PII tagger sharing the same contract model. New moving parts: contract model, type lattice, diff engine, lint rules, PII heuristics, report formatter, CLI, ee hook seam, evals corpus, benchmark harness, audit log — all inside one package, no service. Nothing existing must be deleted; `ee/license_check` is absorbed behind a guarded `_ee.py` seam.

**Taste calibration.**
- Reference patterns: `buf breaking` (severity model + deterministic output + exit codes — the contract-gate archetype); `datacontract-cli` consumer/producer perspective classification; golden-file corpus conventions (one fixture pair per rule).
- Anti-patterns: LLM-wrapped diff judgment (non-deterministic → destroys CI-gate trust, the core moat); piicatcher/OpenMetadata's live-connection requirement (couples gating to infrastructure; schemabridge stays offline-first).

**Landscape check (2026):** [L1] tried-and-true = Confluent/buf-style compatibility rules (backward/forward/full, transitive), Spectral/Redocly API linting, column-name-regex PII tagging (piicatcher, OpenMetadata auto-classification). [L2] search findings: `datacontract-cli` ships `lint` + `breaking`/`changelog` with perspective+severity+JSON — **but `breaking`/`changelog` are deprecated upstream** and the project notes removal in a future version; `contractdiff` covers API contracts (OpenAPI/JSON Schema/AsyncAPI/MCP), not data-contract evolution across SQL/Parquet/JSON; piicatcher is **archived**; OpenMetadata PII tagging is server-side and sample-data-based. [L3] gap: no OSS tool combines multi-format data-contract diffing, fully deterministic offline execution, and pre-ingestion PII tagging in one CI gate. **Eureka → positioning:** SchemaBridge fills the void datacontract-cli is vacating, adds PII gating none of the diff tools have, and stays zero-network/deterministic — the moat's process-power and brand-trust claims rest on exactly this. (Logged as differentiation evidence for 0G.)

### 0A. Premise Challenge

| premise | claim | file:line receipt | verdict |
|---------|-------|-------------------|---------|
| P1 | Schema drift breaks pipelines; a pre-merge contract gate solves the pain directly (not a proxy) | PROJECT_SPEC.md (goal statement); docs/plans §1 | pass — direct mechanism |
| P2 | YAML data contracts are an adopted authoring format worth targeting first | plan §1/§5.1; ODCS spec exists (datacontract.com) | pass w/ risk — ODCS exists but YAML-contract adoption is nascent; adoption friction is real → mitigated by deferred DDL/JSON-Schema importers (TODOS) |
| P3 | Deterministic name/path heuristics suffice for PII tagging at this milestone | plan §5.3; incumbent approach (piicatcher/OpenMetadata column-name scanner) is identical | pass |
| P4 | ee/ open-core boundary should be kept | PROJECT_SPEC.md; ee/license_check.py; prior learning `keeps-ee-boundary-for-internal-tools` (user-stated, 9/10) | pass — user-stated preference |
| P5 | Determinism (sorted output, no timestamps, no LLM, no network) is achievable and is the moat | plan §5.2, §7; docs/MOAT.md | pass — all listed mechanisms are deterministic |
| P6 | Live warehouse connections excluded | plan §2 non-goals | pass |
| P7 | OSS tests must pass with ee/ deleted | AGENTS.md; plan §3/§6 Phase D | pass — enforced by CI isolation job |

Do-nothing cost: production data incidents from unreviewed schema drift; undetected PII reaching the warehouse → compliance exposure; manual review that scales with column count, not risk.

unverified=0. No clearly-wrong premises → no User Challenges from 0A. (P2's adoption risk is noted, not challenged — deferral of importers is the mitigation, already planned.)

### 0B. Existing Code Leverage

Repo state: `src/schemabridge/__init__.py` (`health()` only), `ee/license_check.py` (`is_enterprise_enabled()`), one trivial test, pyproject scaffold, CI workflow (broken: runs pytest before editable install), `docs/adr/` empty, `docs/{MOAT,THREAT_MODEL}`, `docs/strategy/moat_register.yaml`, `docs/{roadmap,evaluation,research}` docs. ~Everything is new build; leverage = `is_enterprise_enabled()` behind `_ee.py`, pyproject metadata, docs as requirements. No rebuild-versus-refactor conflict — nothing to refactor. REALITY: already-done = pass (no origin remote; no prior landed implementation of diff/lint/pii).

### 0C. Dream State Mapping

```
CURRENT STATE                    THIS PLAN                       12-MONTH IDEAL
scaffold (health(), stub ee)  -> typed contracts + deterministic  -> the standard pre-merge contract
  + specs/docs/moat register     diff + PII gate + moat              gate for data (buf-for-data +
                                 instrumentation (evals,            PII), multi-format inputs
                                 benchmarks, audit log)              (DDL/JSON Schema/Proto),
                                                                    transitive chains, registry
                                                                    sync, hosted ee service,
                                                                    design partners + replication
                                                                    evidence (M4+)
```
Delta: this plan reaches M3 evidence for 2 of 3 moats and M2 for the third; it does not reach transitive checks, non-YAML inputs, hosted service, or commercial validation — all correctly deferred, none secretly load-bearing for the milestone.

### 0D. Approach decisions (autoplan auto-decisions)

Open questions from plan §9 — decided per override rules (P1 completeness; ties → simplest; close calls → TASTE):

| D | Row | Decision | Rule | Ledger |
|---|-----|----------|------|--------|
| D1 | CLI framework | **typer + rich** | P1 (DX is the product surface for a dev CLI; ecosystem standard); provisional — flagged TASTE `d1` because stdlib argparse (zero-dep) is a defensible close alternative | approved (provisional) |
| D2 | PII flag removal severity | **BREAKING** | P1: silently unmasking a PII column is a compliance regression; conservative severity preserves brand_trust moat | approved |
| D3 | Rename detection | **Include similarity-heuristic WARNING** | P1: renames are the dominant false-breaking class; deterministic similarity preserves determinism | approved |
| D4 | Constraint model | **Fixed typed fields** (enum/minLength/maxLength/pattern), `extra="forbid"` | P3/P5: open dict defeats strict validation and makes diff rows un-auditable; extend via typed fields later | approved |

### 0F/0G. Cherry-pick ceremony (auto-decided)

Delight scan (≥5 adjacent 30-min wins): `schemabridge init` scaffold; lint fix-suggestion text; colored diff summary table; `--explain <rule>`; typer shell completions (free); `--samples` note already deferred.

| # | Proposal | Effort | Disposition | Rationale |
|---|----------|--------|-------------|-----------|
| C1 | `schemabridge check` composite (lint+diff+pii, one CI call) | S | **ACCEPTED** | in blast radius, <1d CC, directly serves CI-gate moat (P2) |
| C2 | `schemabridge init` contract scaffold | S | **ACCEPTED** | <1d CC; removes authoring friction (P2 risk on P2-adoption) |
| C3 | SARIF output formatter (`--format sarif`) for GH code scanning | M | **ACCEPTED (provisional)** | ~2 files + tests; new output contract → borderline → **TASTE `d2`** |
| C4 | `.schemabridge.yaml` config (severity overrides, custom PII patterns) | M | **ACCEPTED (provisional)** | ~3 files; classic gate-adoption blocker → borderline → **TASTE `d3`** |
| C5 | SQL DDL importer (`contract create --from-sql`) | M–L | **DEFERRED → TODOS.md** | outside blast radius; mitigates P2 adoption risk later |
| C6 | JSON Schema importer | M | **DEFERRED → TODOS.md** | same reasoning as C5 |
| C7 | Transitive diff (version-chain compatibility) | L | **DEFERRED → TODOS.md** | needs registry history semantics; post-M3 |
| C8 | Rename auto-accept as SAFE | — | **SKIPPED** | breaks determinism's trust contract; keep WARNING |
| C9 | Live warehouse introspection | XL | **SKIPPED** | explicit non-goal; kills offline determinism |
| C10 | Protobuf contract format | L | **DEFERRED → TODOS.md** | plan already names post-M3 |
| C11 | ee/ hosted clearinghouse | XL | **SKIPPED** | non-goal this milestone |

Accepted additions govern remaining sections; both provisional items still function without Phase-4 confirmation (fallbacks: text-only output; defaults-only config).

HOLD checks (required by SELECTIVE): (1) complexity — ~11 new modules inside one package, no new services; the module list maps 1:1 to the three product features + moat instrumentation, justified. (2) Minimum changes — plan is already the minimal set for the stated M3 goal; nothing deferrable without losing a moat gate. (3) Invariants — ee-boundary, OSS-isolation tests, strict validation, read-only defaults, deterministic output: all preserved by the accepted additions (none touches them).

### 0I. Temporal Interrogation

```
HOUR 1 (foundations):   Needs: canonical lattice + aliases per system, DataContract/
                        ColumnSpec pydantic model, example contracts, strict YAML loader.
HOUR 2-3 (core logic):  Ambiguities: rename similarity threshold (start: normalized
                        Levenshtein ≥0.8 → WARNING); PII removal=BREAKING semantics;
                        constraint-tightening table coverage; nested STRUCT paths
                        (dot-path addressing).
HOUR 4-5 (integration): Surprises: pyproject script entry + py.typed; ee/ absent
                        package import path; CI editable-install ordering; YAML
                        safe_load vs pydantic strictness; int32→int64 lattice mapping
                        across three systems' alias sets.
HOUR 6+ (polish/tests): They'll wish for: golden corpus per rule from day 1 (already
                        planned); fuzz corpus for untrusted YAML; audit.jsonl hash-chain
                        test; OSS-isolation CI job; benchmark harness skeleton early
                        (not day-5 afterthought — moved to Phase D).
```
Feasibility blockers: none. Pending implementation choices: rename threshold (owner: eng review to confirm 0.8 default); SARIF schema version pin; config precedence rules — all auto-decided provisionally, fine-grained for eng phase.

<!-- autoplan-accepted:ceo -->
- Contract model: `DataContract{name, version, dataset, owner, columns[], format: TypeSystem}` and `ColumnSpec{name, type, nullable, required, pii, description?, constraints?}` with `extra="forbid"` pydantic v2 strict validation; YAML via `safe_load`; input size caps.
- Canonical type lattice over SQL/Parquet/JSON with per-system alias maps; unknown type names are lint errors, never silently coerced.
- Deterministic diff: SAFE/WARNING/BREAKING per-change classification + overall verdict; BREAKING={column removed, type narrowed, nullable→required, constraint tightened, required column added, type-family change, PII flag removed}; WARNING={suspected rename (similarity ≥0.8 → report only), PII flag added, required→nullable}; SAFE={nullable column added, description-only, constraint loosening, compatible widening}. Sorted by column path; no timestamps unless `--timestamps`.
- CLI: `schemabridge lint|diff|pii|check|init` via typer+rich (provisional d1); exit codes 0=safe,1=warning(unless --strict),2=breaking,3=usage; `--json` and `--format sarif` (provisional d2) output.
- PII heuristics: name/path rules + type gating; `--fail-on-pii` CI gate; `.schemabridge.yaml` config for severity overrides + custom patterns (provisional d3).
- OSS↔ee boundary: `src/schemabridge/` never imports `ee`; `_ee.py` guarded-import seam; pytest must pass with `ee/` deleted (CI job `rm -rf ee && pytest`); read-only defaults — no writes outside cwd without explicit opt-in flag.
- Moat instrumentation: `evals/` versioned golden corpus + PROVENANCE.md (self-authored/synthetic only); `benchmarks/` reproducible harness w/ tier tags; append-only hash-chained `audit.jsonl` (OSS writer, ee/ signing/rotation); STRIDE gates (untrusted-YAML fuzz, path traversal, secret redaction) in CI; moat_register.yaml updated only with reproducible evidence.
- Verification: golden-file test per diff rule; OSS-isolation test; CI matrix py3.12/3.13; ADR-001 (lattice+severity) and ADR-002 (ee seam); benchmark harness scaffolded in Phase D, not as day-5 afterthought.
- NOT in scope: live warehouse connections; hosted service; ML-based PII detection; Protobuf; SQL DDL / JSON Schema importers (TODOS); transitive diff (TODOS); rename auto-accept (rejected).
<!-- /autoplan-accepted:ceo -->


REALITY: premise-table pass — all plan existence claims verified: src has health() only (Documents/antigravity/schemabridge/src/schemabridge/__init__.py:1), ee has license stub only (Documents/antigravity/schemabridge/ee/license_check.py:1), pyproject lacks scripts (Documents/antigravity/schemabridge/pyproject.toml:1)
REALITY: already-done pass — greenfield: no .git in schemabridge/, nothing built (Documents/antigravity/schemabridge/src/schemabridge/__init__.py:1)
REALITY: surface-check pass — `schemabridge` CLI does not exist yet; pyproject has no [project.scripts] (Documents/antigravity/schemabridge/pyproject.toml:1)
REALITY: binding-decisions pass — no schemabridge-scoped entries in the decisions store (Documents/antigravity/schemabridge/docs/plans/2026-12-11-full-build-plan.md:1)
REALITY: numbers pass — all day ranges [estimated]; no cited baselines to re-measure (Documents/antigravity/schemabridge/docs/plans/2026-12-11-full-build-plan.md:84)
REALITY: deferred-asks pass — no linked issue; deferrals are internal TODOS (Documents/antigravity/schemabridge/TODOS.md:1)
REALITY: pr-count pass — default 1 PR per wave; phases A-F are sequential waves (Documents/antigravity/schemabridge/docs/plans/2026-12-11-full-build-plan.md:84)

### DX Step 0 — Mode & Landscape

Mode: DX POLISH (autoplan-forced). DX scope: CLI + Library/SDK (33 term matches at intake).

**Developer persona (P6 auto-decision).** Platform/data engineer at a growth-stage company who has been asked to add a schema gate to a GitHub Actions pipeline. Lives in a terminal and CI YAML; evaluates a new tool in one sitting; abandons if first useful output takes >10 minutes or if it demands a data-source connection. Values `buf breaking`-style determinism; allergic to tools that silently no-op.

**Competitive benchmark (WebSearch).** dbt tests ~5 min (requires existing dbt project); Soda Core ~10 min (requires a data-source connection); Great Expectations ~20–60 min (framework-heavy, connection-first); Aegis ~3 min. SchemaBridge `pip install` → `init` → `check` is 3 commands, file-local, no credentials, no data source → TTHW target: **Champion (<2 min)** — feasible because the wedge is entirely file-local. Aside unavailable (`NEEDS_ASIDE: macos`); benchmark done via WebSearch fallback.

**Magical moment (P5 lowest-effort).** The first `schemabridge check` printing the classified SAFE/WARNING/BREAKING table with the CI-ready exit code — "it just told me my migration breaks consumers" in one command, zero contract boilerplate (init provides the scaffold). This is the moment the tool earns a place in the pipeline.

**DX step-0 auto-decisions (override rules):** `init --dialect` over `--format`/`--type` (keeps `--format` exclusively for output; avoids type-system-vs-output-format collision); `--json` kept as documented shorthand for `--format json` (kubectl/gh muscle memory — costs nothing, kills a spec drift); `--config` flag + `SCHEMABRIDGE_CONFIG` env var added for CI override; diff severities stay non-overridable (the classification table is the trust contract — documented loudly, per native reviewer's callout).

**Native DX review — findings → resolutions applied:**
- Critical CAP4 (ee silent no-op = failure as success): resolved — explicit ee invocation + failed license now warns on stderr and exits 3.
- High CAP6 (no error-payload contract): resolved — `path:line: rule: message (got X, expected Y); fix: <cmd>` contract added; JSON mirrors in `errors[]`; precedence stated.
- Mediums resolved: `init --dialect`; `--json` alias; docs-page list pinned in Phase D (exit matrix, classification table, config reference, path grammar); `pii --write` atomic rename; `--config`/`SCHEMABRIDGE_CONFIG` for CI.
- Low resolved: `NO_COLOR`/non-TTY behavior stated (rich auto).
- Positives kept: `init` scaffolding, `check` composite, exit-code matrix, non-overridable diff severities, secret-redaction STRIDE test.

**DX implementation tasks (markdown):**

| # | Task | Priority |
|---|------|----------|
| dx1 | `_ee.py`: explicit-invocation license warning → stderr + exit 3 | critical |
| dx2 | Error-payload contract: `path:line: rule: msg (got X, expected Y); fix:` on stderr, `errors[]` in JSON | high |
| dx3 | `init --dialect` flag; keep `--format` output-only; `--json` alias on all commands | medium |
| dx4 | `pii --write` atomic write-then-rename | medium |
| dx5 | `--config`/`SCHEMABRIDGE_CONFIG` override on all commands | medium |
| dx6 | Docs pages: exit-code matrix, classification table, config reference, path grammar | medium |

**GSTACK REVIEW REPORT (DX):**
- Checks run: methodology read-in-full; snapshot bound (33 DX matches → dxRequired); Step 0 (persona P6, mode override DX POLISH, WebSearch benchmark, magical moment P5); native DX subagent (completed); outside voice Claude Code (unavailable — 540000ms timeout, recorded); findings processed into plan amendments; Step 0 record written.
- Initial DX score (native review): 6/10; findings resolved → target ≥8 pending live verification.
- Outside review: unavailable. Native subagent: completed. Consensus: N/A (voice coverage missing).

### Eng Step 0 — Mode & Reality Rows

Mode: FULL_REVIEW (greenfield build; no existing implementation to protect).

**Complexity:** medium — ~12 modules, 3 type-system adapters, deterministic diff engine, CLI, ee seam. Not a trivial CRUD wrapper, but no distributed/stateful runtime either.

**Reality rows:**
- premise-table: plan's "what exists" claims verified — `src/schemabridge/__init__.py` = `health()` only; `ee/` = LICENSE + `license_check.py`; `tests/test_oss_core.py` = health smoke; `pyproject.toml` lacks `[build-system]`/`[project.scripts]` (plan covers in §3). unverified=0.
- already-done: no git history in `schemabridge/` (no `.git`); nothing built yet — confirmed by direct listing, not git log.
- surface-check: `schemabridge` CLI does not exist yet (greenfield); `pip install -e .` currently yields no console script — plan §3 fixes.
- binding-decisions: no schemabridge-scoped entries in the decisions store (all entries belong to other projects); plan has no Binding decisions section.
- numbers: all day ranges `[estimated]`; no cited baselines to re-measure.
- deferred-asks: none — no linked issue; deferrals are internal (TODOS).
- pr-count: default 1 PR per wave; phases A–F are sequential waves.

**Consensus table:**
| Voice | Status | Verdict |
|-------|--------|---------|
| Native eng subagent | completed | Approve with required amendments (2 HIGH, 1 MEDIUM, 6 lower) |
| Outside (Claude Code, 300s) | unavailable — timed out (3rd consecutive phase timeout) | — |
| Consensus | N/A (voice coverage missing) | — |

**Outside-voice diagnosis:** `gstack-claude-code` returned `{"status":"unavailable","error":{"code":"timeout","message":"Claude Code timed out after 300000ms"}}` — same provider failure mode as CEO (300s) and DX (540s). Native fallback retained per outcome routing.


REALITY: premise-table pass — verified directly: src/schemabridge/__init__.py=health() only, ee/=license_check.py, tests=health smoke, pyproject lacks [build-system]/[project.scripts] (Documents/antigravity/schemabridge/src/schemabridge/__init__.py:1, Documents/antigravity/schemabridge/pyproject.toml:1); unverified=0
REALITY: already-done pass — greenfield, no git history in schemabridge/; confirmed by direct listing (Documents/antigravity/schemabridge/src/schemabridge/__init__.py:1)
REALITY: surface-check pass — schemabridge CLI absent (expected, greenfield); pip install -e . yields no console script until plan §3 lands (Documents/antigravity/schemabridge/pyproject.toml:1)
REALITY: binding-decisions pass — no schemabridge-scoped entries; plan has no Binding decisions section (Documents/antigravity/schemabridge/docs/plans/2026-12-11-full-build-plan.md:1)
REALITY: numbers pass — all day ranges [estimated]; no cited baselines (Documents/antigravity/schemabridge/docs/plans/2026-12-11-full-build-plan.md:101)
REALITY: deferred-asks pass — none; no linked issue (Documents/antigravity/schemabridge/TODOS.md:1)
REALITY: pr-count pass — 1 PR/wave default; phases A-F sequential (Documents/antigravity/schemabridge/docs/plans/2026-12-11-full-build-plan.md:101)

### Section 1 — Architecture

```
                    ┌──────────────┐
                    │  cli.py       │ typer; exit-code matrix owner
                    └──────┬───────┘
        ┌──────────────────┼──────────────────┐
        ▼                  ▼                  ▼
   contract_io.py      lint.py            config.py
   (ruamel safe+rt,    (LintSeverity)      (walk-up, overrides,
    .lc marks, caps)                        regex validation)
        │                  │
        ▼                  │
   models.py (pydantic)    │
   types.py (lattice)      │
   paths.py (grammar ◄─────┼── single path authority
        │                  │
        ▼                  │
   diff.py ────────────────┘   pii.py (heuristics, type-gated)
   (per-leaf recursion,
    rename-v1, Verdict)            │
        └──────────┬───────────────┘
                   ▼
              report.py (text|json|sarif)
                   │
                   ▼
              _ee.py ──► ee/hooks.py (minimal payload only)
```

Findings → resolutions: (1.1) path grammar had three implicit owners → `paths.py` extracted as sole authority; (1.2) `pii --write` would destroy formatting/comments → ruamel `typ="rt"` round-trip; (1.3) lint/diff shared `Severity` enum conflated contracts → `Verdict`/`ChangeSeverity` vs `LintSeverity` split; ee hook received full report incl. column paths → minimal payload `{name, version, verdict, counts, sha256}`.

### Section 2 — Code quality

Findings → resolutions: (2.1 HIGH) `path:line` contract impossible with plain PyYAML `safe_load` → ruamel `typ="safe"` reads carry `.lc` line/col marks; ~1 day of Phase A is the mark→path mapping (timeline rebaselined to day 1–3). (2.2 MEDIUM) alias-bomb/depth DoS → pinned caps: ≤5 MiB, depth ≤64, nodes ≤200k, alias expansions ≤10k, exit-3 naming the cap. (2.3 HIGH) "similarity ≥0.8" named no algorithm → `rename-v1` = Jaro-Winkler over normalized names, version string emitted on findings; golden pairs pin 0.79/0.80/0.81. ReDoS on user regexes → `regex` module 50 ms timeout + load-time nested-quantifier rejection.

### Section 3 — Test review

```
tests/
  test_contract_io.py   bad YAML, caps, mark→path mapping, rt round-trip
  test_models_types.py  lattice edge rules (DECIMAL p/s, TIMESTAMP, family)
  test_paths.py         grammar emit+parse round-trip for all 3 forms
  test_diff_golden.py   one YAML pair per classification rule + rename pins
  test_diff_nested.py   per-leaf paths, parent short-circuit
  test_lint.py          every rule + severity + override interplay
  test_pii.py           heuristics, type gating, --fail-on-pii, --write atomic
  test_config.py        walk-up, stop rule, --config/env, override determinism
  test_cli_e2e.py       exit-code matrix per command, --strict, --format
  test_sarif.py         SARIF 2.1.0 schema validation (descope gate d2)
  test_ee_boundary.py   rm -rf ee simulation; license-failure exit-3; payload shape
  test_audit.py         hash chain, opt-in, path confinement, concurrent append
  test_stride.py        YAML fuzz corpus, path traversal, secret redaction
  evals/                versioned golden corpus + PROVENANCE.md (rename pins live here)
```

Test plan written to `$GSTACK_HOME/projects/justinmafie/justinmafie-unknown-eng-review-test-plan-20261213.md`.

### Section 4 — Performance

File-local CLI: perf risks are pathological inputs, not throughput. Caps bound YAML parse cost; `regex` timeout bounds match cost; diff is O(columns) per leaf path — a 10k-column contract diffs in ms. Audit append is one locked write per run. No async/runtime perf work justified; the benchmarks/ harness measures latency vs the naive baseline for the moat evidence row.

### Failure modes — critical gaps: 0

All failure modes identified have a stated resolution: license failure (exit 3, no silent no-op), write failure (atomic tmp+rename, untouched path named), YAML hostile input (caps + safe typ), regex hostile input (timeout + validation), audit path injection (config-path confinement), concurrent audit writers (flock), override hiding findings (`overridden: true` marker), rename algorithm drift (heuristic version string), ee data exposure (minimal payload), nested cascade noise (parent short-circuit).

### What already exists / NOT in scope

Exists: `health()`, `license_check.is_enterprise_enabled()`, CI OSS-isolation job, docs tree, moat register. NOT in scope: live warehouse connections, hosted service, ML PII, Protobuf, SQL DDL/JSON Schema importers, transitive diff, rename auto-accept, `--samples` regex pass, ee/ signing/rotation implementation (stub only).

### Worktree parallelization

Sequential phases A→D2 are one dependency chain (models→io→diff/lint→cli). Parallelizable after Phase A: (diff.py+report.py) ∥ (lint.py+pii.py) in separate worktrees; docs/ADRs ∥ Phase E instrumentation. Phase F independent of E internals.

### Eng implementation tasks (markdown)

| # | Task | Priority |
|---|------|----------|
| T1 | Foundation: git init, pyproject scripts+deps (pydantic, ruamel.yaml, typer, rich, regex), py.typed, CI install+matrix+ee-isolation | P1 |
| T2 | models.py + types.py + paths.py: schemas, enum split, lattice edge rules, path-grammar authority | P1 |
| T3 | contract_io.py: ruamel safe reads w/ .lc marks → path:line contract; caps; rt round-trip for --write | P1 |
| T4 | diff.py + report.py + `diff` CLI: classification matrix, leaf recursion, rename-v1, text/json output, golden tests | P1 |
| T5 | lint.py + pii.py + `lint`/`pii` CLI: rules, heuristics, exit codes, regex timeout, atomic --write | P1 |
| T6 | config.py + `check` + `init` + SARIF (Phase D2 scope) | P1 |
| T7 | _ee.py + ee/hooks.py: license exit-3 semantics, minimal payload, OSS-isolation test | P1 |
| T8 | evals/ corpus + PROVENANCE.md; benchmarks/ harness w/ tier tags | P2 |
| T9 | audit.jsonl hash-chained writer: opt-in, path confinement, flock | P2 |
| T10 | STRIDE gates: YAML fuzz, path traversal, secret redaction — wired into CI | P2 |
| T11 | Docs: ADR-001/002, README TTHW <2 min, exit-matrix/classification/config/path-grammar pages | P2 |
| T12 | Phase F: publishable GitHub Action, scorecard v0, design-partner docs, replication writeup | P3 |

**GSTACK REVIEW REPORT (ENG):**
- Checks run: methodology read-in-full (1858 lines); snapshot bound (sha 9eb496677…, INPUT verified); native eng subagent (completed, INPUT sha matched); outside voice Claude Code (unavailable — 300000ms timeout, recorded); reality rows (all 7); Step 0 record; Sections 1–4; failure modes (0 critical gaps); tasks markdown + JSONL; TODOS.md deferred-scope write.
- Native verdict: approve with required amendments — all 9 findings resolved into plan amendments before close.
- Outside review: unavailable. Native subagent: completed. Consensus: N/A (voice coverage missing).

<!-- autoplan-baseline-edits:eng {"sourceSha256":"0bdd0c5f416b193bbeeeea3ed0ee6ec2e9d1556494cd8d3890ea9b092a52c8a5","replacements":[{"oldText":"  models.py          # DataContract, ColumnSpec, enums (TypeSystem, Severity, ChangeKind)\n  types.py           # cross-system type lattice + compatibility matrix\n  contract_io.py     # YAML load/save, strict validation, version handling","newText":"  models.py          # DataContract, ColumnSpec, enums (TypeSystem, ChangeKind, Verdict, LintSeverity — see §5.2)\n  types.py           # cross-system type lattice + compatibility matrix (incl. DECIMAL/TIMESTAMP rules, §5.1)\n  paths.py           # single path-grammar authority: emits + parses `parent.child`, `items[].field`, `values[].field`; diff, lint, pii, report and SARIF all go through it\n  contract_io.py     # YAML load/save via ruamel.yaml: `typ=\"safe\"` reads capture `.lc` line/col marks feeding the `path:line` error contract; `typ=\"rt\"` round-trip for `--write`; strict pydantic validation, version handling"},{"oldText":"  diff.py            # diff_contracts(old, new) -> DiffReport; SAFE/WARNING/BREAKING","newText":"  diff.py            # diff_contracts(old, new) -> DiffReport; SAFE/WARNING/BREAKING, per-leaf-path recursion"},{"oldText":"  config.py          # .schemabridge.yaml discovery (cwd walk-up) + severity overrides + custom PII patterns","newText":"  config.py          # .schemabridge.yaml discovery (cwd walk-up) + severity overrides + custom PII patterns (validated at load)"},{"oldText":"Enterprise side (`ee/`): keep `license_check.is_enterprise_enabled()`, add `ee/hooks.py` exposing `post_diff_report(report)` (audit logging / signing stub). `src/` never imports `ee` directly — only via `_ee.py` guarded import. License failure semantics: silent no-op is permitted only when no ee feature was requested. When an ee feature is explicitly invoked (a flag or config key naming an ee capability) and the license check fails, `_ee.py` prints `schemabridge: ee feature <name> requires a valid SCHEMABRIDGE_LICENSE_KEY` to stderr and exits 3 — a paid feature silently not running is a failure signalled as success.","newText":"Enterprise side (`ee/`): keep `license_check.is_enterprise_enabled()`, add `ee/hooks.py` exposing `post_diff_report(payload)` (audit logging / signing stub). The hook receives a **minimal payload**, not the full report: `{contract name, version, verdict, finding counts by severity, sha256 of the canonical JSON report}` — column paths and PII tags stay OSS-side so an ee/ feature can never exfiltrate schema content. `src/` never imports `ee` directly — only via `_ee.py` guarded import. License failure semantics: silent no-op is permitted only when no ee feature was requested. When an ee feature is explicitly invoked (a flag or config key naming an ee capability) and the license check fails, `_ee.py` prints `schemabridge: ee feature <name> requires a valid SCHEMABRIDGE_LICENSE_KEY` to stderr and exits 3 — a paid feature silently not running is a failure signalled as success."},{"oldText":"- Type names normalized into a canonical lattice (e.g. `INT32`, `INT64`, `DECIMAL`, `STRING`, `TIMESTAMP`, `BOOL`, `STRUCT`, `ARRAY`, `MAP`) with per-system aliases (SQL `INT/BIGINT/VARCHAR…`, Parquet logical types, JSON `integer/string/number/object/array`).","newText":"- Type names normalized into a canonical lattice (e.g. `INT32`, `INT64`, `DECIMAL`, `STRING`, `TIMESTAMP`, `BOOL`, `STRUCT`, `ARRAY`, `MAP`) with per-system aliases (SQL `INT/BIGINT/VARCHAR…`, Parquet logical types, JSON `integer/string/number/object/array`).\n- Lattice edge rules (pinned in ADR-001): `DECIMAL(p,s) → DECIMAL(p',s')` is SAFE widening iff `p' ≥ p`, `s' ≥ s`, and integer digits grow (`p'-s' ≥ p-s`); `TIMESTAMP` precision widening (s→ms→ns) is SAFE, narrowing is BREAKING, and `TIMESTAMP ↔ DATE` is a type-family change (BREAKING); signed→wider-signed SAFE, signed→unsigned or int→float-family is a family change; `STRING ↔ VARCHAR(n)` maps to canonical `STRING` with `maxLength` treated as a constraint, not a type change."},{"oldText":"- WARNING: required true→false (contract weakening — producers may drop a field consumers may read); column rename candidate — a removed+added pair at similarity ≥0.8 emits an additional rename WARNING, never suppressing the underlying remove(BREAKING)+add(SAFE) findings; PII flag added or PII category changed (e.g. ssn→email — downstream must act).","newText":"- WARNING: required true→false (contract weakening — producers may drop a field consumers may read); column rename candidate — a removed+added pair at similarity ≥0.8 emits an additional rename WARNING, never suppressing the underlying remove(BREAKING)+add(SAFE) findings; PII flag added or PII category changed (e.g. ssn→email — downstream must act).\n- Rename heuristic is pinned: `rename-v1` = Jaro-Winkler similarity over normalized names (lowercase, split on `_` and camelCase boundaries, token-sorted), implemented with no third-party string dep; the algorithm version string is emitted on each rename finding (`heuristic: \"rename-v1\"`) so a future algorithm change is a visible report change, not silent verdict drift.\n- Nested-type diffing recurses per leaf path: each struct field, array element, and map value transition is classified independently at its own `paths.py` path (`parent.child`, `items[].field`, `values[].field`); a type-family change at a parent node short-circuits its subtree into a single BREAKING finding at the parent path instead of a cascade of child findings.\n- Lint and diff severities are distinct enums: `Verdict`/`ChangeSeverity` = {SAFE, WARNING, BREAKING} for diff; `LintSeverity` = {WARNING, ERROR} for lint findings (lint \"BREAKING-class\" findings map to `LintSeverity.ERROR`, which contributes to the verdict as BREAKING). Sharing one enum would let a lint-rule \"breaking\" leak into the diff trust contract."},{"oldText":"- CLI: `schemabridge pii contract.yaml` prints column PII tags and exits 0 (findings are informational); `--fail-on-pii` exits 2 when any finding exists. `severity_overrides` never change this — they affect the severity label shown in reports and inside `check`, not standalone `pii` exit behavior. `--write` annotates the file in place — explicit opt-in, the only input-contract mutation the OSS CLI performs besides `init` scaffolding. `--write` is atomic (write to `<file>.tmp` then rename); a mid-write failure leaves the original untouched and the error names the untouched path.","newText":"- CLI: `schemabridge pii contract.yaml` prints column PII tags and exits 0 (findings are informational); `--fail-on-pii` exits 2 when any finding exists. `severity_overrides` never change this — they affect the severity label shown in reports and inside `check`, not standalone `pii` exit behavior. `--write` annotates the file in place — explicit opt-in, the only input-contract mutation the OSS CLI performs besides `init` scaffolding. `--write` is atomic (write to `<file>.tmp` then rename); a mid-write failure leaves the original untouched and the error names the untouched path. `--write` uses ruamel `typ=\"rt\"` round-trip mode so comments, key order, and formatting survive — a `pii --write` that reformats the user's contract would make the tool hostile to adopt.\n- User-supplied regexes (`constraints.pattern`, `pii_patterns`) are a ReDoS surface: all pattern matching runs through the `regex` module with a hard 50 ms timeout per match; a timeout is reported as a lint WARNING (`pattern-timeout`), never a hang. Config load additionally rejects patterns containing nested quantifiers on unbounded groups (`(.*)*`, `(a+)+` shapes) at validation time."},{"oldText":"- **Phase A (day 1–2):** `git init`; models.py + types.py + contract_io.py; example contracts in `examples/`; unit tests for validation (bad YAML, unknown type, dup columns, invalid enum/pattern).","newText":"- **Phase A (day 1–3):** `git init`; models.py + types.py + paths.py + contract_io.py (ruamel safe-mode reads carry `.lc` line/col marks — this is what makes the `path:line` error contract possible; ~1 day of the phase is the mark→path mapping alone); example contracts in `examples/`; unit tests for validation (bad YAML, unknown type, dup columns, invalid enum/pattern, cap violations)."},{"oldText":"  - Append-only audit log: hash-chained `audit.jsonl` writer for diff verdicts + ee/ mutations (process-power moat; OSS gets the writer, ee/ gets signing/rotation). Opt-in only: `--audit <path>` or `audit: <path>` in `.schemabridge.yaml`; nothing is written by default, preserving the read-only guarantee.","newText":"  - Append-only audit log: hash-chained `audit.jsonl` writer for diff verdicts + ee/ mutations (process-power moat; OSS gets the writer, ee/ gets signing/rotation). Opt-in only: `--audit <path>` or `audit: <path>` in `.schemabridge.yaml`; nothing is written by default, preserving the read-only guarantee. Path confinement: a config-file `audit:` path must resolve inside the directory containing `.schemabridge.yaml` (a config that could point the log at `~/.ssh/` or a repo-unrelated path is a usage error, exit 3); only the explicit CLI `--audit` flag may name an absolute path outside it. The writer opens `O_APPEND|O_CREAT` and holds `flock` for the write so concurrent CI jobs on a shared runner cannot interleave partial lines."},{"oldText":"- All external input parsed via strict Pydantic v2 (`extra=\"forbid\"`); YAML via `safe_load`; size caps on input files.","newText":"- All external input parsed via strict Pydantic v2 (`extra=\"forbid\"`); YAML via ruamel `typ=\"safe\"` (billion-laughs resistant); pinned caps: input file ≤ 5 MiB, YAML nesting depth ≤ 64, total YAML nodes ≤ 200k, alias/anchor expansions ≤ 10k — a violation is a usage error (exit 3) naming the breached cap, never a hang or OOM."}]} -->
<!-- autoplan-accepted:eng -->
- `paths.py` is the single authority for the nested path grammar (`parent.child`, `items[].field`, `values[].field`) — diff, lint, pii, report, SARIF all emit and parse through it.
- Severity model split: `Verdict`/`ChangeSeverity` {SAFE,WARNING,BREAKING} for diff; `LintSeverity` {WARNING,ERROR} for lint (ERROR contributes to verdict as BREAKING). One shared enum would let lint severities leak into the diff trust contract.
- contract_io uses ruamel.yaml: `typ="safe"` reads carry `.lc` marks feeding the `path:line` error contract; `typ="rt"` round-trip for `pii --write` preserves comments/formatting. PyYAML `safe_load` cannot satisfy the error contract.
- Input caps pinned: ≤5 MiB files, YAML depth ≤64, nodes ≤200k, alias expansions ≤10k; violations are exit-3 usage errors naming the cap.
- Rename heuristic pinned as `rename-v1` (Jaro-Winkler on normalized names, no third-party dep); `heuristic` version string emitted on each rename finding; golden pairs at 0.79/0.80/0.81 in evals/.
- Nested diff recurses per leaf path; a parent type-family change short-circuits the subtree into one BREAKING at the parent path.
- Lattice edge rules pinned in ADR-001: DECIMAL(p,s)→(p',s') SAFE iff p'≥p, s'≥s, p'-s'≥p-s; TIMESTAMP s→ms→ns widening SAFE, TIMESTAMP↔DATE BREAKING; VARCHAR(n)→STRING keeps maxLength as constraint.
- User regexes (constraints.pattern, pii_patterns) run under `regex` module 50 ms timeout → `pattern-timeout` WARNING; nested unbounded quantifiers rejected at config load.
- ee hook receives minimal payload `{contract name, version, verdict, counts by severity, sha256}` — never column paths or PII tags.
- audit.jsonl: config-file paths confined to the config's directory; only CLI `--audit` may name an external absolute path; O_APPEND + flock writes.
- Phase A rebaselined day 1–3 (~1 day for mark→path mapping).
<!-- /autoplan-accepted:eng -->

NO UNRESOLVED DECISIONS

<!-- AUTONOMOUS DECISION LOG -->
## Decision Audit Trail

| # | Phase | Decision | Classification | Principle | Rationale | Rejected |
|---|-------|----------|----------------|-----------|-----------|----------|
| d1 | CEO | typer + rich for CLI | taste | lowest-effort-to-magic | CLI DX is the wedge; mature small deps | argparse-only |
| d2 | CEO | SARIF output (provisional; descope gate if 2.1.0 validation fails) | auto | blast-radius | GH/Azure ingestion is table stakes for CI gate | defer SARIF |
| d3 | CEO | .schemabridge.yaml severity overrides (provisional; lint/PII only) | auto | blast-radius | real adoption need; diff severities stay locked | no overrides |
| d4 | CEO | PII-flag removal = BREAKING | auto | trust-contract | silent unmasking must fail the gate | WARNING |
| d5 | CEO | rename heuristic included, report-only ≥0.8 | auto | determinism+DX | catches real intent without hiding removes | exclude entirely |
| d6 | CEO | fixed constraint field set (enum/minLength/maxLength/pattern) | auto | strict-schema | extra="forbid" catches typos; versioned revision later | open dict |
| d7 | CEO | Mode SELECTIVE EXPANSION | mode | driver rule | autoplan-forced; holds milestone scope, picks small-blast additions | HOLD/EXPAND |
| d8 | DX | Mode DX POLISH | mode | driver rule | scope right; bulletproof touchpoints | EXPANSION/TRIAGE |
| d9 | DX | init --dialect (not --format/--type) | taste | flag hygiene | keeps --format output-only; kills ambiguity | --type |
| d10 | DX | --json alias kept for --format json | auto | DX muscle memory | kubectl/gh convention, zero cost | drop alias |
| d11 | DX | --config flag + SCHEMABRIDGE_CONFIG env | auto | CI-outside-root | config discovery fails in CI otherwise | cwd-only |
| d12 | DX | diff severities non-overridable | auto | trust contract | deterministic classification is the moat | full overrides |
| d13 | DX | TTHW target Champion <2 min; persona = platform eng adding CI gate; magic moment = first `check` verdict table | taste | benchmark | file-local wedge beats dbt/Soda/GE on setup | Conservative 5 min |
| d14 | ENG | Mode FULL_REVIEW | mode | driver rule | greenfield build, nothing to protect | — |
| d15 | ENG | ruamel.yaml for both reads (.lc marks → path:line) and --write (rt round-trip) | auto | one-dep-two-fixes | kills HIGH 2.1 + formatting-loss finding with one library | PyYAML MarkedLoader + raw-dump |
| d16 | ENG | rename-v1 = Jaro-Winkler on normalized names, version-tagged | auto | determinism | pins the ≥0.8 threshold to a named algorithm | difflib ratio |
| d17 | ENG | Verdict/LintSeverity enum split | auto | contract isolation | lint "breaking" can't leak into diff trust contract | shared Severity |
| d18 | ENG | ee hook minimal payload {name,version,verdict,counts,sha256} | auto | data minimality | ee can't exfiltrate column paths/PII tags | full report |
| d19 | ENG | audit.jsonl config-path confinement + O_APPEND/flock | auto | STRIDE | config can't point log at ~/.ssh; concurrent CI safe | unrestricted path |
| d20 | ENG | regex module + 50ms match timeout; nested-quantifier rejection | auto | ReDoS | user patterns can't hang the gate | raw re |
| d21 | ENG | Input caps: 5MiB / depth 64 / 200k nodes / 10k aliases | auto | DoS bounds | alias-bomb YAML can't hang/OOM | uncapped |
| d22 | ENG | Phase A rebaselined day 1–3 | auto | honest timeline | mark→path mapping is ~1 day alone | keep 1–2 |
