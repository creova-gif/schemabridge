"""Enterprise hooks — license-gated entry points for ee/.

OSS code reaches this module only via ``schemabridge._ee.load_ee()``; a
``False`` license or any exception collapses to ``None`` on the OSS side.
Nothing here may import from ``schemabridge`` internals beyond the public
report models — the boundary is one-directional.
"""

from __future__ import annotations

from .license_check import is_enterprise_enabled


def license_ok() -> bool:
    return is_enterprise_enabled()


def policy_pack() -> dict:
    """ee policy overlay for `check` (stub — filled by Phase E)."""
    return {}
