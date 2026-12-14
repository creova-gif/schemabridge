"""Config discovery, overrides, confinement tests."""

import os
import pytest

from schemabridge import config
from schemabridge.contract_io import UsageError
from schemabridge.models import LintSeverity


def test_explicit_missing_is_usage_error(tmp_path):
    with pytest.raises(UsageError):
        config.resolve_config(str(tmp_path / "nope.yaml"))


def test_env_var(tmp_path, monkeypatch):
    cfg = tmp_path / ".schemabridge.yaml"
    cfg.write_text("rules:\n  undocumented-column: error\n")
    monkeypatch.setenv("SCHEMABRIDGE_CONFIG", str(cfg))
    c = config.resolve_config(None, str(tmp_path / "contract.yaml"))
    assert c.rules["undocumented-column"] == LintSeverity.ERROR


def test_discovery_walks_up(tmp_path):
    root = tmp_path / "proj"
    sub = root / "a" / "b"
    sub.mkdir(parents=True)
    (root / ".schemabridge.yaml").write_text("rules:\n  undocumented-column: error\n")
    c = config.resolve_config(None, str(sub / "c.yaml"))
    assert c is not None
    assert c.source_path == str(root / ".schemabridge.yaml")


def test_unknown_key_rejected(tmp_path):
    cfg = tmp_path / ".schemabridge.yaml"
    cfg.write_text("bogus_key: 1\n")
    with pytest.raises(UsageError):
        config.resolve_config(str(cfg))


def test_audit_path_confinement(tmp_path):
    cfg = tmp_path / ".schemabridge.yaml"
    cfg.write_text("audit:\n  path: ../../etc/evil.jsonl\n")
    with pytest.raises(UsageError) as e:
        config.resolve_config(str(cfg))
    assert "escapes" in str(e.value)


def test_audit_path_inside_ok(tmp_path):
    cfg = tmp_path / ".schemabridge.yaml"
    cfg.write_text("audit:\n  path: logs/audit.jsonl\n")
    c = config.resolve_config(str(cfg))
    assert c.audit.path.endswith(os.path.join("logs", "audit.jsonl"))
