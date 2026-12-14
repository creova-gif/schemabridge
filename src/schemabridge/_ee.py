"""OSS <-> ee/ seam (eng open-core boundary).

The OSS core NEVER imports from ``ee/`` directly — only through
``load_ee()``, which returns ``None`` when the package is absent or the
license check fails. This keeps ``rm -rf ee && pytest`` green by
construction (CI's ee-absent job) and makes the boundary a single
auditable function.

Explicitly invoking an enterprise feature when the ee package or a valid
license is missing is a *usage error* (exit 3) — the user asked for a
capability that isn't installed, which is neither "clean" nor a
"breaking" verdict.
"""

from __future__ import annotations

import os
from types import ModuleType
from typing import Optional

from .contract_io import UsageError


def load_ee() -> Optional[ModuleType]:
    """Import ee.hooks if present and licensed; else None."""
    try:
        import ee.hooks as hooks  # type: ignore[import-not-found]
    except ImportError:
        return None
    try:
        if not hooks.license_ok():
            return None
    except Exception:
        return None
    return hooks


def require_ee(feature: str) -> ModuleType:
    """For an explicitly-invoked ee feature: hooks module or exit-3."""
    try:
        import ee.hooks as hooks  # type: ignore[import-not-found]
    except ImportError:
        raise UsageError(
            f"schemabridge ee: feature {feature!r} requires the enterprise package "
            "(ee/ not installed); fix: install schemabridge[ee] or drop the flag")
    try:
        ok = hooks.license_ok()
    except Exception:
        ok = False
    if not ok:
        raise UsageError(
            f"schemabridge ee: feature {feature!r} requires a valid license "
            "(SCHEMABRIDGE_LICENSE_KEY unset or rejected); fix: set the key or drop the flag")
    return hooks
