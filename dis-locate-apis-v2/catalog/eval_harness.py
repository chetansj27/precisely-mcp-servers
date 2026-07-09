"""Catalog evaluation harness for coverage guardrails.

Runs a fixed set of natural-language use cases and reports:
- verdict accuracy against expected labels
- false-positive rate for not_answerable cases
- policy decision distribution

Usage:
  python -m catalog.eval_harness
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from typing import Dict, List

from catalog.coverage import assess_coverage


@dataclass
class EvalCase:
    query: str
    expected_verdict: str


EVAL_CASES: List[EvalCase] = [
    EvalCase("flood risk", "answerable"),
    EvalCase("property owner and assessed value", "answerable"),
    EvalCase("flood risk and astrology compatibility", "partial"),
    EvalCase("predict lottery winners from address", "not_answerable"),
    EvalCase("astrology compatibility forecast", "not_answerable"),
]


def run_eval(cases: List[EvalCase]) -> Dict[str, object]:
    rows = []
    decision_counts: Dict[str, int] = {}

    total = len(cases)
    verdict_correct = 0
    not_answerable_cases = 0
    false_positive_not_answerable = 0

    for case in cases:
        result = assess_coverage(case.query)
        verdict = str(result.get("verdict", "unknown"))
        policy = result.get("policy") or {}
        decision = str(policy.get("decision", "unknown"))

        if decision:
            decision_counts[decision] = decision_counts.get(decision, 0) + 1

        if verdict == case.expected_verdict:
            verdict_correct += 1

        if case.expected_verdict == "not_answerable":
            not_answerable_cases += 1
            if verdict == "answerable":
                false_positive_not_answerable += 1

        rows.append(
            {
                "query": case.query,
                "expected_verdict": case.expected_verdict,
                "actual_verdict": verdict,
                "confidence": result.get("confidence"),
                "policy_decision": decision,
                "policy_reason": policy.get("reason"),
            }
        )

    accuracy = (verdict_correct / total) if total else 0.0
    fp_rate = (
        false_positive_not_answerable / not_answerable_cases
        if not_answerable_cases
        else 0.0
    )

    return {
        "summary": {
            "total_cases": total,
            "verdict_accuracy": round(accuracy, 3),
            "not_answerable_cases": not_answerable_cases,
            "false_positive_not_answerable": false_positive_not_answerable,
            "false_positive_rate_not_answerable": round(fp_rate, 3),
            "policy_decisions": decision_counts,
        },
        "cases": rows,
    }


def evaluate_thresholds(report: Dict[str, object]) -> List[str]:
    """Return threshold violations for CI-style gating."""
    summary = report.get("summary", {}) if isinstance(report, dict) else {}
    if not isinstance(summary, dict):
        return ["summary block missing from eval report"]

    violations: List[str] = []
    min_accuracy = float(os.getenv("CATALOG_EVAL_MIN_ACCURACY", "0"))
    max_fp_rate = float(os.getenv("CATALOG_EVAL_MAX_FP_RATE", "1"))

    accuracy = float(summary.get("verdict_accuracy", 0.0))
    fp_rate = float(summary.get("false_positive_rate_not_answerable", 0.0))

    if accuracy < min_accuracy:
        violations.append(
            f"verdict_accuracy={accuracy:.3f} below min {min_accuracy:.3f}"
        )
    if fp_rate > max_fp_rate:
        violations.append(
            f"false_positive_rate_not_answerable={fp_rate:.3f} above max {max_fp_rate:.3f}"
        )

    return violations


def main() -> None:
    report = run_eval(EVAL_CASES)
    violations = evaluate_thresholds(report)
    report["thresholds"] = {
        "min_accuracy": float(os.getenv("CATALOG_EVAL_MIN_ACCURACY", "0")),
        "max_fp_rate": float(os.getenv("CATALOG_EVAL_MAX_FP_RATE", "1")),
        "violations": violations,
        "passed": len(violations) == 0,
    }
    print(json.dumps(report, indent=2))
    if violations:
        sys.exit(1)


if __name__ == "__main__":
    main()
