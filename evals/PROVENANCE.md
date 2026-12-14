# Eval Corpus Provenance

**Environment tier:** `synthetic` — every case is hand-authored for this
repository. No customer data, production schemas, or third-party dumps are
included (per `docs/evaluation/EVALUATION_METHODOLOGY.md` result-separation
rule, these results can never be cited as production proof).

## Source

All cases in `evals/cases/` were authored for the SchemaBridge diff-engine
contract (see `docs/plans/2026-12-11-full-build-plan.md`, §5.2
classification table). They encode the pinned semantics:

- **trivial** — identical contracts, format-synonym sanity (`parquet int64`).
- **lattice** — the canonical type-lattice rules from ADR-001: bit-width
  widening/narrowing, DECIMAL(p,s) edge rules, timestamp precision order
  (s → ms → us → ns), signed↔unsigned and int→float as family changes,
  int→decimal widening only when precision accommodates the integer.
- **structure** — column add/remove, `required` and `nullable` flips.
- **constraints** — enum shrink/expand, `maxLength` tightening, pattern
  addition.
- **nested** — `fields`/`items[]`/`values[]` leaf-path diffs and the
  parent-family-change short-circuit (one BREAKING at the parent, no
  child cascade).
- **pii** — flag add (WARNING) and removal (BREAKING).
- **rename** — `rename-v1` Jaro-Winkler ≥ 0.8 produces a WARNING candidate
  while the underlying remove+add findings stand; the `rename-threshold-*`
  trio pins the 0.8 boundary at 0.796 (no), 0.800 (yes), 0.806 (yes).

## Update policy

- New diff semantics ⇒ add a case in the matching category *before* the
  code change lands (failing-test-first per the repo workflow).
- A case's `expected_verdict` may only be changed alongside an explicit
  classification-table amendment; silent re-baselining is forbidden.
- Benchmark output lands in `benchmarks/results/` tagged with its
  environment tier.
