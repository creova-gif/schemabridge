"""Contract lint rules.

Default severities (pinned in the plan):
- error:   unknown-type, invalid-name, duplicate-column, container-shape
- warning: version-format, undocumented-column, constraints-invalid,
           risky-pattern (ReDoS-suspect regex)

Config `severity` overrides may remap lint/PII severities in either
direction — diff change-kind severities are never overridable. Overridden
findings are marked `overridden: true` so CI cannot silently hide them.

User constraint patterns are compiled with the third-party `regex` module
and exercised against probes under a 50ms timeout (eng ReDoS guard) —
a catastrophic pattern is a lint finding, not a hang.
"""

from __future__ import annotations

import re
from typing import Optional

import regex as regex_mod

from . import paths
from .models import ColumnSpec, DataContract, LintFinding, LintSeverity, TypeSystem
from .types import UnknownTypeError, normalize

_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.\-]+)?$")
_CONTAINERS = {"struct", "array", "map"}
_REGEX_TIMEOUT = 0.05  # seconds

DEFAULT_SEVERITIES: dict[str, LintSeverity] = {
    "unknown-type": LintSeverity.ERROR,
    "invalid-name": LintSeverity.ERROR,
    "duplicate-column": LintSeverity.ERROR,
    "container-shape": LintSeverity.ERROR,
    "version-format": LintSeverity.WARNING,
    "undocumented-column": LintSeverity.WARNING,
    "constraints-invalid": LintSeverity.WARNING,
    "risky-pattern": LintSeverity.WARNING,
}


def _family_or_none(type_name: str, system: TypeSystem) -> Optional[str]:
    try:
        return normalize(type_name, system).family
    except UnknownTypeError:
        return None


def _check_pattern(pat: str) -> Optional[str]:
    """Return a reason string if the pattern is uncompilable or ReDoS-suspect."""
    try:
        rx = regex_mod.compile(pat)
    except Exception as e:
        return f"invalid regex ({e})"
    probes = ["a" * 64 + "!", "a" * 64 + "b", "x" * 128,
              "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaab", "ab" * 32 + "c"]
    for probe in probes:
        try:
            rx.search(probe, timeout=_REGEX_TIMEOUT)
        except TimeoutError:
            return "regex exceeded 50ms on a probe — possible ReDoS"
    return None


def lint_contract(contract: DataContract,
                  overrides: Optional[dict[str, LintSeverity]] = None) -> list[LintFinding]:
    findings: list[LintFinding] = []
    overrides = overrides or {}

    def emit(path: str, rule: str, message: str) -> None:
        default = DEFAULT_SEVERITIES[rule]
        sev = overrides.get(rule, default)
        findings.append(LintFinding(path=path, rule=rule, severity=sev,
                                    message=message, overridden=sev != default))

    if not _SEMVER_RE.match(contract.version):
        emit("", "version-format", f"version {contract.version!r} is not semver (got {contract.version!r}, expected MAJOR.MINOR.PATCH)")

    def walk(cols: list[ColumnSpec], segs: list[paths.Seg]) -> None:
        seen: set[str] = set()
        for col in cols:
            nested = segs and segs[-1][0] in ("items", "values")
            p = paths.emit(segs) if nested else (paths.emit(segs + [("field", col.name)]) if segs else col.name)
            if not nested:
                if not _NAME_RE.match(col.name):
                    emit(p, "invalid-name", f"column name {col.name!r} must match [A-Za-z_][A-Za-z0-9_-]*")
                if col.name in seen:
                    emit(p, "duplicate-column", f"duplicate column name {col.name!r} at this level")
                seen.add(col.name)
            fam = _family_or_none(col.type, contract.format)
            if fam is None:
                emit(p, "unknown-type", f"type {col.type!r} is not a known {contract.format.value} type")
            else:
                wants = {"struct": col.fields, "array": col.items, "map": col.values}
                if fam in _CONTAINERS:
                    child_key = {"struct": "fields", "array": "items", "map": "values"}[fam]
                    if not wants[fam]:
                        emit(p, "container-shape", f"{fam} column {col.name!r} needs non-empty `{child_key}`")
                else:
                    extras = [k for k, v in wants.items() if v]
                    if extras:
                        emit(p, "container-shape", f"non-container type {col.type!r} declares {', '.join(extras)}")
            if col.description is None:
                emit(p, "undocumented-column", "column has no description")
            c = col.constraints
            if c:
                if c.min_length is not None and c.max_length is not None and c.min_length > c.max_length:
                    emit(p, "constraints-invalid", f"minLength {c.min_length} > maxLength {c.max_length}")
                if c.pattern:
                    bad = _check_pattern(c.pattern)
                    if bad:
                        emit(p, "constraints-invalid" if bad.startswith("invalid") else "risky-pattern", f"pattern {c.pattern!r}: {bad}")
            # recurse
            if col.fields:
                walk(col.fields, segs + [("field", col.name)])
            if col.items:
                walk([col.items], segs + [("items", "")])
            if col.values:
                walk([col.values], segs + [("values", "")])

    walk(contract.columns, [])
    findings.sort(key=lambda f: (f.path, f.rule))
    return findings


def has_errors(findings: list[LintFinding]) -> bool:
    return any(f.severity == LintSeverity.ERROR for f in findings)
