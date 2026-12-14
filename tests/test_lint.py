"""Lint rule tests."""

from schemabridge import lint
from schemabridge.models import ColumnSpec, DataContract, LintSeverity, TypeSystem


def _c(cols, version="1.0.0"):
    return DataContract(name="c", version=version, dataset="d", owner="o",
                        format=TypeSystem.SQL, columns=cols)


def test_unknown_type_is_error():
    c = _c([ColumnSpec(name="a", type="WIBBLE")])
    f = lint.lint_contract(c)
    assert any(x.rule == "unknown-type" and x.severity == LintSeverity.ERROR for x in f)


def test_bad_name_is_error():
    c = _c([ColumnSpec(name="2bad!", type="INT")])
    f = lint.lint_contract(c)
    assert any(x.rule == "invalid-name" and x.severity == LintSeverity.ERROR for x in f)


def test_duplicate_column_error():
    c = _c([ColumnSpec(name="a", type="INT"), ColumnSpec(name="a", type="INT")])
    assert any(x.rule == "duplicate-column" for x in lint.lint_contract(c))


def test_container_shape():
    c = _c([ColumnSpec(name="s", type="struct")])
    assert any(x.rule == "container-shape" for x in lint.lint_contract(c))
    c2 = _c([ColumnSpec(name="a", type="INT", fields=[ColumnSpec(name="x", type="INT")])])
    assert any(x.rule == "container-shape" for x in lint.lint_contract(c2))


def test_version_format_warning():
    assert any(x.rule == "version-format" for x in lint.lint_contract(_c([], version="v1")))


def test_severity_override_marks_overridden():
    c = _c([ColumnSpec(name="a", type="WIBBLE")])
    f = lint.lint_contract(c, overrides={"unknown-type": LintSeverity.WARNING})
    r = [x for x in f if x.rule == "unknown-type"][0]
    assert r.severity == LintSeverity.WARNING and r.overridden is True


def test_redos_pattern_flagged():
    c = _c([ColumnSpec(name="a", type="VARCHAR(10)",
                       constraints={"pattern": "^(a|a)*$"})])
    f = lint.lint_contract(c)
    assert any(x.rule in ("risky-pattern", "constraints-invalid") for x in f)


def test_min_gt_max_flagged():
    c = _c([ColumnSpec(name="a", type="VARCHAR(10)",
                       constraints={"min_length": 5, "max_length": 2})])
    assert any(x.rule == "constraints-invalid" for x in lint.lint_contract(c))
