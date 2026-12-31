# Design Partner Program — SchemaBridge

M3→M4 requires three design partners running the gate on real contracts.
This doc is the recruitment + onboarding contract.

## What a partner commits

- One real schema domain: a production (or staging) contract YAML covering
  ≥20 columns, evolved ≥3 versions (real migrations, not fabricated).
- Run `schemabridge check --baseline` in an actual CI pipeline for ≥2 weeks.
- Weekly 30-min feedback loop on: false positives in verdicts, missing
  type aliases, PII heuristics precision, config ergonomics.
- Optional: share anonymized contract pairs → they join `evals/cases/`
  under `pilot` tier with provenance entries (never raw customer data).

## What partners get

- Priority issue SLA (48h triage), direct line to maintainers.
- Free enterprise (`ee/`) license during the partnership.
- Public acknowledgment in README + release notes.

## Onboarding (10 minutes)

```bash
pip install "git+https://github.com/creova-gif/schemabridge"
schemabridge init contract.yaml --dialect <your-format>
# edit to match your real schema
schemabridge check contract.yaml --baseline previous.yaml
```

Then wire into CI — `action.yml` in this repo wraps the same call:

```yaml
- uses: creova-gif/schemabridge@main
  with:
    contract: contracts/orders.yaml
    baseline: contracts/orders.prev.yaml
    fail-on-pii: true
    require-version-bump: true
```

## Feedback channels

File issues titled `[partner]` or email the maintainers; we'll fold
every validated edge case into the corpus with provenance — the corpus
is the moat.
