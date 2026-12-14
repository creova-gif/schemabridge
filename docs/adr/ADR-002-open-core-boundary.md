# ADR 002: OSS ↔ ee/ open-core boundary

- **Status:** Accepted
- **Context:** SchemaBridge is open-core: Apache-2.0 `src/schemabridge/`
  core plus a license-gated `ee/` tree. The boundary must never let the
  OSS wheel accidentally depend on ee code (breaking `pip install`), nor
  let an absent/unlicensed ee silently no-op (falsely "clean" CI runs) —
  and must not make the OSS tree fragile when `ee/` is physically deleted.
- **Decision:** The entire OSS↔ee surface is `src/schemabridge/_ee.py`:
  - `load_ee()` imports `ee.hooks` through a guarded `ImportError` catch
    and returns `None` on absence *or* failed license — used for soft,
    optional integration (e.g., the `check` policy overlay).
  - `require_ee(feature)` is for explicit user invocation
    (`schemabridge ee <feature>`); absence or an invalid license raises a
    UsageError → **exit 3** (the user asked for something not installed —
    neither "clean" nor a "breaking" verdict).
  - `ee/` exports only `license_ok()` + feature entry points via
    `ee/hooks.py`; nothing in `ee/` imports OSS internals beyond public
    report models (one-directional dependency).
  - CI proves isolation both ways: a job runs `rm -rf ee && pytest`, and
    `tests/test_oss_isolation.py` greps `src/` for direct `ee` imports
    outside `_ee.py`.
- **Consequences:** OSS releases can delete `ee/` wholesale and stay green.
  A misconfigured license produces a loud usage error on explicit calls,
  never a silent skip. New ee features must add a hook in `ee/hooks.py`
  and call it through `_ee.load_ee()` (optional) or `_ee.require_ee()`
  (explicit); importing `ee` anywhere else in `src/` fails CI.
