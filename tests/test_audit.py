"""Audit log hash-chain tests."""

import json
import os

from schemabridge import audit


def test_chain_appends_and_verifies(tmp_path):
    p = str(tmp_path / "a.jsonl")
    audit.record(p, "diff", {"verdict": "SAFE"})
    audit.record(p, "lint", {"findings": 0})
    ok, n = audit.verify(p)
    assert ok and n == 2
    lines = open(p).read().strip().split("\n")
    r0, r1 = [json.loads(x) for x in lines]
    assert r0["prev_sha256"] == "0" * 64
    assert r1["prev_sha256"] != r0["prev_sha256"]


def test_tamper_detected(tmp_path):
    p = str(tmp_path / "a.jsonl")
    audit.record(p, "diff", {"verdict": "SAFE"})
    audit.record(p, "diff", {"verdict": "BREAKING"})
    lines = open(p).read().strip().split("\n")
    rec = json.loads(lines[0])
    rec["verdict"] = "BREAKING"  # tamper
    open(p, "w").write(json.dumps(rec) + "\n" + lines[1] + "\n")
    ok, _ = audit.verify(p)
    assert not ok


def test_mode_0600(tmp_path):
    p = tmp_path / "a.jsonl"
    audit.record(p, "x", {})
    assert (os.stat(str(p)).st_mode & 0o777) == 0o600


def test_no_timestamp_unless_passed(tmp_path):
    p = str(tmp_path / "a.jsonl")
    audit.record(p, "x", {})
    rec = json.loads(open(p).read().strip())
    assert "ts" not in rec
    audit.record(p, "x", {}, ts="2026-01-01T00:00:00Z")
    recs = [json.loads(x) for x in open(p).read().strip().split("\n")]
    assert recs[1]["ts"] == "2026-01-01T00:00:00Z"
