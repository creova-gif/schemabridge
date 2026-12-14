"""Loader tests: validation, marks, caps, round-trip write."""

import os
import pytest

from schemabridge import contract_io
from conftest import FIXTURES


def test_load_valid():
    c, marks, doc = contract_io.load_contract(os.path.join(FIXTURES, "old.yaml"))
    assert c.name == "orders-contract"
    assert marks.get("columns.0.name") is not None
    line, col = marks.get("columns.0.name")
    assert line >= 1 and col >= 1


def test_strict_unknown_key(write_contract):
    p = write_contract("""name: x
version: 1.0.0
dataset: d
owner: o
format: sql
bogus: true
columns: []
""")
    with pytest.raises(contract_io.UsageError) as e:
        contract_io.load_contract(p)
    assert e.value.mark is not None  # carries a line mark for path:line output


def test_missing_file(write_contract):
    with pytest.raises(contract_io.UsageError):
        contract_io.load_contract("/nonexistent/contract.yaml")


def test_depth_cap(write_contract):
    deep = "x: " * 80 + "1\n"
    # build nested YAML: a: {b: {c: ...}}
    nested = "root:\n"
    indent = "  "
    for i in range(70):
        nested += indent * (i + 1) + f"k{i}:\n"
    p = write_contract(nested)
    with pytest.raises(contract_io.UsageError) as e:
        contract_io.load_document(p)
    assert "depth" in str(e.value)


def test_size_cap(write_contract, tmp_path):
    p = tmp_path / "big.yaml"
    p.write_bytes(b"a: " + b"x" * (contract_io.MAX_FILE_BYTES + 1))
    with pytest.raises(contract_io.UsageError) as e:
        contract_io.load_document(str(p))
    assert "exceeds cap" in str(e.value)


def test_round_trip_preserves_comments(write_contract):
    src = """name: x  # keep me
version: 1.0.0
dataset: d
owner: o
format: sql
columns:
  - name: id  # pk comment
    type: INT
"""
    p = write_contract(src)
    c, marks, doc = contract_io.load_contract(p)
    contract_io.write_atomic(p, doc)
    out = open(p).read()
    assert "keep me" in out and "pk comment" in out


def test_write_atomic_failure_leaves_original(write_contract, tmp_path, monkeypatch):
    p = write_contract("""name: x
version: 1.0.0
dataset: d
owner: o
format: sql
columns:
  - name: id
    type: INT
""")
    c, _, doc = contract_io.load_contract(p)
    orig = open(p).read()

    import tempfile
    def boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(tempfile, "mkstemp", boom)
    with pytest.raises(OSError):
        contract_io.write_atomic(p, doc)
    assert open(p).read() == orig
