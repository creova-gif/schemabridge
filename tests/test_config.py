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
    cfg.write_text("severity_overrides:\n  undocumented-column: error\n")
    monkeypatch.setenv("SCHEMABRIDGE_CONFIG", str(cfg))
    c = config.resolve_config(None)
    assert c.severity_overrides["undocumented-column"] == LintSeverity.ERROR


def test_discovery_walks_up(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    sub = root / "a" / "b"
    sub.mkdir(parents=True)
    (root / ".schemabridge.yaml").write_text("severity_overrides:\n  undocumented-column: error\n")
    monkeypatch.chdir(sub)
    c = config.resolve_config(None)
    assert c is not None
    assert c.source_path == str(root / ".schemabridge.yaml")


def test_discovery_stops_at_git_anchor(tmp_path, monkeypatch):
    """A .git/pyproject.toml dir ends the walk — config above it is invisible."""
    outer = tmp_path / "outer"
    repo = outer / "repo"
    sub = repo / "pkg"
    sub.mkdir(parents=True)
    (outer / ".schemabridge.yaml").write_text("severity_overrides:\n  undocumented-column: error\n")
    (repo / "pyproject.toml").write_text("[project]\nname='x'\n")
    monkeypatch.chdir(sub)
    c = config.resolve_config(None)
    assert c is None


def test_discovery_finds_config_at_anchor(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    sub = repo / "a"
    sub.mkdir(parents=True)
    (repo / ".schemabridge.yaml").write_text("severity_overrides:\n  undocumented-column: error\n")
    (repo / "pyproject.toml").write_text("[project]\nname='x'\n")
    monkeypatch.chdir(sub)
    c = config.resolve_config(None)
    assert c is not None


def test_unknown_key_rejected(tmp_path):
    cfg = tmp_path / ".schemabridge.yaml"
    cfg.write_text("bogus_key: 1\n")
    with pytest.raises(UsageError):
        config.resolve_config(str(cfg))


def test_audit_path_confinement(tmp_path):
    cfg = tmp_path / ".schemabridge.yaml"
    cfg.write_text("audit: ../../etc/evil.jsonl\n")
    with pytest.raises(UsageError) as e:
        config.resolve_config(str(cfg))
    assert "escapes" in str(e.value)


def test_audit_path_inside_ok(tmp_path):
    cfg = tmp_path / ".schemabridge.yaml"
    cfg.write_text("audit: logs/audit.jsonl\n")
    c = config.resolve_config(str(cfg))
    assert c.audit.endswith(os.path.join("logs", "audit.jsonl"))


def test_pii_patterns_key(tmp_path):
    cfg = tmp_path / ".schemabridge.yaml"
    cfg.write_text("pii_patterns:\n  custom: '\\bcorp[_-]?id\\b'\n")
    c = config.resolve_config(str(cfg))
    assert c.pii_patterns["custom"] == "\\bcorp[_-]?id\\b"
