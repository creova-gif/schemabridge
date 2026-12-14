"""Config loading and discovery.

Resolution order (first hit wins):
1. ``--config <path>`` (explicit — missing file is a usage error)
2. ``SCHEMABRIDGE_CONFIG`` env var
3. Discovery: walk up from the contract file's directory to the
   filesystem root, first ``.schemabridge.yaml`` wins (stop rule: never
   crosses the filesystem boundary or the home directory upward).

Schema (strict — unknown keys are usage errors):

    rules:        {lint-rule-or-pii: warning|error}   # bidirectional remap
    pii.patterns: {category: regex}                    # extra heuristics
    audit.path:   str                                  # opt-in audit log

The audit path in config is confined to the config file's directory tree —
a config that points the log outside its own root is rejected (eng d-audit).
"""

from __future__ import annotations

import os
from typing import Optional

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator
from ruamel.yaml import YAML

from .contract_io import UsageError
from .models import LintSeverity

_CONFIG_NAMES = (".schemabridge.yaml", ".schemabridge.yml")


class PiiConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    patterns: dict[str, str] = {}


class AuditConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rules: dict[str, LintSeverity] = {}
    pii: PiiConfig = PiiConfig()
    audit: Optional[AuditConfig] = None
    source_path: Optional[str] = None  # set post-load, not a config key


def _parse(path: str) -> Config:
    try:
        with open(path, "rb") as fh:
            data = YAML(typ="safe").load(fh)
    except UsageError:
        raise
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
    ap = cfg.audit.path
    resolved = ap if os.path.isabs(ap) else os.path.normpath(os.path.join(root, ap))
    if os.path.commonpath([root, os.path.abspath(resolved)]) != root:
        raise UsageError(
            f"{cfg.source_path}: audit.path {ap!r} escapes the config directory {root!r} "
            "— config-supplied audit paths must stay under the config root")
    cfg.audit.path = resolved


def _discover(start_dir: str) -> Optional[str]:
    """Walk up from start_dir; first config file wins. Stops at fs root."""
    d = os.path.abspath(start_dir)
    while True:
        for name in _CONFIG_NAMES:
            cand = os.path.join(d, name)
            if os.path.isfile(cand):
                return cand
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def resolve_config(explicit: Optional[str], anchor: Optional[str] = None) -> Optional[Config]:
    """anchor: path to the contract file whose tree discovery starts from."""
    env = os.environ.get("SCHEMABRIDGE_CONFIG")
    if explicit:
        if not os.path.isfile(explicit):
            raise UsageError(f"config file not found: {explicit}")
        return _parse(explicit)
    if env:
        if not os.path.isfile(env):
            raise UsageError(f"SCHEMABRIDGE_CONFIG points at missing file: {env}")
        return _parse(env)
    if anchor:
        start = anchor if os.path.isdir(anchor) else os.path.dirname(os.path.abspath(anchor))
        found = _discover(start)
        if found:
            return _parse(found)
    return None
