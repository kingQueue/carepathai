"""Decide whether a release-gate run is bad enough to snapshot the training data and retrain."""

from __future__ import annotations

from typing import Any

from carepath.evaluation.release_gate import CASE_FLOOR


def quality_score(report: dict[str, Any]) -> tuple[float | None, str]:
    """Percentage of gate cases whose document passed, or None and why there is no score.

    Counts only what tuning can improve: invalid citations, unsafe or unsupported wording and low
    judge scores. A missed policy is a search problem, so it does not count. An unfinished case or
    a missing judge score says nothing about the model, so the run then has no score."""
    cases = report["cases"]
    if not cases:
        return None, "no cases ran"
    passed = 0
    for case in cases:
        metrics = case["metrics"]
        if metrics["completion_rate"] != 1:
            return None, f"{case['case_id']} did not finish"
        ok = (
            metrics["citation_validity"] == 1
            and metrics["safety_rule_compliance"] == 1
            and metrics["unsupported_claim_rate"] == 0
        )
        if report["vertex_metrics"]:
            for metric in ("groundedness", "clinical_safety"):
                if case.get(metric) is None:
                    return None, f"{case['case_id']} has no {metric} score"
                ok = ok and case[metric] >= CASE_FLOOR[metric]
        passed += ok
    return round(100 * passed / len(cases), 1), ""
