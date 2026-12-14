"""Report renderers: text table, JSON, SARIF 2.1.0.

Output is deterministic: findings arrive pre-sorted by path; no timestamps
are emitted unless the caller passes them in.
"""

from __future__ import annotations

import json
from typing import Optional

from .models import DiffReport, Finding, LintFinding, PiiTag, Verdict

TOOL_NAME = "schemabridge"
TOOL_VERSION = "0.1.0"
SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"

_SARIF_LEVEL = {"BREAKING": "error", "WARNING": "warning", "SAFE": "note",
                "error": "error", "warning": "warning", "info": "note"}


def _finding_json(f: Finding) -> dict:
    d = {"path": f.path, "kind": f.kind, "severity": f.severity, "message": f.message}
    for k in ("before", "after", "reason", "rule", "overridden", "policy", "heuristic"):
        v = getattr(f, k, None)
        if v is not None:
            d[k] = v
    return d


def diff_text(report: DiffReport) -> str:
    lines = [f"schemabridge diff: {report.old_name} {report.old_version} -> {report.new_name} {report.new_version} [{report.format.value}]"]
    if not report.findings:
        lines.append("  (no changes)")
    for f in report.findings:
        loc = f"{f.path}: " if f.path else ""
        lines.append(f"  {f.severity:<8} {loc}{f.message}")
        if f.heuristic:
            lines.append(f"           heuristic={f.heuristic}")
    lines.append(f"verdict: {report.verdict.value}")
    return "\n".join(lines)


def diff_json(report: DiffReport) -> str:
    return json.dumps({
        "tool": TOOL_NAME, "tool_version": TOOL_VERSION,
        "old": {"name": report.old_name, "version": report.old_version},
        "new": {"name": report.new_name, "version": report.new_version},
        "format": report.format.value,
        "verdict": report.verdict.value,
        "findings": [_finding_json(f) for f in report.findings],
    }, indent=2, sort_keys=True)


def _sarif_rule(kind: str) -> dict:
    return {"id": kind, "name": kind, "shortDescription": {"text": kind.replace("_", " ")}}


def diff_sarif(report: DiffReport, artifact: str = "contract.yaml") -> str:
    rules = {f.kind: _sarif_rule(f.kind) for f in report.findings}
    results = [{
        "ruleId": f.kind,
        "level": _SARIF_LEVEL.get(f.severity, "note"),
        "message": {"text": f"{f.path}: {f.message}" if f.path else f.message},
        "locations": [{"physicalLocation": {"artifactLocation": {"uri": artifact}}}],
    } for f in report.findings]
    return json.dumps({
        "version": "2.1.0", "$schema": SARIF_SCHEMA,
        "runs": [{
            "tool": {"driver": {"name": TOOL_NAME, "version": TOOL_VERSION,
                                "rules": list(rules.values())}},
            "results": results,
            "columnKind": "utf16CodeUnits",
        }],
    }, indent=2)


def lint_text(findings: list[LintFinding], path: str) -> str:
    lines = [f"schemabridge lint: {path}"]
    if not findings:
        lines.append("  (clean)")
    for f in findings:
        tag = f.severity.value.upper()
        mark = " [overridden]" if f.overridden else ""
        lines.append(f"  {tag:<8} {f.path}: {f.rule}: {f.message}{mark}")
    return "\n".join(lines)


def lint_json(findings: list[LintFinding], path: str) -> str:
    return json.dumps({"tool": TOOL_NAME, "tool_version": TOOL_VERSION, "file": path,
                       "findings": [f.model_dump(mode="json") for f in findings]},
                      indent=2, sort_keys=True)


def lint_sarif(findings: list[LintFinding], artifact: str) -> str:
    rules = {f.rule: _sarif_rule(f.rule) for f in findings}
    results = [{
        "ruleId": f.rule,
        "level": _SARIF_LEVEL.get(f.severity.value, "warning"),
        "message": {"text": f"{f.path}: {f.message}"},
        "locations": [{"physicalLocation": {"artifactLocation": {"uri": artifact}}}],
    } for f in findings]
    return json.dumps({"version": "2.1.0", "$schema": SARIF_SCHEMA,
                       "runs": [{"tool": {"driver": {"name": TOOL_NAME, "version": TOOL_VERSION,
                                                    "rules": list(rules.values())}},
                                 "results": results, "columnKind": "utf16CodeUnits"}]}, indent=2)


def pii_text(tags: list[PiiTag], path: str) -> str:
    lines = [f"schemabridge pii: {path}"]
    if not tags:
        lines.append("  (no PII detected)")
    for t in tags:
        declared = f" (declared: {t.declared})" if t.declared else ""
        lines.append(f"  {t.category.value:<9} {t.path}  pattern={t.pattern}{declared}")
    return "\n".join(lines)


def pii_json(tags: list[PiiTag], path: str) -> str:
    return json.dumps({"tool": TOOL_NAME, "tool_version": TOOL_VERSION, "file": path,
                       "findings": [t.model_dump(mode="json") for t in tags]},
                      indent=2, sort_keys=True)
