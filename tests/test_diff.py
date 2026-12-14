"""Golden + classification tests for the diff engine."""

import json
import os

from schemabridge import contract_io, diff, report
from schemabridge.models import DataContract, ColumnSpec, TypeSystem, Verdict

from conftest import FIXTURES, GOLDEN


def _c(cols, version="1.0.0"):
    return DataContract(name="c", version=version, dataset="d", owner="o",
                        format=TypeSystem.SQL, columns=cols)


def test_golden_diff_basic():
    old = contract_io.load_contract(os.path.join(FIXTURES, "old.yaml"))[0]
    new = contract_io.load_contract(os.path.join(FIXTURES, "new.yaml"))[0]
    rep = diff.diff_contracts(old, new)
    got = report.diff_json(rep) + "\n"
    want = open(os.path.join(GOLDEN, "diff_basic.json")).read()
    assert got == want


def test_identical_is_safe():
    old = contract_io.load_contract(os.path.join(FIXTURES, "old.yaml"))[0]
    rep = diff.diff_contracts(old, old)
    assert rep.verdict == Verdict.SAFE
    assert rep.findings == []


def test_column_removed_breaking():
    old = _c([ColumnSpec(name="a", type="INT"), ColumnSpec(name="b", type="INT")])
    new = _c([ColumnSpec(name="a", type="INT")])
    rep = diff.diff_contracts(old, new)
    kinds = {(f.path, f.severity) for f in rep.findings}
    assert ("b", "BREAKING") in kinds
    assert rep.verdict == Verdict.BREAKING


def test_nullable_added_safe_required_added_breaking():
    old = _c([ColumnSpec(name="a", type="INT")])
    new = _c([ColumnSpec(name="a", type="INT"),
              ColumnSpec(name="opt", type="INT", required=False),
              ColumnSpec(name="req", type="INT", required=True)])
    rep = diff.diff_contracts(old, new)
    sev = {f.path: f.severity for f in rep.findings}
    assert sev["opt"] == "SAFE"
    assert sev["req"] == "BREAKING"


def test_nullable_tightening_breaking():
    old = _c([ColumnSpec(name="a", type="INT", nullable=True)])
    new = _c([ColumnSpec(name="a", type="INT", nullable=False)])
    rep = diff.diff_contracts(old, new)
    assert rep.verdict == Verdict.BREAKING


def test_required_relaxation_warning():
    old = _c([ColumnSpec(name="a", type="INT", required=True)])
    new = _c([ColumnSpec(name="a", type="INT", required=False)])
    rep = diff.diff_contracts(old, new)
    assert rep.verdict == Verdict.WARNING


def test_type_widening_safe_narrowing_breaking():
    w = diff.diff_contracts(_c([ColumnSpec(name="a", type="INT")]),
                            _c([ColumnSpec(name="a", type="BIGINT")]))
    assert w.verdict == Verdict.SAFE
    n = diff.diff_contracts(_c([ColumnSpec(name="a", type="BIGINT")]),
                            _c([ColumnSpec(name="a", type="INT")]))
    assert n.verdict == Verdict.BREAKING


def test_family_change_breaking():
    rep = diff.diff_contracts(_c([ColumnSpec(name="a", type="INT")]),
                              _c([ColumnSpec(name="a", type="VARCHAR(10)")]))
    assert rep.verdict == Verdict.BREAKING
    f = [f for f in rep.findings if f.path == "a"][0]
    assert "family" in f.message


def test_decimal_lattice():
    w = diff.diff_contracts(_c([ColumnSpec(name="a", type="DECIMAL(10,2)")]),
                            _c([ColumnSpec(name="a", type="DECIMAL(12,2)")]))
    assert w.verdict == Verdict.SAFE
    n = diff.diff_contracts(_c([ColumnSpec(name="a", type="DECIMAL(10,2)")]),
                            _c([ColumnSpec(name="a", type="DECIMAL(10,3)")]))
    assert n.verdict == Verdict.BREAKING  # int-side digits shrank 8 -> 7


def test_enum_shrink_breaking_expand_safe():
    old = _c([ColumnSpec(name="s", type="VARCHAR(8)",
                         constraints={"enum": ["a", "b", "c"]})])
    shrink = diff.diff_contracts(old, _c([ColumnSpec(name="s", type="VARCHAR(8)",
                                                    constraints={"enum": ["a", "b"]})]))
    assert shrink.verdict == Verdict.BREAKING
    grow = diff.diff_contracts(old, _c([ColumnSpec(name="s", type="VARCHAR(8)",
                                                  constraints={"enum": ["a", "b", "c", "d"]})]))
    assert grow.verdict == Verdict.SAFE


def test_rename_candidate_warns_but_pair_stands():
    old = _c([ColumnSpec(name="user_name", type="VARCHAR(10)", required=False)])
    new = _c([ColumnSpec(name="username", type="VARCHAR(10)", required=False)])
    rep = diff.diff_contracts(old, new)
    kinds = {f.kind for f in rep.findings}
    assert "rename_candidate" in kinds
    assert "column_removed" in kinds and "column_added" in kinds
    ren = [f for f in rep.findings if f.kind == "rename_candidate"][0]
    assert ren.heuristic == "rename-v1"


def test_nested_parent_family_change_short_circuits():
    old = _c([ColumnSpec(name="s", type="struct", fields=[
        ColumnSpec(name="x", type="INT"), ColumnSpec(name="y", type="INT")])])
    new = _c([ColumnSpec(name="s", type="VARCHAR(10)")])
    rep = diff.diff_contracts(old, new)
    assert len(rep.findings) == 1
    assert rep.findings[0].path == "s"
    assert rep.verdict == Verdict.BREAKING


def test_nested_leaf_diff_paths():
    old = _c([ColumnSpec(name="s", type="struct", fields=[
        ColumnSpec(name="x", type="INT")])])
    new = _c([ColumnSpec(name="s", type="struct", fields=[
        ColumnSpec(name="x", type="BIGINT")])])
    rep = diff.diff_contracts(old, new)
    assert rep.findings[0].path == "s.x"
    assert rep.verdict == Verdict.SAFE


def test_pii_added_warning_removed_breaking():
    from schemabridge.models import PiiCategory
    old = _c([ColumnSpec(name="e", type="VARCHAR(10)")])
    new = _c([ColumnSpec(name="e", type="VARCHAR(10)", pii=PiiCategory.EMAIL)])
    assert diff.diff_contracts(old, new).verdict == Verdict.WARNING
    assert diff.diff_contracts(new, old).verdict == Verdict.BREAKING


def test_sorted_deterministic_output(old_contract, new_contract):
    r1 = report.diff_json(diff.diff_contracts(old_contract, new_contract))
    r2 = report.diff_json(diff.diff_contracts(old_contract, new_contract))
    assert r1 == r2
    rep = diff.diff_contracts(old_contract, new_contract)
    paths = [f.path for f in rep.findings]
    assert paths == sorted(paths)
