"""Deterministic contract diff (plan §5.2).

Classification table:
- BREAKING: column removed; type narrowed; nullable true->false; required
  false->true; constraint tightened (enum shrink, maxLength down, pattern
  added, minLength up); type-family change; PII flag removed; required
  column added.
- WARNING: required true->false; rename candidate (rename-v1 >= 0.8,
  report-only, never suppressing the remove+add pair); PII flag added or
  category changed.
- SAFE: nullable column added; description changes; constraint loosening;
  compatible widening.

Nested diffing recurses per leaf path; a type-family change at a parent
node short-circuits the subtree into one BREAKING at the parent path
instead of a cascade of child findings. Output order is sorted by path
and carries no timestamps unless --timestamps (cli).
"""

from __future__ import annotations

from typing import Optional

from . import paths
from .models import ChangeKind, ColumnSpec, DataContract, DiffReport, Finding, PiiCategory, Verdict
from .types import Canonical, UnknownTypeError, normalize, widen

_V = {"SAFE": 0, "WARNING": 1, "BREAKING": 2}


def _record(findings: list[Finding], path: str, kind: ChangeKind, severity: str,
            message: str, before: Optional[str] = None, after: Optional[str] = None,
            reason: Optional[str] = None, heuristic: Optional[str] = None) -> None:
    findings.append(Finding(path=path, kind=kind.value, severity=severity, message=message,
                            before=before, after=after, reason=reason, heuristic=heuristic))


def _constraints_diff(path: str, old: ColumnSpec, new: ColumnSpec, findings: list[Finding]) -> None:
    oc, nc = old.constraints, new.constraints
    if oc == nc:
        return
    def changed(name: str, o, n) -> None:
        if o == n:
            return
        # tightening: enum shrink, maxLength down, minLength up, pattern added
        tightened = False
        if name == "enum" and o is not None and n is not None:
            tightened = set(n) < set(o) or bool(set(o) - set(n))
        elif name == "enum" and o is None and n is not None:
            tightened = True
        elif name == "max_length":
            tightened = n is not None and (o is None or n < o)
        elif name == "min_length":
            tightened = n is not None and n > (o or 0)
        elif name == "pattern":
            tightened = o is None and n is not None
        sev = "BREAKING" if tightened else "SAFE"
        _record(findings, path, ChangeKind.CONSTRAINT_CHANGED, sev,
                f"constraint {name} {'tightened' if tightened else 'loosened'}",
                before=repr(o), after=repr(n),
                reason=f"constraint {name} {'tightened' if tightened else 'loosened'}")
    for f in ("enum", "min_length", "max_length", "pattern"):
        changed(f, getattr(oc, f, None), getattr(nc, f, None))


def _pii_repr(v) -> Optional[str]:
    if v in (False, None):
        return None
    if isinstance(v, PiiCategory):
        return v.value
    if v is True:
        return "pii"
    return str(v)


def _pii_diff(path: str, old: ColumnSpec, new: ColumnSpec, findings: list[Finding]) -> None:
    o, n = _pii_repr(old.pii), _pii_repr(new.pii)
    if o == n:
        return
    if o and not n:
        _record(findings, path, ChangeKind.PII_CHANGED, "BREAKING",
                f"PII flag removed ({o} -> none)", before=o, after=None,
                reason="PII removal silently unmasks previously tagged data")
    elif not o and n:
        _record(findings, path, ChangeKind.PII_CHANGED, "WARNING",
                f"PII flag added (none -> {n})", before=None, after=n,
                reason="downstream masking must act on the new tag")
    else:
        _record(findings, path, ChangeKind.PII_CHANGED, "WARNING",
                f"PII category changed ({o} -> {n})", before=o, after=n,
                reason="downstream must reclassify masked data")


def _children(col: ColumnSpec) -> list[tuple[paths.Seg, ColumnSpec]]:
    out: list[tuple[paths.Seg, ColumnSpec]] = []
    if col.fields:
        out.extend((("field", c.name), c) for c in col.fields)
    if col.items:
        out.append((("items", ""), col.items))
    if col.values:
        out.append((("values", ""), col.values))
    return out


