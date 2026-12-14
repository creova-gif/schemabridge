#!/usr/bin/env python3
"""Reproducible benchmark harness for the diff engine.

Runs every case in evals/cases.yaml through diff_contracts, checks the
verdict against the expected one, and writes a results JSON tagged with
its environment tier (per docs/evaluation/EVALUATION_METHODOLOGY.md —
never present synthetic results as production proof).

Usage:
    python benchmarks/run_benchmarks.py            # run + write latest.json
    python benchmarks/run_benchmarks.py --check    # exit 1 if accuracy < 100%
"""

from __future__ import annotations

import json
import os
import sys
import time
from dataclasses import dataclass

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from ruamel.yaml import YAML

from schemabridge import contract_io, diff

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EVALS = os.path.join(ROOT, "evals")
RESULTS = os.path.join(ROOT, "benchmarks", "results")
ENVIRONMENT_TIER = "synthetic"


@dataclass
class CaseResult:
    id: str
    category: str
    expected: str
    got: str
    ok: bool
    latency_ms: float


def load_cases() -> list[dict]:
    with open(os.path.join(EVALS, "cases.yaml"), "rb") as fh:
        return YAML(typ="safe").load(fh)


def run(cases: list[dict]) -> list[CaseResult]:
    out: list[CaseResult] = []
    for c in cases:
        old, _m1, _d1 = contract_io.load_contract(os.path.join(EVALS, c["old"]))
        new, _m2, _d2 = contract_io.load_contract(os.path.join(EVALS, c["new"]))
        t0 = time.perf_counter()
        rep = diff.diff_contracts(old, new)
        dt = (time.perf_counter() - t0) * 1000
        out.append(CaseResult(id=c["id"], category=c["category"],
                              expected=c["expected_verdict"], got=rep.verdict.value,
                              ok=rep.verdict.value == c["expected_verdict"],
                              latency_ms=round(dt, 3)))
    return out


def summarize(results: list[CaseResult]) -> dict:
    lats = sorted(r.latency_ms for r in results)
    n = len(results)
    return {
        "schema_version": "scorecard.v0",
        "org": "schemabridge-dev",
        "environment_tier": ENVIRONMENT_TIER,
        "tool": "schemabridge",
        "tool_version": "0.1.0",
        "benchmark": "diff-verdict-corpus",
        "total_cases": n,
        "correct": sum(r.ok for r in results),
        "accuracy": sum(r.ok for r in results) / n if n else 0.0,
        "latency_ms": {
            "p50": lats[n // 2] if n else 0,
            "p95": lats[min(int(n * 0.95), n - 1)] if n else 0,
            "max": lats[-1] if n else 0,
        },
        "failures": [{"id": r.id, "expected": r.expected, "got": r.got}
                     for r in results if not r.ok],
        "cases": [{"id": r.id, "category": r.category, "expected": r.expected,
                   "got": r.got, "ok": r.ok, "latency_ms": r.latency_ms}
                  for r in results],
    }


def main() -> int:
    check = "--check" in sys.argv
    cases = load_cases()
    results = run(cases)
    summary = summarize(results)
    os.makedirs(RESULTS, exist_ok=True)
    out_path = os.path.join(RESULTS, "latest.json")
    with open(out_path, "w") as fh:
        json.dump(summary, fh, indent=2, sort_keys=True)
        fh.write("\n")
    acc = summary["accuracy"]
    print(f"schemabridge benchmark [{ENVIRONMENT_TIER}]: "
          f"{summary['correct']}/{summary['total_cases']} correct "
          f"({acc:.0%})  p50={summary['latency_ms']['p50']}ms "
          f"p95={summary['latency_ms']['p95']}ms -> {out_path}")
    for f in summary["failures"]:
        print(f"  FAIL {f['id']}: expected {f['expected']}, got {f['got']}")
    if check and acc < 1.0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
