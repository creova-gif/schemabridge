# ADR 001: Canonical cross-system type lattice

- **Status:** Accepted
- **Context:** `schemabridge diff` must classify contract changes across
  three type systems (SQL, Parquet, JSON) with deterministic verdicts.
  Comparing raw type strings cannot express "VARCHAR(200) → VARCHAR(320)
  is safe, INT → DOUBLE is breaking" — the rules must live in one place,
  be total (every declared type resolves or is flagged), and be the same
  authority lint uses to flag unknown names.
- **Decision:** `src/schemabridge/types.py` normalizes every declared type
  into a `Canonical` (family, bits, signedness, precision/scale,
  max_length) and `widen()` classifies pairs as same | widened | narrowed |
  family-change. Pinned edge rules:
  - `DECIMAL(p,s) → DECIMAL(p',s')` SAFE iff `p' ≥ p ∧ s' ≥ s ∧ p'−s' ≥ p−s`
    (integer-side digits never shrink).
  - TIMESTAMP precision order `s(0) → ms(3) → us(6) → ns(9)`: widening
    SAFE, narrowing BREAKING; `TIMESTAMP ↔ DATE` is a family change.
  - signed → wider-signed SAFE; signed↔unsigned is a family change;
    int→float is a family change.
  - int→decimal is a *widening* (not a family change) iff the decimal's
    integer-side digits hold the int (int64 needs ≥10, int32 needs ≥5).
  - `VARCHAR(n) → STRING` drops `n` as a constraint change, not a type
    change — so it reports as a constraint finding, not a type finding.
  - Unknown names are never coerced: `normalize` raises
    `UnknownTypeError`; lint surfaces `unknown-type` as an ERROR; diff
    treats an unresolvable pair as BREAKING.
- **Consequences:** One file is the single source of truth for type
  semantics — new type systems slot in as alias rows. Any change to
  lattice rules is a verdict-visible change: the eval corpus
  (`evals/cases.yaml`, category `lattice`) and golden diff fixtures must
  be updated in the same commit. Rollback = revert this file + corpus.
