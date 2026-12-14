"""schemabridge CLI (typer).

Contracts pinned by the plan — do not relax:
- exit codes: 0 clean, 1 warnings, 2 breaking/policy, 3 usage. Precedence
  inside `check`: 3 > 2 > 1 > 0.
- error contract on stderr:
  ``path:line: rule: message (got X, expected Y); fix: <cmd>``
- ``--format text|json|sarif`` is output-only (never ANSI-decorated);
  ``--json`` is an alias for ``--format json``; SARIF only on
  lint|diff|check.
- read-only by default: ``pii --write`` is the only mutating flag and it
  is atomic; ``--audit <path>`` opts into the hash-chained log.
- deterministic output: sorted findings, no timestamps unless
  ``--timestamps``; NO_COLOR / non-TTY produce identical bytes.
- diff change-kind severities are never config-overridable.
"""

from __future__ import annotations

import json as _json
import os
import sys
from datetime import datetime, timezone
from typing import Optional

import typer

from . import _ee, audit, config as config_mod, contract_io, diff as diff_mod
from . import lint as lint_mod, pii as pii_mod, report as report_mod
from .models import DiffReport, Finding, LintSeverity, TypeSystem, Verdict

app = typer.Typer(add_completion=False, no_args_is_help=True,
                  help="Lint YAML data contracts and diff schema evolutions.")

_FORMATS = ("text", "json", "sarif")


def _err(path: str, rule: str, message: str, got: str, expected: str,
         fix: str, line: Optional[int] = None) -> None:
    loc = f"{path}:{line}" if line else path
    print(f"{loc}: {rule}: {message} (got {got}, expected {expected}); fix: {fix}",
          file=sys.stderr)


def _usage(msg: str) -> int:
    print(f"schemabridge: usage error: {msg}", file=sys.stderr)
    return 3


def _resolve_format(fmt: str, json_flag: bool, sarif_ok: bool) -> tuple[Optional[str], int]:
    if json_flag and fmt != "text":
        return None, _usage("--json cannot be combined with --format")
    out = "json" if json_flag else fmt
    if out not in _FORMATS:
        return None, _usage(f"unknown format {out!r} (expected text|json|sarif)")
    if out == "sarif" and not sarif_ok:
        return None, _usage("--format sarif is only supported on lint, diff and check")
    return out, 0


def _ts(enabled: bool) -> Optional[str]:
    return datetime.now(timezone.utc).isoformat() if enabled else None


def _cfg(explicit: Optional[str]) -> Optional[config_mod.Config]:
    return config_mod.resolve_config(explicit)


def _load(path: str) -> tuple:
    try:
        return contract_io.load_contract(path)
    except contract_io.UsageError as e:
        line = e.mark[0] if e.mark else None
        _err(path, "contract-load", str(e), "invalid input", "valid contract YAML",
             "schemabridge init --force", line=line)
        raise SystemExit(3)


def _emit_diff(rep: DiffReport, fmt: str, artifact: str) -> None:
    if fmt == "json":
        print(report_mod.diff_json(rep))
    elif fmt == "sarif":
        print(report_mod.diff_sarif(rep, artifact))
    else:
        print(report_mod.diff_text(rep))


def _verdict_exit(rep: DiffReport, strict: bool) -> int:
    if rep.verdict == Verdict.BREAKING:
        return 2
    if rep.verdict == Verdict.WARNING:
        return 2 if strict else 1
    return 0


def _audit_write(path: Optional[str], event: str, payload: dict, ts: Optional[str]) -> int:
    if not path:
        return 0
    try:
        audit.record(path, event, payload, ts=ts)
    except contract_io.UsageError as e:
        print(f"schemabridge: {e}", file=sys.stderr)
        return 3
    return 0


