"""Single authority for the nested column-path grammar (eng d-paths).

Grammar (pinned by the plan and docs/path-grammar.md):

- ``parent.child``      struct field ``child`` of column ``parent``
- ``items[].field``     field of an ARRAY column's element
- ``values[].field``    field of a MAP column's value

Column names must match ``[A-Za-z_][A-Za-z0-9_-]*`` (enforced by lint), so
paths never need escaping. Every module that emits or consumes paths goes
through ``emit``/``parse`` — diff, lint, pii, report and SARIF included.

Also hosts ``rename-v1`` (eng d16): Jaro-Winkler similarity over normalized
names. The heuristic version string is emitted on each rename finding so a
future algorithm change is a visible report change, not silent verdict drift.
"""

from __future__ import annotations

import re

RENAME_HEURISTIC = "rename-v1"
RENAME_THRESHOLD = 0.8

_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")

Seg = tuple[str, str]  # ("field", name) | ("items", "") | ("values", "")


def emit(segs: list[Seg]) -> str:
    """Render segments to a path string."""
    out: list[str] = []
    for kind, name in segs:
        if kind == "field":
            out.append(name)
        elif kind in ("items", "values"):
            out.append(f"{kind}[]")
        else:  # pragma: no cover - defensive
            raise ValueError(f"bad segment kind {kind!r}")
    return ".".join(out)


def parse(path: str) -> list[Seg]:
    """Parse a path string back into segments. Raises ValueError on bad input."""
    segs: list[Seg] = []
    for part in path.split("."):
        if part in ("items[]", "values[]"):
            segs.append((part[:-2], ""))
        elif _NAME_RE.match(part):
            segs.append(("field", part))
        else:
            raise ValueError(f"bad path segment {part!r} in {path!r}")
    if not segs or segs[0][0] != "field":
        raise ValueError(f"path must start with a column name: {path!r}")
    return segs


def normalize_name(name: str) -> list[str]:
    """Split a column name into lowercase tokens on '_' and camelCase."""
    tokens: list[str] = []
    for chunk in re.split(r"[_\-\s]+", name):
        tokens.extend(t.lower() for t in re.findall(r"[a-z]+|[A-Z]+(?![a-z])|[0-9]+", chunk) if t)
    return tokens


def _jaro(s: str, t: str) -> float:
    if s == t:
        return 1.0
    ls, lt = len(s), len(t)
    if not ls or not lt:
        return 0.0
    dist = max(ls, lt) // 2 - 1
    sm, tm = [False] * ls, [False] * lt
    matches = 0
    for i, ch in enumerate(s):
        lo, hi = max(0, i - dist), min(lt, i + dist + 1)
        for j in range(lo, hi):
            if not tm[j] and t[j] == ch:
                sm[i] = tm[j] = True
                matches += 1
                break
    if not matches:
        return 0.0
    k = trans = 0
    for i in range(ls):
        if sm[i]:
            while not tm[k]:
                k += 1
            if s[i] != t[k]:
                trans += 1
            k += 1
    return (matches / ls + matches / lt + (matches - trans // 2) / matches) / 3


def jaro_winkler(a: str, b: str) -> float:
    """Jaro-Winkler similarity in [0,1]; prefix boost 0.1 over 4 chars."""
    j = _jaro(a, b)
    prefix = 0
    for x, y in zip(a, b):
        if x != y or prefix == 4:
            break
        prefix += 1
    return j + prefix * 0.1 * (1 - j)


def rename_similarity(old_name: str, new_name: str) -> float:
    """rename-v1 score: JW over normalized names; max over raw + token-sorted."""
    a_raw, b_raw = old_name.lower(), new_name.lower()
    a_tok, b_tok = normalize_name(old_name), normalize_name(new_name)
    if not a_tok or not b_tok:
        return jaro_winkler(a_raw, b_raw)
    a_sorted, b_sorted = " ".join(sorted(a_tok)), " ".join(sorted(b_tok))
    a_cat, b_cat = "".join(a_tok), "".join(b_tok)
    return max(
        jaro_winkler(a_raw, b_raw),
        jaro_winkler(a_sorted, b_sorted),
        jaro_winkler(a_cat, b_cat),
    )
