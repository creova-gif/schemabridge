# Scorecard Feed Format v0 (`scorecard.v0`)

Cross-org scorecard feed: the JSON shape a participating org publishes so
verdict-quality claims are comparable across adopters. v0 is deliberately
minimal — one object per benchmark run.

## Fields

| Field | Type | Required | Meaning |
|-------|------|----------|---------|
| `schema_version` | string | yes | literal `"scorecard.v0"` |
| `org` | string | yes | publishing org slug (e.g. `"schemabridge-dev"`) |
| `tool` | string | yes | tool name + implicit version (`"schemabridge"`) |
| `tool_version` | string | yes | SemVer of the tool under test |
| `environment_tier` | enum | yes | `synthetic` \| `laboratory` \| `pilot` \| `production` — per EVALUATION_METHODOLOGY.md §3, never upgrade a tier silently |
| `benchmark` | string | yes | corpus identifier (`"diff-verdict-corpus"`) |
| `corpus_version` | string | no | git sha or date of the eval corpus used |
| `total_cases` | int | yes | cases executed |
| `correct` | int | yes | cases matching expected verdict |
| `accuracy` | float | yes | `correct / total_cases` |
| `latency_ms` | object | yes | `{p50, p95, max}` wall-clock per-case diff latency |
| `failures` | array | yes | `[{id, expected, got}]` — every miss disclosed, zero suppression |
| `cases` | array | yes | per-case `{id, category, expected, got, ok, latency_ms}` |
| `generated_at` | string | no | RFC-3339 timestamp; omitted in deterministic/CI output |

## Rules

1. `failures` is never elided — a scorecard hiding misses is invalid.
2. `environment_tier` travels with every result; a `synthetic` scorecard
   can never be cited as `pilot`/`production` evidence.
3. Fields may be added; existing field semantics never change in v0.
4. `benchmarks/run_benchmarks.py` emits this shape to
   `benchmarks/results/latest.json` (minus `org`, which the publisher
   stamps when publishing a feed).