@app.command()
def init(path: str = typer.Argument("contract.yaml"),
         dialect: str = typer.Option("sql", "--dialect",
                                     help="Type system: sql|parquet|json"),
         force: bool = typer.Option(False, "--force"),
         fmt: str = typer.Option("text", "--format"),
         json_flag: bool = typer.Option(False, "--json")) -> None:
    """Write a minimal valid contract skeleton."""
    out, rc = _resolve_format(fmt, json_flag, sarif_ok=False)
    if out is None:
        raise SystemExit(rc)
    try:
        TypeSystem(dialect)
    except ValueError:
        _err(path, "init-dialect", f"unknown dialect {dialect!r}", dialect,
             "sql|parquet|json", "schemabridge init --dialect sql")
        raise SystemExit(3)
    if os.path.exists(path) and not force:
        _err(path, "init-exists", "file already exists", path,
             "a nonexistent target", f"schemabridge init --dialect {dialect} --force {path}")
        raise SystemExit(3)
    skeleton = _skeleton(dialect)
    with open(path, "w") as fh:
        fh.write(skeleton)
    if out == "json":
        print('{"tool": "schemabridge", "written": "%s", "dialect": "%s"}' % (path, dialect))
    else:
        print(f"wrote {path} [{dialect}] — run: schemabridge check {path}")
    raise SystemExit(0)


def _skeleton(dialect: str) -> str:
    t = {"sql": "INT", "parquet": "int64", "json": "integer"}[dialect]
    s = {"sql": "VARCHAR(255)", "parquet": "string", "json": "string"}[dialect]
    return f"""name: example-contract
version: 0.1.0
dataset: example_dataset
owner: you@example.com
format: {dialect}
columns:
  - name: id
    type: {t}
    nullable: false
    required: true
    description: Primary key.
  - name: email
    type: {s}
    nullable: true
    required: false
    pii: email
    description: Contact email.
"""


@app.command()
def lint(path: str = typer.Argument(...),
         fmt: str = typer.Option("text", "--format"),
         json_flag: bool = typer.Option(False, "--json"),
         cfg_path: Optional[str] = typer.Option(None, "--config"),
         strict: bool = typer.Option(False, "--strict"),
         audit_path: Optional[str] = typer.Option(None, "--audit"),
         timestamps: bool = typer.Option(False, "--timestamps")) -> None:
    """Lint a contract file."""
    out, rc = _resolve_format(fmt, json_flag, sarif_ok=True)
    if out is None:
        raise SystemExit(rc)
    contract, _marks, _doc = _load(path)
    try:
        cfg = _cfg(cfg_path)
    except contract_io.UsageError as e:
        print(f"schemabridge: {e}", file=sys.stderr)
        raise SystemExit(3)
    findings = lint_mod.lint_contract(contract, cfg.severity_overrides if cfg else None)
    if out == "json":
        print(report_mod.lint_json(findings, path))
    elif out == "sarif":
        print(report_mod.lint_sarif(findings, path))
    else:
        print(report_mod.lint_text(findings, path))
    errs = lint_mod.has_errors(findings)
    warns = bool(findings) and not errs
    code = 2 if errs or (strict and warns) else (1 if warns else 0)
    rc = _audit_write(audit_path or (cfg.audit if cfg and cfg.audit else None),
                      "lint", {"file": path, "findings": len(findings), "exit": code},
                      _ts(timestamps))
    raise SystemExit(rc or code)


