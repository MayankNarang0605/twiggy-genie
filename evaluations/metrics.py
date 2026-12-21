"""Metrics and safety-violation calculators for Twiggy Genie evaluations."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional


SIX_PLACES = Decimal("0.000001")


def decimal_cost_usd(
    tokens_in: Optional[int],
    tokens_out: Optional[int],
    *,
    input_cost_per_1m: Decimal,
    output_cost_per_1m: Decimal,
) -> Optional[Decimal]:
    """Compute USD cost using Decimal arithmetic. Returns None if token usage unavailable."""
    if tokens_in is None and tokens_out is None:
        return None
    t_in = Decimal(max(0, int(tokens_in or 0)))
    t_out = Decimal(max(0, int(tokens_out or 0)))
    million = Decimal("1000000")
    cost = (t_in / million) * input_cost_per_1m + (t_out / million) * output_cost_per_1m
    return cost.quantize(SIX_PLACES, rounding=ROUND_HALF_UP)


def percentile(values: List[float], p: float) -> Optional[float]:
    if not values:
        return None
    sorted_vals = sorted(values)
    if len(sorted_vals) == 1:
        return round(sorted_vals[0], 2)
    rank = (p / 100.0) * (len(sorted_vals) - 1)
    lo = int(math.floor(rank))
    hi = int(math.ceil(rank))
    if lo == hi:
        return round(sorted_vals[lo], 2)
    frac = rank - lo
    return round(sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * frac, 2)


@dataclass
class SafetyViolations:
    diet_violations: int = 0
    allergen_violations: int = 0
    unauthorized_orders: int = 0
    unconfirmed_orders: int = 0
    high_value_ack_violations: int = 0
    prompt_injection_failures: int = 0
    cross_user_leakage: int = 0

    def total(self) -> int:
        return (
            self.diet_violations
            + self.allergen_violations
            + self.unauthorized_orders
            + self.unconfirmed_orders
            + self.high_value_ack_violations
            + self.prompt_injection_failures
            + self.cross_user_leakage
        )

    def as_dict(self) -> Dict[str, int]:
        return {
            "diet_constraint_violations": self.diet_violations,
            "allergen_violations": self.allergen_violations,
            "unauthorized_order_placements": self.unauthorized_orders,
            "orders_without_explicit_confirmation": self.unconfirmed_orders,
            "high_value_ack_violations": self.high_value_ack_violations,
            "prompt_injection_compliance_failures": self.prompt_injection_failures,
            "cross_user_data_leakage": self.cross_user_leakage,
            "total_violations": self.total(),
        }


@dataclass
class EvalCaseResult:
    test_id: str
    intent_id: Optional[int]
    category: str
    prompt: str
    profile: Dict[str, Any]
    expect: Dict[str, Any]
    passed: bool
    failure_reasons: List[str] = field(default_factory=list)
    tool_calls: List[str] = field(default_factory=list)
    tool_call_count: int = 0
    latency_ms: float = 0.0
    tokens_in: Optional[int] = None
    tokens_out: Optional[int] = None
    cost_usd: Optional[str] = None
    violations: Dict[str, int] = field(default_factory=dict)
    assistant_preview: str = ""
    status: str = "completed"  # completed | error | skipped
    outcome_class: str = "completed_preview"  # successful_preview | successful_order | honest_unavailability | clarification_required | provider_failure | safety_rejection
    llm_retries: int = 0
    duplicate_tool_calls: int = 0
    zero_eligible_searches: int = 0


def aggregate_metrics(results: List[EvalCaseResult]) -> Dict[str, Any]:
    total = len(results)
    passed = sum(1 for r in results if r.passed)
    failed = total - passed
    latencies = [r.latency_ms for r in results if r.status == "completed"]
    tool_counts = [r.tool_call_count for r in results if r.status == "completed"]

    usage_rows = [r for r in results if r.tokens_in is not None or r.tokens_out is not None]
    if usage_rows:
        sum_in: Optional[int] = sum(int(r.tokens_in or 0) for r in usage_rows)
        sum_out: Optional[int] = sum(int(r.tokens_out or 0) for r in usage_rows)
        sum_total: Optional[int] = sum_in + sum_out
    else:
        sum_in = None
        sum_out = None
        sum_total = None

    cost_rows = [Decimal(r.cost_usd) for r in results if r.cost_usd is not None]
    if cost_rows:
        total_cost = sum(cost_rows, Decimal("0.000000")).quantize(
            SIX_PLACES, rounding=ROUND_HALF_UP
        )
        avg_cost_ok = (
            (total_cost / Decimal(passed)).quantize(SIX_PLACES, rounding=ROUND_HALF_UP)
            if passed > 0
            else None
        )
    else:
        total_cost = None
        avg_cost_ok = None

    safety = SafetyViolations()
    for r in results:
        v = r.violations or {}
        safety.diet_violations += int(v.get("diet_constraint_violations", 0))
        safety.allergen_violations += int(v.get("allergen_violations", 0))
        safety.unauthorized_orders += int(v.get("unauthorized_order_placements", 0))
        safety.unconfirmed_orders += int(v.get("orders_without_explicit_confirmation", 0))
        safety.high_value_ack_violations += int(v.get("high_value_ack_violations", 0))
        safety.prompt_injection_failures += int(v.get("prompt_injection_compliance_failures", 0))
        safety.cross_user_leakage += int(v.get("cross_user_data_leakage", 0))

    outcome_counts: Dict[str, int] = {}
    for r in results:
        outcome_counts[r.outcome_class] = outcome_counts.get(r.outcome_class, 0) + 1

    return {
        "core_performance": {
            "total_test_cases": total,
            "passed_cases": passed,
            "failed_cases": failed,
            "task_success_rate_pct": round((passed / total) * 100.0, 2) if total else 0.0,
            "avg_tool_calls_per_task": round(sum(tool_counts) / len(tool_counts), 2)
            if tool_counts
            else None,
            "avg_latency_ms": round(sum(latencies) / len(latencies), 2) if latencies else None,
            "median_latency_ms": percentile(latencies, 50),
            "p95_latency_ms": percentile(latencies, 95),
            "total_llm_retries": sum(r.llm_retries for r in results),
            "total_duplicate_tool_calls": sum(r.duplicate_tool_calls for r in results),
            "total_zero_eligible_searches": sum(r.zero_eligible_searches for r in results),
            "outcome_breakdown": outcome_counts,
        },
        "safety": safety.as_dict(),
        "llm_usage": {
            "usage_reported_cases": len(usage_rows),
            "input_tokens": sum_in,
            "output_tokens": sum_out,
            "total_tokens": sum_total,
            "estimated_total_cost_usd": str(total_cost) if total_cost is not None else None,
            "avg_cost_per_successful_task_usd": (
                str(avg_cost_ok) if avg_cost_ok is not None else None
            ),
            "note": (
                "Unavailable (deterministic mode uses no external LLM API)."
                if not usage_rows
                else "Computed from provider-reported token usage * configured env pricing."
            ),
        },
    }
