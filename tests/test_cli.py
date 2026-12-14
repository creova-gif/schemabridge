"""End-to-end CLI tests via typer's runner: exit codes, formats, errors."""

import json
import os

import pytest
from typer.testing import CliRunner

from schemabridge.cli import app
from conftest import FIXTURES

runner = CliRunner()


def _r(*args):
    return runner.invoke(app, list(args))


def test_init_and_check(tmp_path):
    p = str(tmp_path / "contract.yaml")
    r = _r("init", p, "--dialect", "sql")
    assert r.exit_code == 0, r.output
    r = _r("check", p)
    assert r.exit_code in (0, 1), r.output


def test_init_refuses_overwrite(tmp_path):
    p = tmp_path / "contract.yaml"
    p.write_text("x: 1")
    r = _r("init", str(p))
    assert r.exit_code == 3
    assert "fix:" in r.stderr or "fix:" in r.output


def test_diff_exit_codes(tmp_path):
    old = os.path.join(FIXTURES, "old.yaml")
    new = os.path.join(FIXTURES, "new.yaml")
    r = _r("diff", old, new)
    assert r.exit_code == 2
    r = _r("diff", old, old)
    assert r.exit_code == 0


def test_diff_json_format():
    r = _r("diff", os.path.join(FIXTURES, "old.yaml"),
           os.path.join(FIXTURES, "new.yaml"), "--format", "json")
    assert r.exit_code == 2
    doc = json.loads(r.output)
    assert doc["verdict"] == "BREAKING"
    assert doc["tool"] == "schemabridge"


def test_diff_json_alias():
    r = _r("diff", os.path.join(FIXTURES, "old.yaml"),
           os.path.join(FIXTURES, "new.yaml"), "--json")
    assert r.exit_code == 2
    assert json.loads(r.output)["verdict"] == "BREAKING"


def test_sarif_format():
    r = _r("diff", os.path.join(FIXTURES, "old.yaml"),
           os.path.join(FIXTURES, "new.yaml"), "--format", "sarif")
    assert r.exit_code == 2
    doc = json.loads(r.output)
    assert doc["version"] == "2.1.0"
    assert doc["runs"][0]["tool"]["driver"]["name"] == "schemabridge"


def test_sarif_rejected_on_pii(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("name: x\nversion: 1.0.0\ndataset: d\nowner: o\nformat: sql\ncolumns: []\n")
    r = _r("pii", str(p), "--format", "sarif")
    assert r.exit_code == 3


def test_cross_format_diff_usage_error(tmp_path):
    a = tmp_path / "a.yaml"
    b = tmp_path / "b.yaml"
    a.write_text("name: x\nversion: 1.0.0\ndataset: d\nowner: o\nformat: sql\ncolumns: []\n")
    b.write_text("name: x\nversion: 1.0.0\ndataset: d\nowner: o\nformat: json\ncolumns: []\n")
    r = _r("diff", str(a), str(b))
    assert r.exit_code == 3


def test_require_version_bump_policy(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("name: x\nversion: 1.0.0\ndataset: d\nowner: o\nformat: sql\ncolumns: []\n")
    r = _r("diff", str(p), str(p), "--require-version-bump")
    assert r.exit_code == 2
    assert "require-version-bump" in r.output


def test_pii_exit_codes(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("""name: x
version: 1.0.0
dataset: d
owner: o
format: sql
columns:
  - name: email_address
    type: VARCHAR(50)
""")
    assert _r("pii", str(p)).exit_code == 0
    assert _r("pii", str(p), "--fail-on-pii").exit_code == 2


def test_pii_write_atomic(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("""name: x
version: 1.0.0
dataset: d
owner: o
format: sql
columns:
  - name: email_address  # contact
    type: VARCHAR(50)
""")
    r = _r("pii", str(p), "--write")
    assert r.exit_code == 0
    out = p.read_text()
    assert "pii: email" in out and "# contact" in out


def test_lint_exit_codes(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("name: x\nversion: 1.0.0\ndataset: d\nowner: o\nformat: sql\ncolumns:\n  - name: a\n    type: WIBBLE\n")
    assert _r("lint", str(bad)).exit_code == 2
    good = tmp_path / "good.yaml"
    good.write_text("name: x\nversion: 1.0.0\ndataset: d\nowner: o\nformat: sql\ncolumns:\n  - name: a\n    type: INT\n    description: fine\n")
    r = _r("lint", str(good))
    assert r.exit_code == 0


def test_check_exit_precedence(tmp_path):
    c = tmp_path / "c.yaml"
    c.write_text("""name: x
version: 1.0.0
dataset: d
owner: o
format: sql
columns:
  - name: email_address
    type: VARCHAR(50)
    description: e
""")
    # pii tag -> warning-level exit 1 without --fail-on-pii
    assert _r("check", str(c)).exit_code == 1
    assert _r("check", str(c), "--fail-on-pii").exit_code == 2
    assert _r("check", str(c), "--strict").exit_code == 2


def test_audit_flag_writes_chained_log(tmp_path):
    log = tmp_path / "audit.jsonl"
    old = os.path.join(FIXTURES, "old.yaml")
    new = os.path.join(FIXTURES, "new.yaml")
    r = _r("diff", old, new, "--audit", str(log))
    assert r.exit_code == 2
    from schemabridge import audit
    ok, n = audit.verify(str(log))
    assert ok and n == 1


def test_missing_file_exit_3():
    r = _r("lint", "/nonexistent/nope.yaml")
    assert r.exit_code == 3
    assert "fix:" in (r.stderr + r.output)


def test_config_severity_override_e2e(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("name: x\nversion: 1.0.0\ndataset: d\nowner: o\nformat: sql\ncolumns:\n  - name: a\n    type: WIBBLE\n    description: d\n")
    cfg = tmp_path / ".schemabridge.yaml"
    cfg.write_text("severity_overrides:\n  unknown-type: warning\n")
    r = _r("lint", str(bad), "--config", str(cfg))
    assert r.exit_code == 1  # error downgraded to warning
    assert "overridden" in r.output


def test_config_pii_escalation_e2e(tmp_path):
    c = tmp_path / "c.yaml"
    c.write_text("""name: x
version: 1.0.0
dataset: d
owner: o
format: sql
columns:
  - name: email_address
    type: VARCHAR(50)
    description: e
""")
    cfg = tmp_path / ".schemabridge.yaml"
    cfg.write_text("severity_overrides:\n  pii: error\n")
    assert _r("check", str(c), "--config", str(cfg)).exit_code == 2


def test_deterministic_no_color_output():
    a = _r("diff", os.path.join(FIXTURES, "old.yaml"), os.path.join(FIXTURES, "new.yaml"))
    env = dict(os.environ, NO_COLOR="1")
    b = runner.invoke(app, ["diff", os.path.join(FIXTURES, "old.yaml"),
                            os.path.join(FIXTURES, "new.yaml")], env=env)
    assert a.output == b.output
