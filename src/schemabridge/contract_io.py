"""Contract YAML load/save (eng d15).

ruamel.yaml in round-trip mode serves both halves of the error contract:
reads carry ``.lc`` line/col marks so validation errors can print
``path:line``, and the same document preserves comments/key order for
``pii --write``. PyYAML ``safe_load`` could satisfy neither.

Pinned caps (eng d21): file <= 5 MiB, YAML nesting depth <= 64, total nodes
<= 200k, alias expansions <= 10k. Violations are usage errors naming the
breached cap — never a hang or OOM.
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from typing import Any, Optional

from pydantic import ValidationError
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq

from .models import DataContract

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_DEPTH = 64
MAX_NODES = 200_000
MAX_ALIAS_EXPANSIONS = 10_000


class UsageError(Exception):
    """An exit-3 error; `mark` is (line, col) when known."""

    def __init__(self, message: str, mark: Optional[tuple[int, int]] = None):
        self.mark = mark
        super().__init__(message)


@dataclass
class Marks:
    """YAML key path -> (line, col) of the key token."""

    table: dict[str, tuple[int, int]]

    def get(self, path: str) -> Optional[tuple[int, int]]:
        if path in self.table:
            return self.table[path]
        # walk up to the nearest marked ancestor
        parts = path.split(".")
        for i in range(len(parts) - 1, 0, -1):
            hit = self.table.get(".".join(parts[:i]))
            if hit:
                return hit
        return None


def _yaml() -> YAML:
    y = YAML(typ="rt", pure=True)
    y.allow_duplicate_keys = False
    return y


def _check_caps(doc: Any) -> None:
    nodes = 0

    def walk(node: Any, depth: int) -> None:
        nonlocal nodes
        if depth > MAX_DEPTH:
            raise UsageError(f"YAML nesting depth exceeds cap {MAX_DEPTH}")
        nodes += 1
        if nodes > MAX_NODES:
            raise UsageError(f"YAML node count exceeds cap {MAX_NODES}")
        if nodes > MAX_ALIAS_EXPANSIONS and _shared(node):
            raise UsageError(f"YAML alias expansions exceed cap {MAX_ALIAS_EXPANSIONS}")
        if isinstance(node, dict):
            for k, v in node.items():
                walk(k, depth + 1)
                walk(v, depth + 1)
        elif isinstance(node, (list, tuple)):
            for v in node:
                walk(v, depth + 1)

    seen: set[int] = set()

    def _shared(node: Any) -> bool:
        if isinstance(node, (dict, list)):
            if id(node) in seen:
                return True
            seen.add(id(node))
        return False

    walk(doc, 0)


def _collect_marks(node: Any, prefix: str, out: dict[str, tuple[int, int]]) -> None:
    if isinstance(node, CommentedMap):
        for k in node.keys():
            try:
                line, col = node.lc.key(k)
            except Exception:
                continue
            p = f"{prefix}.{k}" if prefix else str(k)
            out[p] = (line + 1, col + 1)
            _collect_marks(node[k], p, out)
    elif isinstance(node, CommentedSeq):
        for i, v in enumerate(node):
            p = f"{prefix}.{i}" if prefix else str(i)
            try:
                line, col = node.lc.item(i)
                out[p] = (line + 1, col + 1)
            except Exception:
                pass
            _collect_marks(v, p, out)


def load_document(path: str) -> tuple[Any, Marks]:
    """Load a YAML file into a round-trip document with cap enforcement."""
    try:
        size = os.path.getsize(path)
    except OSError as e:
        raise UsageError(f"cannot read {path}: {e.strerror or e}")
    if size > MAX_FILE_BYTES:
        raise UsageError(f"{path}: input file {size} bytes exceeds cap {MAX_FILE_BYTES}")
    try:
        with open(path, "rb") as fh:
            doc = _yaml().load(fh)
    except UsageError:
        raise
    except Exception as e:
        raise UsageError(f"{path}: YAML parse error: {e}")
    _check_caps(doc)
    marks: dict[str, tuple[int, int]] = {}
    _collect_marks(doc, "", marks)
    return doc, Marks(marks)


def _plain(node: Any) -> Any:
    if isinstance(node, dict):
        return {str(k): _plain(v) for k, v in node.items()}
    if isinstance(node, (list, tuple)):
        return [_plain(v) for v in node]
    return node


def load_contract(path: str) -> tuple[DataContract, Marks, Any]:
    """Load + strictly validate a contract. Returns (contract, marks, rt doc)."""
    doc, marks = load_document(path)
    try:
        contract = DataContract.model_validate(_plain(doc))
    except ValidationError as e:
        err = e.errors()[0]
        loc = ".".join(str(p) for p in err["loc"])
        mark = marks.get(loc)
        raise UsageError(
            f"{loc or 'document'}: {err['msg']} (got {err.get('input')!r}, expected {err['type']})",
            mark=mark,
        )
    return contract, marks, doc


def write_atomic(path: str, doc: Any) -> None:
    """Atomically write a round-trip document next to `path` then rename.

    A mid-write failure leaves the original untouched.
    """
    fd, tmp = tempfile.mkstemp(prefix=os.path.basename(path) + ".", suffix=".tmp", dir=os.path.dirname(path) or ".")
    try:
        with os.fdopen(fd, "wb") as fh:
            _yaml().dump(doc, fh)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
