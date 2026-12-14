# schemabridge — Day 1-5 Tasks

- [x] Define typed DataContract and ColumnSpec Pydantic schemas supporting SQL, Parquet, and JSON types (src/schemabridge/models.py)
- [x] Build deterministic breaking-change diff engine classifying SAFE vs. BREAKING evolutions (src/schemabridge/diff.py + types.py lattice; verdicts SAFE/WARNING/BREAKING)
- [x] Add PII column heuristic scanner and CLI (schemabridge pii + schemabridge diff old.yaml new.yaml)
- [x] Verify 100% OSS pytest pass rate with ee/ deleted (113 tests green in both layouts; CI ee-absent job)

## Shipped beyond Day-5 scope
- [x] `check` gate command, `init` skeleton writer, `--config`/`.schemabridge.yaml` discovery
- [x] SARIF/JSON/text formats, `--strict`, `--fail-on-pii`, `--require-version-bump`, `--audit`
- [x] 25-case eval corpus + provenance + benchmark harness (evals/, benchmarks/)
- [x] STRIDE security gates (tests/test_security_stride.py, 22 cases)
- [x] ADR-001 (type lattice), ADR-002 (open-core boundary), README, path-grammar doc
- [x] GitHub Action (action.yml), scorecard, design-partner doc, replication writeup
