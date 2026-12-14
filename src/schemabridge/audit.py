"""Append-only hash-chained audit log (opt-in via --audit / config audit.path).

Each line is a JSON object carrying the event plus ``seq`` and
``prev_sha256`` — the sha256 of the previous line's canonical bytes —
forming a tamper-evident chain. The log is created mode 0600. Records are
deterministic: no timestamps unless the caller passes ``ts`` (from
--timestamps).
"""

from __future__ import annotations

import hashlib
import json
import os
from typing import Optional

from .contract_io import UsageError

_GENESIS = "0" * 64


def _canonical(record: dict) -> bytes:
    return json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def _tail(path: str) -> tuple[int, str]:
    """Return (next seq, prev hash). 0/GENESIS for a fresh log."""
    if not os.path.exists(path):
        return 0, _GENESIS
    seq = 0
    prev = _GENESIS
    with open(path, "rb") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            seq += 1
            prev = hashlib.sha256(line).hexdigest()
    return seq, prev


def verify(path: str) -> tuple[bool, int]:
    """Replay the chain. Returns (ok, records_checked)."""
    if not os.path.exists(path):
        return True, 0
    prev = _GENESIS
    n = 0
    with open(path, "rb") as fh:
        for raw in fh:
            raw = raw.strip()
            if not raw:
                continue
            try:
                rec = json.loads(raw)
            except json.JSONDecodeError:
                return False, n
            if rec.get("prev_sha256") != prev:
                return False, n
            n += 1
            prev = hashlib.sha256(raw).hexdigest()
    return True, n


def record(path: str, event: str, payload: dict, ts: Optional[str] = None) -> None:
    """Append one chained record. Never best-effort-silent: write errors
    surface as UsageError so a failed audit write can't masquerade as a
    clean run."""
    try:
        seq, prev = _tail(path)
        rec = {"seq": seq, "event": event, "prev_sha256": prev, **payload}
        if ts is not None:
            rec["ts"] = ts
        line = _canonical(rec)
        flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
        fd = os.open(path, flags, 0o600)
        try:
            os.write(fd, line + b"\n")
        finally:
            os.close(fd)
    except OSError as e:
        raise UsageError(f"audit log write failed for {path}: {e}")