@app.command()
def pii(path: str = typer.Argument(...),
        fmt: str = typer.Option("text", "--format"),
        json_flag: bool = typer.Option(False, "--json"),
        write: bool = typer.Option(False, "--write",
                                   help="Atomically tag detected columns with pii:"),
        fail_on_pii: bool = typer.Option(False, "--fail-on-pii"),
        cfg_path: Optional[str] = typer.Option(None, "--config"),
        audit_path: Optional[str] = typer.Option(None, "--audit"),
        timestamps: bool = typer.Option(False, "--timestamps")) -> None:
    """Detect PII columns from names and descriptions."""
    out, rc = _resolve_format(fmt, json_flag, sarif_ok=False)
    if out is None:
        raise SystemExit(rc)
    contract, _marks, doc = _load(path)
    try:
        cfg = _cfg(cfg_path)
    except contract_io.UsageError as e:
        print(f"schemabridge: {e}", file=sys.stderr)
        raise SystemExit(3)
    tags = pii_mod.detect(contract, cfg.pii_patterns if cfg else None)
    written = 0
    if write:
        written = pii_mod.apply_tags(doc, tags)
        try:
            contract_io.write_atomic(path, doc)
        except OSError as e:
            _err(path, "pii-write", f"write failed: {e}", str(e), "a writable file",
                 "check file permissions")
            raise SystemExit(3)
    if out == "json":
        print(report_mod.pii_json(tags, path))
    else:
        txt = report_mod.pii_text(tags, path)
        if write:
            txt += f"\n  tagged {written} column(s) in {path}"
        print(txt)
    code = 2 if fail_on_pii and tags else 0
    rc = _audit_write(audit_path or (cfg.audit if cfg and cfg.audit else None),
                      "pii", {"file": path, "tags": len(tags), "written": written, "exit": code},
                      _ts(timestamps))
    raise SystemExit(rc or code)


@app.command()
def diff(old: str = typer.Argument(...), new: str = typer.Argument(...),
         fmt: str = typer.Option("text", "--format"),
         json_flag: bool = typer.Option(False, "--json"),
         require_version_bump: bool = typer.Option(False, "--require-version-bump"),
         strict: bool = typer.Option(False, "--strict"),
         cfg_path: Optional[str] = typer.Option(None, "--config"),
         audit_path: Optional[str] = typer.Option(None, "--audit"),
         timestamps: bool = typer.Option(False, "--timestamps")) -> None:
    """Diff two contract versions; verdict drives the exit code."""
    out, rc = _resolve_format(fmt, json_flag, sarif_ok=True)
    if out is None:
        raise SystemExit(rc)
    old_c, _m1, _d1 = _load(old)
    new_c, _m2, _d2 = _load(new)
    if old_c.format != new_c.format:
        _err(new, "cross-format-diff",
             "contracts declare different formats", f"{old_c.format.value} vs {new_c.format.value}",
             "same format", "align the format field before diffing")
        raise SystemExit(3)
    rep = diff_mod.diff_contracts(old_c, new_c)
    if require_version_bump and old_c.version == new_c.version:
        rep.findings.append(Finding(
            path="", kind="policy", severity="BREAKING", policy=True,
            message=f"--require-version-bump: version unchanged at {old_c.version}",
            reason="version-bump policy failure"))
        rep.verdict = Verdict.BREAKING
    _emit_diff(rep, out, new)
    code = _verdict_exit(rep, strict)
    try:
        cfg = _cfg(cfg_path)
    except contract_io.UsageError as e:
        print(f"schemabridge: {e}", file=sys.stderr)
        raise SystemExit(3)
    rc = _audit_write(audit_path or (cfg.audit if cfg and cfg.audit else None),
                      "diff", {"old": old, "new": new, "verdict": rep.verdict.value, "exit": code},
                      _ts(timestamps))
    raise SystemExit(rc or code)


