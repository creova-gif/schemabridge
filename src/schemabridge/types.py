"""Canonical cross-system type lattice.

Type names normalize into a canonical lattice with per-system aliases
(SQL INT/BIGINT/VARCHAR..., Parquet logical types, JSON
integer/string/number/object/array). Unknown names are never silently
coerced — ``normalize`` raises ``UnknownTypeError`` so lint can flag them.

Edge rules are pinned by ADR-001 (eng d-plan):
- DECIMAL(p,s) -> DECIMAL(p',s') SAFE iff p' >= p, s' >= s, p'-s' >= p-s.
- TIMESTAMP precision widening (s -> ms -> ns) SAFE; narrowing BREAKING;
  TIMESTAMP <-> DATE is a family change.
- signed -> wider-signed SAFE; signed->unsigned and int->float are family
  changes.
- VARCHAR(n) -> STRING keeps maxLength as a *constraint*, not a type change.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from .models import TypeSystem


class UnknownTypeError(ValueError):
    def __init__(self, type_name: str, system: TypeSystem):
        self.type_name = type_name
        self.system = system
        super().__init__(f"unknown type {type_name!r} for {system.value}")


@dataclass(frozen=True)
class Canonical:
    family: str  # int|decimal|float|string|bytes|bool|timestamp|date|struct|array|map
    bits: Optional[int] = None
    signed: bool = True
    precision: Optional[int] = None   # decimal p / timestamp precision (0=s,3=ms,6=us,9=ns)
    scale: Optional[int] = None       # decimal s
    max_length: Optional[int] = None  # varchar(n) -> constraint


# (regex, family, kwargs-builder). Longest/most specific first.
_ALIAS_ROWS = [
    # ints
    (r"^(?:tinyint|int8)$", "int", {"bits": 8}),
    (r"^(?:smallint|int16|short)$", "int", {"bits": 16}),
    (r"^(?:int|integer|int32)$", "int", {"bits": 32}),
    (r"^(?:bigint|int64|long)$", "int", {"bits": 64}),
    (r"^uint8$", "int", {"bits": 8, "signed": False}),
    (r"^uint16$", "int", {"bits": 16, "signed": False}),
    (r"^uint32$", "int", {"bits": 32, "signed": False}),
    (r"^uint64$", "int", {"bits": 64, "signed": False}),
    # decimal / float
    (r"^(?:float|float32|real)$", "float", {"bits": 32}),
    (r"^(?:double|float64|double precision)$", "float", {"bits": 64}),
    # strings / bytes
    (r"^(?:string|str|text|json)$", "string", {}),
    (r"^(?:bytes|binary|bytearray|bytea)$", "bytes", {}),
    (r"^uuid$", "string", {}),
    # bool
    (r"^(?:bool|boolean)$", "bool", {}),
    # temporal
    (r"^timestamp$", "timestamp", {"precision": 6}),
    (r"^timestamp_([smun]|ms|us|ns)$", "timestamp", {}),  # filled below
    (r"^datetime$", "timestamp", {"precision": 6}),
    (r"^date$", "date", {}),
    (r"^time$", "string", {}),
    # containers (canonical only — aliases never produce these)
    (r"^struct$", "struct", {}),
    (r"^array$", "array", {}),
    (r"^map$", "map", {}),
]

_DECIMAL_RE = re.compile(r"^(?:decimal|numeric|number)\s*(?:\(\s*(\d+)\s*(?:,\s*(\d+)\s*)?\))?$", re.I)
_VARCHAR_RE = re.compile(r"^(?:varchar|char|character varying)\s*(?:\(\s*(\d+)\s*\))?$", re.I)
_TS_PREC = {"s": 0, "ms": 3, "us": 6, "u": 6, "ns": 9, "n": 9}
_JSON_MAP = {
    "integer": ("int", {"bits": 64}),
    "number": ("float", {"bits": 64}),
    "string": ("string", {}),
    "boolean": ("bool", {}),
    "object": ("struct", {}),
    "array": ("array", {}),
    "null": ("null", {}),
}

_TS_SUFFIX_RE = re.compile(r"^timestamp(?:_(s|ms|us|u|ns|n))?$", re.I)


def normalize(type_name: str, system: TypeSystem) -> Canonical:
    """Map a declared type name onto the canonical lattice."""
    t = type_name.strip()
    low = t.lower()
    if system is TypeSystem.JSON and low in _JSON_MAP:
        fam, kw = _JSON_MAP[low]
        return Canonical(fam, **kw)
    m = _DECIMAL_RE.match(low)
    if m:
        return Canonical("decimal", precision=int(m.group(1) or 38), scale=int(m.group(2) or 0))
    m = _VARCHAR_RE.match(low)
    if m:
        return Canonical("string", max_length=int(m.group(1)) if m.group(1) else None)
    m = _TS_SUFFIX_RE.match(low)
    if m:
        return Canonical("timestamp", precision=_TS_PREC[(m.group(1) or "us").lower()])
    for pat, fam, kw in _ALIAS_ROWS:
        if re.fullmatch(pat, low):
            return Canonical(fam, **kw)
    raise UnknownTypeError(type_name, system)


def family(a: Canonical, b: Canonical) -> bool:
    """True when a->b crosses a type-family boundary (always BREAKING)."""
    if a.family == b.family:
        return False
    # int <-> decimal is a compatible widening path when decimal fits, handled
    # by the caller via widen(); here we treat int->decimal as non-family only
    # when it is a clean widening.
    return True


def widen(a: Canonical, b: Canonical) -> Optional[str]:
    """Classify a->b inside the same family.

    Returns 'same' | 'widened' | 'narrowed' | None (different families).
    """
    if a.family != b.family:
        # int -> decimal is a widening iff the decimal can hold the int
        if {a.family, b.family} == {"int", "decimal"}:
            d = b if b.family == "decimal" else a
            i = a if a.family == "int" else b
            if a.family == "int" and b.family == "decimal":
                int_digits = 10 if (i.bits or 64) > 32 else 5
                if (d.precision or 0) - (d.scale or 0) >= int_digits and (d.scale or 0) >= 0:
                    return "widened"
            return "narrowed"
        return None
    f = a.family
    if f == "int":
        if a.signed != b.signed:
            return None  # signed<->unsigned is a family change
        if (a.bits or 0) == (b.bits or 0):
            return "same"
        return "widened" if (b.bits or 0) > (a.bits or 0) else "narrowed"
    if f == "decimal":
        ap, as_, bp, bs = a.precision or 0, a.scale or 0, b.precision or 0, b.scale or 0
        if (ap, as_) == (bp, bs):
            return "same"
        if bp >= ap and bs >= as_ and bp - bs >= ap - as_:
            return "widened"
        return "narrowed"
    if f == "timestamp":
        ap, bp = a.precision or 0, b.precision or 0
        return "same" if ap == bp else ("widened" if bp > ap else "narrowed")
    if f == "string":
        # VARCHAR(n) -> STRING drops a constraint; caller flags constraint change
        if (a.max_length or 0) == (b.max_length or 0):
            return "same"
        if b.max_length is None or (a.max_length and b.max_length >= a.max_length):
            return "widened"
        return "narrowed"
    if f in ("struct", "array", "map", "bool", "bytes", "date", "float", "null"):
        if f == "float":
            if (a.bits or 0) == (b.bits or 0):
                return "same"
            return "widened" if (b.bits or 0) > (a.bits or 0) else "narrowed"
        return "same"
    return "same"
