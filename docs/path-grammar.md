# Nested column path grammar

Every finding's `path` uses one grammar, owned by
`src/schemabridge/paths.py` (the single authority — diff, lint, pii,
report and SARIF all emit through `paths.emit`).

| Form | Meaning | Example |
|------|---------|---------|
| `name` | top-level column | `id` |
| `parent.child` | field `child` of a STRUCT column | `ship.zip` |
| `items[].field` | field of an ARRAY element | `tags.items[].label` |
| `values[].field` | field of a MAP value | `props.values[].price` |

- Column names must match `[A-Za-z_][A-Za-z0-9_-]*` (lint `invalid-name`),
  so paths never need quoting or escaping — `parse`/`emit` round-trip.
- `items[]` and `values[]` are pseudo-segments addressing the element or
  value spec itself; a bare `tags.items[]` path means "the element type
  changed".
- Depth is unlimited; the only bound is the YAML depth cap (64) enforced
  at load.
- Findings are sorted lexically by path, so `a.z` precedes `b.a`; output
  is byte-stable across runs.