@app.command()
def check(path: str = typer.Argument(...),
          baseline: Optional[str] = typer.Option(None, "--baseline"),
          fmt: str = typer.Option("text", "--format"),
          json_flag: bool = typer.Option(False, "--json"),
          fail_on_pii: bool = typer.Option(False, "--fail-on-pii"),
          require_version_bump: bool = typer.Option(False, "--require-version-bump"),
          strict: bool = typer.Option(False, "--strict"),
          cfg_path: Optional[str] = typer.Option(None, "--config"),
          audit_path: Optional[str] = typer.Option(None, "--audit"),
          timestamps: bool = typer.Option(False, "--timestamps")) -> None:
    """Lint + PII always; diff when --baseline is given. One gate command."""
    out, rc = _resolve_format(fmt, json_flag, sarif_ok=True)
    if out is None:
        raise SystemExit(rc)
    contract, _marks, doc = _load(path)
    try:
        cfg = _cfg(cfg_path)
    except contract_io.UsageError as e:
        print(f"schemabridge: {e}", file=sys.stderr)
        raise SystemExit(3)
    overrides = cfg.severity_overrides if cfg else None
    lints = lint_mod.lint_contract(contract, overrides)
    tags = pii_mod.detect(contract, cfg.pii_patterns if cfg else None)
    rep: Optional[DiffReport] = None
    if baseline:
        old_c, _m, _d = _load(baseline)
        if old_c.format != contract.format:
            _err(path, "cross-format-diff", "contracts declare different formats",
                 f"{old_c.format.value} vs {contract.format.value}", "same format",
                 "align the format field before diffing")
            raise SystemExit(3)
        rep = diff_mod.diff_contracts(old_c, contract)
        if require_version_bump and old_c.version == contract.version:
            rep.findings.append(Finding(
                path="", kind="policy", severity="BREAKING", policy=True,
                message=f"--require-version-bump: version unchanged at {old_c.version}",
                reason="version-bump policy failure"))
            rep.verdict = Verdict.BREAKING
    # optional ee policy overlay — silently absent without a license
    hooks = _ee.load_ee()
    if hooks:
        try:
            pack = hooks.policy_pack()
        except Exception:
            pack = {}
        if pack:
            for msg in pack.get("findings", []):
                rep = rep or DiffReport(old_name=contract.name, new_name=contract.name,
                                        old_version=contract.version, new_version=contract.version,
                                        format=contract.format, findings=[], verdict=Verdict.SAFE)
                rep.findings.append(Finding(path=str(msg.get("path", "")),
                                            kind="policy", severity="BREAKING", policy=True,
                                            message=str(msg.get("message", "ee policy")),
                                            reason="enterprise policy pack"))
            rep.verdict = Verdict.BREAKING
    if out == "sarif" and rep is not None:
        print(report_mod.diff_sarif(rep, path))
    elif out == "json":
        print(_json.dumps({"tool": "schemabridge", "file": path,
                           "lint": [f.model_dump(mode="json") for f in lints],
                           "pii": [t.model_dump(mode="json") for t in tags],
                           "diff": _json.loads(report_mod.diff_json(rep)) if rep else None},
                          indent=2, sort_keys=True))
    else:
        print(report_mod.lint_text(lints, path))
        print(report_mod.pii_text(tags, path))
        if rep is not None:
            print(report_mod.diff_text(rep))
    # exit precedence: 3 already raised; then breaking > warnings > clean
    lint_errs = lint_mod.has_errors(lints)
    lint_warns = bool(lints) and not lint_errs
    pii_flag = bool(tags)
    # severity_overrides may escalate PII findings to error (plan: overrides
    # remap lint-rule AND PII-pattern severities bidirectionally)
    pii_overridden_error = bool(overrides) and overrides.get("pii") == LintSeverity.ERROR
    breaking = (rep is not None and rep.verdict == Verdict.BREAKING) or lint_errs \
        or (pii_flag and (fail_on_pii or pii_overridden_error))
    warning = lint_warns or pii_flag or (rep is not None and rep.verdict == Verdict.WARNING)
    code = 2 if breaking else (1 if warning else 0)
    if strict and code == 1:
        code = 2
    rc = _audit_write(audit_path or (cfg.audit if cfg and cfg.audit else None),
                      "check", {"file": path, "baseline": baseline,
                                "verdict": rep.verdict.value if rep else None, "exit": code},
                      _ts(timestamps))
    raise SystemExit(rc or code)


@app.command()
def ee(feature: str = typer.Argument("status")) -> None:
    """Enterprise features (license-gated)."""
    hooks = _ee.require_ee(feature)
    print(f"schemabridge ee: {feature} available (license ok)")


def main() -> None:
    app()


if __name__ == "__main__":
    main()
