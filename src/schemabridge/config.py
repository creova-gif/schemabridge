"""Config loading and discovery.

Resolution order (first hit wins):
1. ``--config <path>`` (explicit — missing file is a usage error)
2. ``SCHEMABRIDGE_CONFIG`` env var
3. Discovery: walk up from the *cwd*; at each directory look for
   ``.schemabridge.yaml`` / ``.schemabridge.yml``. The walk stops after
   checking the first directory containing ``.git`` or
   ``pyproject.toml`` — it never continues to the filesystem root.

Schema (strict — unknown keys are usage errors):

    severity_overrides: {rule-or-pii-pattern: warning|error}
    pii_patterns:       {category: regex}
    audit:              <path>   # enables the hash-chained audit log

The config-supplied audit path is confined to the config file's own
directory tree — a config pointing the log outside its root is rejected
(eng d-audit). An absolute `--audit` CLI path is the operator's choice
and is not confined.
"""

from __future__ import annotations

import os
from typing import Optional

from pydantic import BaseModel, ConfigDict, ValidationError
from ruamel.yaml import YAML

from .contract_io import UsageError
from .models import LintSeverity

_CONFIG_NAMES = (".schemabridge.yaml", ".schemabridge.yml")
_STOP_MARKERS = (".git", "pyproject.toml")


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid")
    severity_overrides: dict[str, LintSeverity] = {}
    pii_patterns: dict[str, str] = {}
    audit: Optional[str] = None
    source_path: Optional[str] = None  # set post-load, not a config key


def _parse(path: str) -> Config:
    try:
        with open(path, "rb") as fh:
            data = YAML(typ="safe").load(fh)
    except Exception as e:
        raise UsageError(f"{path}: config parse error: {e}")
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise UsageError(f"{path}: config root must be a mapping")
    try:
        cfg = Config.model_validate(data)
    except ValidationError as e:
        err = e.errors()[0]
        loc = ".".join(str(p) for p in err["loc"]) or "root"
        raise UsageError(f"{path}: config key {loc}: {err['msg']}")
    cfg.source_path = path
    _confine_audit(cfg)
    return cfg


def _confine_audit(cfg: Config) -> None:
    """Audit paths from config must stay under the config file's directory."""
    if cfg.audit is None or cfg.source_path is None:
        return
    root = os.path.dirname(os.path.abspath(cfg.source_path))
    ap = cfg.audit
    resolved = ap if os.path.isabs(ap) else os.path.normpath(os.path.join(root, ap))
    if os.path.commonpath([root, os.path.abspath(resolved)]) != root:
        raise UsageError(
            f"{cfg.source_path}: audit path {ap!r} escapes the config directory {root!r} "
            "— config-supplied audit paths must stay under the config root")
    cfg.audit = resolved


def _discover(start_dir: str) -> Optional[str]:
    """Walk up from start_dir. Check each dir for a config file; the walk
    stops after checking a directory containing .git or pyproject.toml —
    it never ascends past the project anchor to the filesystem root."""
    d = os.path.abspath(start_dir)
    while True:
        for name in _CONFIG_NAMES:
            cand = os.path.join(d, name)
            if os.path.isfile(cand):
                return cand
        if any(os.path.exists(os.path.join(d, m)) for m in _STOP_MARKERS):
            return None
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def resolve_config(explicit: Optional[str], anchor: Optional[str] = None) -> Optional[Config]:
    """anchor is accepted for callers passing a path context; discovery
    itself is anchored at the cwd per the plan's stop-rule."""
    env = os.environ.get("SCHEMABRIDGE_CONFIG")
    if explicit:
        if not os.path.isfile(explicit):
            raise UsageError(f"config file not found: {explicit}")
        return _parse(explicit)
    if env:
        if not os.path.isfile(env):
            raise UsageError(f"SCHEMABRIDGE_CONFIG points at missing file: {env}")
        return _parse(env)
    found = _discover(anchor or os.getcwd())
    if found:
        return _parse(found)
    return None
