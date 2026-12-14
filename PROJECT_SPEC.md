# SchemaBridge — Open-Core Enterprise Data-Contract & Acquired-Schema Stitching Console

## Goal
Lint declarative YAML data contracts, detect breaking SQL/Parquet/JSON schema evolutions, and tag PII columns before ingestion.

## Open-Core Boundary
- **OSS Core (`src/`):** Apache-2.0, zero artificial limits, 100% standalone.
- **Enterprise (`ee/`):** Commercial features gated by `SCHEMABRIDGE_LICENSE_KEY`. All OSS tests must pass if `ee/` is deleted.
