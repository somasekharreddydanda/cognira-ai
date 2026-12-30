"""EvalGate-inspired CI quality gate returning exit codes 0 (pass), 1 (regression), 2 (error)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

DEFAULT_THRESHOLDS: dict[str, Any] = {
    "min_recall_at_5": 0.65,
    "min_mrr": 0.55,
    "min_citation_precision": 0.85,
    "max_hallucination_rate": 0.05,
    "max_acl_leaks": 0,
}


def evaluate_gate(metrics: dict[str, Any], thresholds: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = {**DEFAULT_THRESHOLDS, **(thresholds or {})}
    checks: list[dict[str, Any]] = []

    def _check_min(name: str, val: float, floor: float) -> None:
        checks.append({"metric": name, "actual": val, "operator": ">=", "threshold": floor, "passed": val >= floor})

    def _check_max(name: str, val: float, ceil: float) -> None:
        checks.append({"metric": name, "actual": val, "operator": "<=", "threshold": ceil, "passed": val <= ceil})

    _check_min("recall_at_5", float(metrics.get("recall_at_5", 0.0)), float(cfg["min_recall_at_5"]))
    _check_min("mrr", float(metrics.get("mrr", 0.0)), float(cfg["min_mrr"]))
    _check_min("citation_precision", float(metrics.get("citation_precision", 0.0)), float(cfg["min_citation_precision"]))
    _check_max("hallucination_rate", float(metrics.get("hallucination_rate", 1.0)), float(cfg["max_hallucination_rate"]))
    _check_max("acl_leak_count", float(metrics.get("acl_leak_count", 1)), float(cfg["max_acl_leaks"]))

    passed = all(c["passed"] for c in checks)
    return {
        "status": "pass" if passed else "fail",
        "exit_code": 0 if passed else 1,
        "checks": checks,
    }


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if not args:
        print("Usage: python -m evaluation.gate <benchmark_results.json>", file=sys.stderr)
        return 2
    path = Path(args[0])
    if not path.exists():
        print(f"Benchmark file not found: {path}", file=sys.stderr)
        return 2
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        metrics = data.get("summary") or {}
    except Exception as exc:
        print(f"Invalid benchmark JSON: {exc}", file=sys.stderr)
        return 2
    res = evaluate_gate(metrics)
    print(json.dumps(res, indent=2))
    return int(res["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
