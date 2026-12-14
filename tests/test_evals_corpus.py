"""Eval-corpus gate: every case's verdict must match its expectation.

This is the M3-grade deterministic check — the corpus pins the
classification contract the way golden files pin output bytes.
"""

import os

import pytest
from ruamel.yaml import YAML

from schemabridge import contract_io, diff

EVALS = os.path.join(os.path.dirname(__file__), "..", "evals")


def _cases():
    with open(os.path.join(EVALS, "cases.yaml"), "rb") as fh:
        return YAML(typ="safe").load(fh)


@pytest.mark.parametrize("case", _cases(), ids=lambda c: c["id"])
def test_eval_case_verdict(case):
    old, _m1, _d1 = contract_io.load_contract(os.path.join(EVALS, case["old"]))
    new, _m2, _d2 = contract_io.load_contract(os.path.join(EVALS, case["new"]))
    rep = diff.diff_contracts(old, new)
    assert rep.verdict.value == case["expected_verdict"], (
        f"{case['id']} ({case['description']}): "
        f"expected {case['expected_verdict']}, got {rep.verdict.value}\n"
        + "\n".join(f"  {f.severity} {f.path}: {f.message}" for f in rep.findings))
    if "rename_expected" in case:
        has_rename = any(f.kind == "rename_candidate" for f in rep.findings)
        assert has_rename == case["rename_expected"], (
            f"{case['id']}: rename_expected={case['rename_expected']} "
            f"but rename finding {'present' if has_rename else 'absent'}")