def _compare(segs: list[paths.Seg], old: ColumnSpec, new: ColumnSpec,
             system, findings: list[Finding]) -> None:
    path = paths.emit(segs)
    try:
        ca = normalize(old.type, system)
        cb = normalize(new.type, system)
    except UnknownTypeError as e:
        _record(findings, path, ChangeKind.TYPE_CHANGED, "BREAKING",
                f"type cannot be resolved ({e})", before=old.type, after=new.type,
                reason="unknown type name — lint would flag this contract")
        return
    w = widen(ca, cb)
    if w is None:
        _record(findings, path, ChangeKind.TYPE_CHANGED, "BREAKING",
                f"type family changed ({old.type} -> {new.type})",
                before=old.type, after=new.type,
                reason="type-system family change")
        return  # short-circuit: subtree collapses into this finding
    if w == "narrowed":
        _record(findings, path, ChangeKind.TYPE_CHANGED, "BREAKING",
                f"type narrowed ({old.type} -> {new.type})", before=old.type, after=new.type,
                reason="narrowing rejects previously valid values")
    elif w == "widened":
        _record(findings, path, ChangeKind.TYPE_CHANGED, "SAFE",
                f"type widened ({old.type} -> {new.type})", before=old.type, after=new.type,
                reason="compatible widening")
    if old.nullable != new.nullable:
        if old.nullable and not new.nullable:
            _record(findings, path, ChangeKind.NULLABLE_CHANGED, "BREAKING",
                    "nullable true->false", before="true", after="false",
                    reason="producers emitting nulls break")
        else:
            _record(findings, path, ChangeKind.NULLABLE_CHANGED, "SAFE",
                    "nullable false->true", before="false", after="true",
                    reason="contract relaxed")
    if old.required != new.required:
        if not old.required and new.required:
            _record(findings, path, ChangeKind.REQUIRED_CHANGED, "BREAKING",
                    "required false->true", before="false", after="true",
                    reason="consumers must now supply the column")
        else:
            _record(findings, path, ChangeKind.REQUIRED_CHANGED, "WARNING",
                    "required true->false", before="true", after="false",
                    reason="contract weakening — producers may drop a field consumers may read")
    _constraints_diff(path, old, new, findings)
    _pii_diff(path, old, new, findings)
    if old.description != new.description:
        _record(findings, path, ChangeKind.CONSTRAINT_CHANGED, "SAFE",
                "description changed", reason="documentation only")
    # recurse children (parent types compatible)
    new_kids = {seg: c for seg, c in _children(new)}
    for seg, ocol in _children(old):
        if seg in new_kids:
            _compare(segs + [seg], ocol, new_kids.pop(seg), system, findings)
        else:
            _record(findings, paths.emit(segs + [seg]),
                    ChangeKind.COLUMN_REMOVED, "BREAKING", f"{_seg_desc(seg)} removed",
                    reason="removed column breaks consumers reading it")
    for seg, ncol in new_kids.items():
        _record(findings, paths.emit(segs + [seg]),
                ChangeKind.COLUMN_ADDED, _added_sev(ncol),
                f"{_seg_desc(seg)} added" + (" (required)" if ncol.required else ""),
                reason="required column added" if ncol.required else "column added")


def _seg_desc(seg: paths.Seg) -> str:
    return {"field": "column", "items": "array element", "values": "map value"}[seg[0]]


def _added_sev(col: ColumnSpec) -> str:
    return "BREAKING" if col.required else "SAFE"


def _top_level(old: DataContract, new: DataContract, findings: list[Finding]) -> None:
    old_map = {c.name: c for c in old.columns}
    new_map = {c.name: c for c in new.columns}
    removed: list[ColumnSpec] = []
    added: list[ColumnSpec] = []
    for name, oc in old_map.items():
        if name in new_map:
            _compare([("field", name)], oc, new_map[name], old.format, findings)
        else:
            removed.append(oc)
            _record(findings, name, ChangeKind.COLUMN_REMOVED, "BREAKING",
                    "column removed", reason="removed column breaks consumers reading it")
    for name, nc in new_map.items():
        if name not in old_map:
            added.append(nc)
            _record(findings, name, ChangeKind.COLUMN_ADDED, _added_sev(nc),
                    "column added" + (" (required)" if nc.required else ""),
                    reason="required column added" if nc.required else "nullable column added")
    # rename candidates: removed+added pair at similarity >= 0.8
    for oc in removed:
        best, best_s = None, 0.0
        for nc in added:
            s = paths.rename_similarity(oc.name, nc.name)
            if s > best_s:
                best, best_s = nc, s
        if best is not None and best_s >= paths.RENAME_THRESHOLD:
            _record(findings, best.name, ChangeKind.RENAME_CANDIDATE, "WARNING",
                    f"possible rename {oc.name} -> {best.name} (similarity {best_s:.2f})",
                    before=oc.name, after=best.name, heuristic=paths.RENAME_HEURISTIC,
                    reason="rename heuristic; underlying remove+add findings stand")


def diff_contracts(old: DataContract, new: DataContract) -> DiffReport:
    findings: list[Finding] = []
    _top_level(old, new, findings)
    if old.version != new.version:
        findings.append(Finding(path="", kind=ChangeKind.NOTE.value, severity="SAFE",
                                message=f"version {old.version} -> {new.version}",
                                before=old.version, after=new.version,
                                reason="informational; never affects verdict"))
    findings.sort(key=lambda f: f.path)
    worst = max((_V[f.severity] for f in findings), default=0)
    return DiffReport(
        old_name=old.name, new_name=new.name,
        old_version=old.version, new_version=new.version,
        format=old.format, findings=findings,
        verdict=Verdict(["SAFE", "WARNING", "BREAKING"][worst]),
    )
