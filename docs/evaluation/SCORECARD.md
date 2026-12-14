# SchemaBridge Scorecard

Latest verified results. Environment tier per
`docs/evaluation/EVALUATION_METHODOLOGY.md` — `synthetic` means
hand-authored corpus, never production proof.

## Deterministic correctness — `synthetic`

| Metric | Result | Source |
|--------|--------|--------|
| Diff-verdict corpus accuracy | **28/28 (100%)** | `benchmarks/results/latest.json` |
| Determinism (sorted, byte-stable output) | pinned by tests | `tests/test_diff.py::test_deterministic_output` |
| Rename-v1 threshold golden pairs | 0.796 / 0.800 / 0.806 pinned | `evals/cases/rename-threshold-*` |
| Unit + integration tests | 120 passing | `pytest` |
| ee-absent suite (`rm -rf ee`) | green | CI `ee-absent` job |
| Repro | `python benchmarks/run_benchmarks.py` | `benchmarks/` |

## Latency — `synthetic`

| Metric | Result |
|--------|--------|
| Diff p50 | 0.06–0.08 ms |
| Diff p95 | 0.3–0.7 ms |

Sub-millisecond verdicts on realistic contracts — the gate never
dominates a CI bill.

## Security gates (STRIDE) — all green

Tamper detection (audit hash chain) · repudiation (verifiable chain,
mode 0600) · info-disclosure (no file contents in output; no PII values
printed) · DoS (file-size 5 MiB, depth 64, node 200k, alias 10k caps;
50 ms ReDoS guard) · elevation (config `audit.path` confinement;
strict config schema) · traversal (discovery stops at fs root).
Harness: `tests/test_security_stride.py` (22 cases).

## DX targets

| Metric | Target | Status |
|--------|--------|--------|
| TTHW (install → first verdict) | < 2 min (Champion) | 3 commands, no creds — README quickstart |
| Error contract | `path:line: rule: msg (got X, expected Y); fix: cmd` | implemented |

## Moat gates (docs/strategy/moat_register.yaml)

- `process_power`: M2 → **M3 eligible** — reproducible corpus at 100%,
  deterministic invariants pinned.
- `proprietary_resources` (edge-case corpus): seeded — 28 authored
  cases across lattice/structure/nested/pii/rename categories.
- `brand_trust` (deterministic trust contract): severities
  non-overridable, output byte-stable, audit chain tamper-evident.
