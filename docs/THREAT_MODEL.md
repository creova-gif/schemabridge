# Threat Model — schemabridge

## Trust Boundaries
- Untrusted input configs, telemetry logs, or third-party cloud API responses.
- Isolation between OSS read-only paths and privileged `ee/` mutation/signing paths.

## Primary Mitigations
- Strict Pydantic v2 schema validation on all external payloads.
- Read-only dry-run defaults; explicit confirmation and cryptographic audit logs for mutations.
