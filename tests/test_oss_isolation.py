"""OSS <-> ee/ isolation (CI also runs `rm -rf ee && pytest`).

These tests hold in both layouts: they assert the boundary lives in one
file and that the seam degrades gracefully.
"""

import os
import re

import pytest

SRC = os.path.join(os.path.dirname(__file__), "..", "src", "schemabridge")


def test_no_direct_ee_imports_outside_seam():
    offenders = []
    for root, _dirs, files in os.walk(SRC):
        for f in files:
            if not f.endswith(".py"):
                continue
            p = os.path.join(root, f)
            if os.path.basename(p) == "_ee.py":
                continue
            for i, line in enumerate(open(p), 1):
                if re.search(r"\b(import ee|from ee)\b", line):
                    offenders.append(f"{p}:{i}: {line.strip()}")
    assert offenders == []


def test_load_ee_returns_module_or_none():
    from schemabridge._ee import load_ee
    hooks = load_ee()
    # ee present + no license -> None; ee absent -> None; both fine
    if hooks is not None:
        assert hasattr(hooks, "license_ok")


def test_require_ee_usage_error_without_license(monkeypatch):
    monkeypatch.delenv("SCHEMABRIDGE_LICENSE_KEY", raising=False)
    from schemabridge._ee import require_ee
    from schemabridge.contract_io import UsageError
    try:
        import ee.hooks  # noqa: F401
        ee_present = True
    except ImportError:
        ee_present = False
    if not ee_present:
        with pytest.raises(UsageError):
            require_ee("lineage")
    else:
        with pytest.raises(UsageError):
            require_ee("lineage")
