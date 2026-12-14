"""PII detection heuristics.

v1 is name- and description-driven: no data is ever sampled (read-only
threat model). Each tag names the category and the pattern that fired, so
reports stay explainable. Columns already carrying a `pii:` flag are
reported with `declared` so drift between detection and declaration is
visible.

`--write` tags detected columns in the round-trip YAML document —
comments and key order survive (contract_io rt mode), and the write is
atomic (tmp + rename).
"""

from __future__ import annotations

import re
from typing import Any, Optional

from ruamel.yaml.comments import CommentedMap, CommentedSeq

from . import paths
from .models import ColumnSpec, DataContract, PiiCategory, PiiTag

# (category, regex over normalized name + description). Patterns match
# against the tokenized form ("email_address" -> "email address") as well
# as the raw name, so '_'/'-' separators count as token boundaries.
_RULES: list[tuple[PiiCategory, re.Pattern[str]]] = [
    (PiiCategory.EMAIL, re.compile(r"\b(e[-_ ]?mail|mail[-_ ]?address)\b", re.I)),
    (PiiCategory.SSN, re.compile(r"\b(ssn|social[-_ ]?security|tax[-_ ]?id|national[-_ ]?id)\b", re.I)),
    (PiiCategory.PHONE, re.compile(r"\b(phone|mobile|telephone|msisdn|cell[-_ ]?number)\b", re.I)),
    (PiiCategory.DOB, re.compile(r"\b(dob|birth[-_ ]?date|date[-_ ]?of[-_ ]?birth|birthday)\b", re.I)),
    (PiiCategory.PASSPORT, re.compile(r"\bpassport\b", re.I)),
    (PiiCategory.CARD, re.compile(r"\b(card[-_ ]?number|cc[-_ ]?num|credit[-_ ]?card|pan|iban)\b", re.I)),
    (PiiCategory.ADDRESS, re.compile(r"\b(street[-_ ]?address|zip[-_ ]?code|postal[-_ ]?code)\b", re.I)),
    (PiiCategory.IP, re.compile(r"\b(ip[-_ ]?addr|ip[-_ ]?address|client[-_ ]?ip|source[-_ ]?ip)\b", re.I)),
    (PiiCategory.GEO, re.compile(r"\b(latitude|longitude|gps[-_ ]?coords|geo[-_ ]?location)\b", re.I)),
    (PiiCategory.NAME, re.compile(r"\b(first[-_ ]?name|last[-_ ]?name|full[-_ ]?name|surname|given[-_ ]?name)\b", re.I)),
]


def _declared(pii_val) -> Optional[str]:
    if pii_val in (False, None):
        return None
    if isinstance(pii_val, PiiCategory):
        return pii_val.value
    if pii_val is True:
        return "true"
    return str(pii_val)


def detect(contract: DataContract,
           extra_patterns: Optional[dict[str, str]] = None) -> list[PiiTag]:
    rules = list(_RULES)
    for cat, pat in (extra_patterns or {}).items():
        try:
            rules.append((PiiCategory(cat), re.compile(pat, re.I)))
        except (ValueError, re.error):
            continue

    tags: list[PiiTag] = []

    def walk(cols: list[ColumnSpec], segs: list[paths.Seg]) -> None:
        for col in cols:
            nested = segs and segs[-1][0] in ("items", "values")
            p = paths.emit(segs) if nested else (paths.emit(segs + [("field", col.name)]) if segs else col.name)
            hay = f"{col.name} {' '.join(paths.normalize_name(col.name))} {col.description or ''}"
            declared = _declared(col.pii)
            for cat, rx in rules:
                if rx.search(hay):
                    tags.append(PiiTag(path=p, category=cat,
                                       pattern=rx.pattern, declared=declared))
                    break  # first matching rule wins; one tag per column
            if col.fields:
                walk(col.fields, segs + [("field", col.name)])
            if col.items:
                walk([col.items], segs + [("items", "")])
            if col.values:
                walk([col.values], segs + [("values", "")])

    walk(contract.columns, [])
    tags.sort(key=lambda t: t.path)
    return tags


def apply_tags(doc: Any, tags: list[PiiTag]) -> int:
    """Set `pii: <category>` on tagged columns in the rt document.

    Only untagged columns are written (declared values are never clobbered).
    Returns the number of columns tagged.
    """
    want = {t.path: t.category.value for t in tags if t.declared is None}
    written = 0
    cols = doc.get("columns") if isinstance(doc, CommentedMap) else None
    if cols is None:
        return 0

    def walk(node: Any, segs: list[paths.Seg]) -> None:
        nonlocal written
        if not isinstance(node, CommentedSeq):
            return
        for item in node:
            if not isinstance(item, CommentedMap):
                continue
            nested = segs and segs[-1][0] in ("items", "values")
            name = str(item.get("name", ""))
            p = paths.emit(segs) if nested else (paths.emit(segs + [("field", name)]) if segs else name)
            if p in want and "pii" not in item:
                item["pii"] = want[p]
                written += 1
            for key, seg in (("fields", None), ("items", ("items", "")), ("values", ("values", ""))):
                if key in item:
                    if key == "fields":
                        walk(item[key], segs + [("field", name)])
                    else:
                        # element/value spec is a mapping, not a sequence —
                        # wrap it so the path logic stays uniform
                        sub = item[key]
                        if isinstance(sub, CommentedMap):
                            fake = CommentedSeq()
                            fake.append(sub)
                            walk(fake, segs + ([seg] if isinstance(seg, tuple) else []))

    walk(cols, [])
    return written
