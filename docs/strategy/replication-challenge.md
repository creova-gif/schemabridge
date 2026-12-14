# Replication Challenge — SchemaBridge

Per the moat directive: what could a competitor with frontier AI coding
agents clone, and what survives? Honest assessment — not marketing.

## 24 hours

**Clonable:** the CLI shape (typer commands, exit codes, YAML schema),
basic lint rules, naive name-based PII regexes, a flat column diff
(add/remove/type-string-compare). A competent agent reproduces a
*plausible-looking* clone in a day — which is why none of that is the
moat.

**Not clonable:** the *pinned semantics*. The classification table +
lattice edge rules (DECIMAL int-side digit math, timestamp precision
order, int→decimal conditional widening, signed↔unsigned as family
change) encode real migration-corruption knowledge. A clone gets the
shape; it gets the *verdicts* wrong on exactly the cases that burn
consumers — and it won't know, because it has no corpus to check against.

## 1 week

**Clonable:** golden-test discipline, SARIF output, atomic `--write`,
hash-chained audit logs, ReDoS guards — all reproducible engineering
hygiene a strong agent can mirror.

**Not clonable:** `evals/cases/` — the growing, provenance-tracked
corpus of real edge cases with expected verdicts, plus the benchmark
harness that proves 100% pass. Correctness claims require the corpus;
corpus growth requires partners. The rename-v1 pin (Jaro-Winkler,
normalized token sort) + "report-only, never suppressing the pair"
semantics is a product judgment, not a code pattern.

## 3 months

**Clonable:** the whole current OSS surface, honestly — an agent team
could rebuild an equivalent tool, including a compatible config format.

**Not clonable (the durable core):**
1. **Corpus + provenance** (`evals/`): each partner-contributed real
   migration edge case raises the accuracy bar a clone can't verify it
   meets. Accuracy on *their* edge cases is what a data team pays for.
2. **Trust contract** (`brand_trust`): byte-stable deterministic output,
   non-overridable diff severities, tamper-evident audit — a compliance
   story clones can copy feature-by-feature but can't backstop without
   the same verification track record.
3. **Switching costs** (value-driven): partner CI pipelines accumulate
   baselines, config remaps, and audit history — portable by design
   (lawful portability is a directive), but the *operational* history is
   sticky.

## Hardening actions taken

- Corpus + provenance requirement written into eval policy
  (`evals/PROVENANCE.md` — silent re-baselining forbidden).
- Determinism + non-overridability pinned as tests, not docs.
- Partner program defined (`docs/partners/DESIGN_PARTNERS.md`) — corpus
  growth is the compounding engine.
