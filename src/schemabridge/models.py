"""Contract schemas and core enums.

Severity model is deliberately split (eng d17): ``Verdict``/``ChangeKind``
belong to the deterministic diff trust contract; ``LintSeverity`` belongs to
lint findings. Sharing one enum would let a lint severity leak into the diff
trust contract.
"""

from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict


class TypeSystem(str, Enum):
    SQL = "sql"
    PARQUET = "parquet"
    JSON = "json"


class Verdict(str, Enum):
    SAFE = "SAFE"
    WARNING = "WARNING"
    BREAKING = "BREAKING"


class ChangeKind(str, Enum):
    COLUMN_ADDED = "column_added"
    COLUMN_REMOVED = "column_removed"
    TYPE_CHANGED = "type_changed"
    NULLABLE_CHANGED = "nullable_changed"
    REQUIRED_CHANGED = "required_changed"
    CONSTRAINT_CHANGED = "constraint_changed"
    PII_CHANGED = "pii_changed"
    RENAME_CANDIDATE = "rename_candidate"
    POLICY = "policy"
    NOTE = "note"


class LintSeverity(str, Enum):
    WARNING = "warning"
    ERROR = "error"


class PiiCategory(str, Enum):
    EMAIL = "email"
    SSN = "ssn"
    PHONE = "phone"
    DOB = "dob"
    PASSPORT = "passport"
    CARD = "card"
    ADDRESS = "address"
    IP = "ip"
    GEO = "geo"
    NAME = "name"
    CUSTOM = "custom"


class Constraints(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enum: Optional[list[str]] = None
    min_length: Optional[int] = None
    max_length: Optional[int] = None
    pattern: Optional[str] = None


class ColumnSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    type: str
    nullable: bool = True
    required: bool = True
    pii: bool | PiiCategory = False
    description: Optional[str] = None
    constraints: Optional[Constraints] = None
    fields: Optional[list["ColumnSpec"]] = None  # STRUCT children
    items: Optional["ColumnSpec"] = None          # ARRAY element
    values: Optional["ColumnSpec"] = None         # MAP value


class DataContract(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    version: str
    dataset: str
    owner: str
    columns: list[ColumnSpec]
    format: TypeSystem


ColumnSpec.model_rebuild()


class Finding(BaseModel):
    """One diff or lint finding; `path` uses the paths.py grammar."""

    path: str
    kind: str
    severity: str
    message: str
    before: Optional[str] = None
    after: Optional[str] = None
    reason: Optional[str] = None
    rule: Optional[str] = None
    overridden: Optional[bool] = None
    policy: Optional[bool] = None
    heuristic: Optional[str] = None


class DiffReport(BaseModel):
    old_name: str
    new_name: str
    old_version: str
    new_version: str
    format: TypeSystem
    findings: list[Finding]
    verdict: Verdict


class LintFinding(BaseModel):
    path: str
    rule: str
    severity: LintSeverity
    message: str
    overridden: bool = False


class PiiTag(BaseModel):
    path: str
    category: PiiCategory
    pattern: str
    declared: bool | str | None = None
