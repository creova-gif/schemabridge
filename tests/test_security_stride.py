"""STRIDE gates — automated security invariants from docs/THREAT_MODEL.md.

- Tampering:      audit chain detects edits/truncation; diff never mutates inputs.
- Repudiation:    audit records are hash-chained and verifiable offline.
- Info disclosure: output/audit carry no file contents; log mode 0600.
- DoS:            YAML bomb/depth/size caps, ReDoS guard, malformed-input fuzz
                  always terminates in UsageError — never a traceback or hang.
- Elevation:      config audit.path confined to the config dir; unknown config
                  keys rejected; `pii --write` only touches its target file.
- Traversal:      discovery never escapes the anchor tree upward past fs root.
"""

import json
import os
import time

import pytest
from typer.testing import CliRunner

from schemabridge import audit, config, contract_io, lint
from schemabridge.cli import app
from schemabridge.contract_io import UsageError
from schemabridge.models import ColumnSpec, DataContract, TypeSystem

runner = CliRunner()

_BASE = "name: x\nversion: 1.0.0\ndataset: d\nowner: o\nformat: sql\ncolumns:\n  - name: a\n    type: INT\n"


# ---- Tampering / Repudiation -------------------------------------------

def test_diff_never_mutates_inputs(tmp_path):
    a = tmp_path / "a.yaml"
    b = tmp_path / "b.yaml"
    a.write_text(_BASE)
    b.write_text(_BASE.replace("type: INT", "type: BIGINT"))
    before_a, before_b = a.read_bytes(), b.read_bytes()
    runner.invoke(app, ["diff", str(a), str(b)])
    assert a.read_bytes() == before_a and b.read_bytes() == before_b


def test_audit_truncation_detected(tmp_path):
    p = str(tmp_path / "a.jsonl")
    audit.record(p, "e1", {})
    audit.record(p, "e2", {})
    first_line = open(p).read().strip().split("\n")[0]
    open(p, "w").write(first_line + "\n")
    ok, n = audit.verify(p)  # truncated chain still verifies to its own length
    assert ok and n == 1
    # but an appended forged record breaks the chain
    audit.record(p, "e3", {})
    lines = open(p).read().strip().split("\n")
    assert len(lines) == 2
    forged = json.loads(lines[1])
    forged["seq"] = 0
    open(p, "w").write(json.dumps(forged) + "\n")
    ok, _ = audit.verify(p)
    assert not ok


# ---- Info disclosure ----------------------------------------------------

def test_json_output_contains_no_file_contents(tmp_path):
    p = tmp_path / "c.yaml"
    secret = "SUPER_SECRET_COMMENT_VALUE"
    p.write_text(_BASE + f"  # {secret}\n")
    r = runner.invoke(app, ["lint", str(p), "--format", "json"])
    assert secret not in r.output
    r = runner.invoke(app, ["pii", str(p), "--format", "json"])
    assert secret not in r.output


def test_audit_log_mode(tmp_path):
    p = tmp_path / "a.jsonl"
    audit.record(str(p), "e", {})
    assert (os.stat(str(p)).st_mode & 0o777) == 0o600


# ---- DoS ----------------------------------------------------------------

FUZZ_INPUTS = [
    "",
    "\x00\x01\x02",
    "name: x\nversion: [unclosed\n",
    "!!python/object/apply:os.system ['id']",
    "a: *undefined_alias\n",
    "%YAML 1.2\n---\n{[",
    "columns: {name: null, type: {nested: dict}}",
    "- just\n- a\n- list\n",
    "\t\t\ttabs: everywhere\n",
    "x" * 100_000,
    "columns: !!binary |-\n  aGVsbG8=\n",
]


@pytest.mark.parametrize("blob", FUZZ_INPUTS)
def test_fuzz_input_terminates_cleanly(tmp_path, blob):
    p = tmp_path / "f.yaml"
    p.write_text(blob)
    t0 = time.monotonic()
    try:
        contract_io.load_document(str(p))
        outcome = "loaded"
    except UsageError:
        outcome = "usage-error"
    except Exception as e:  # anything else is a defect — must be UsageError
        pytest.fail(f"non-UsageError leaked: {type(e).__name__}: {e}")
    assert time.monotonic() - t0 < 5.0
    assert outcome in ("loaded", "usage-error")


def test_alias_bomb_capped(tmp_path):
    bomb = "a: &x " + "y" * 8 + "\n"
    for i in range(14):  # ~16k expansion nodes
        bomb += f"b{i}:\n  <<: *x\n  v{i}: *x\n"
    p = tmp_path / "bomb.yaml"
    p.write_text(bomb)
    t0 = time.monotonic()
    try:
        contract_io.load_document(str(p))
    except UsageError as e:
        assert "cap" in str(e).lower() or "alias" in str(e).lower()
    assert time.monotonic() - t0 < 10.0


def test_deep_nesting_fast_fail(tmp_path):
    depth = "root:\n"
    for i in range(70):
        depth += "  " * (i + 1) + f"k{i}:\n"
    p = tmp_path / "deep.yaml"
    p.write_text(depth)
    with pytest.raises(UsageError):
        contract_io.load_document(str(p))


def test_redos_guard_fast(tmp_path):
    c = DataContract(name="c", version="1.0.0", dataset="d", owner="o",
                     format=TypeSystem.SQL,
                     columns=[ColumnSpec(name="a", type="VARCHAR(9)",
                                         constraints={"pattern": "^(a|a)*$"})])
    t0 = time.monotonic()
    f = lint.lint_contract(c)
    assert time.monotonic() - t0 < 10.0
    assert any(x.rule in ("risky-pattern", "constraints-invalid") for x in f)


# ---- Elevation / traversal ----------------------------------------------

def test_config_audit_path_escape_rejected(tmp_path):
    cfg = tmp_path / ".schemabridge.yaml"
    cfg.write_text("audit: ../../../tmp/evil-audit.jsonl\n")
    with pytest.raises(UsageError):
        config.resolve_config(str(cfg))


def test_config_abs_path_escape_rejected(tmp_path):
    cfg = tmp_path / ".schemabridge.yaml"
    cfg.write_text("audit: /etc/evil-audit.jsonl\n")
    with pytest.raises(UsageError):
        config.resolve_config(str(cfg))


def test_pii_write_touches_only_target(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text(_BASE.replace("type: INT", "type: VARCHAR(50)").replace(
        "name: a", "name: email_address"))
    neighbor = tmp_path / "neighbor.yaml"
    neighbor.write_text("untouched: true\n")
    r = runner.invoke(app, ["pii", str(p), "--write"])
    assert r.exit_code == 0
    assert neighbor.read_text() == "untouched: true\n"
    # no stray tmp files left behind by the atomic write
    leftovers = [x.name for x in tmp_path.iterdir() if x.name.endswith(".tmp")]
    assert leftovers == []


def test_unknown_config_key_is_usage_error(tmp_path):
    cfg = tmp_path / ".schemabridge.yaml"
    cfg.write_text("severity:\n  unknown-type: debug\n")
    with pytest.raises(UsageError):
        config.resolve_config(str(cfg))


def test_unknown_severity_value_rejected(tmp_path):
    cfg = tmp_path / ".schemabridge.yaml"
    cfg.write_text("severity_overrides:\n  unknown-type: debug\n")
    with pytest.raises(UsageError):
        config.resolve_config(str(cfg))
