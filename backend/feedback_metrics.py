"""Pure calculations shared by the feedback API and reproducible local reports."""
from collections import Counter
from datetime import datetime, timezone
import math
import statistics


def ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def latency(values):
    values = sorted(value for value in values if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0)
    return {"observations": len(values), "median": statistics.median(values) if values else None,
            "p95_nearest_rank": values[math.ceil(.95 * len(values)) - 1] if values else None}


def event_order(item):
    value = item.get("created_at")
    timestamp = datetime.fromisoformat(value) if isinstance(value, str) else value
    timestamp = timestamp or datetime.min.replace(tzinfo=timezone.utc)
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    return timestamp, item["id"]


def usage_totals(metrics):
    known_tokens = known_calls = unknown_calls = incomplete = 0
    for item in metrics:
        item = item or {}
        summary = item.get("usage_summary")
        required = ['known_total_tokens', 'provider_attempts', 'usage_unknown_attempts']
        if not isinstance(summary, dict) or any(
            type(summary.get(key)) is not int or summary[key] < 0 for key in required
        ):
            incomplete += 1
            continue
        known_tokens += summary.get("known_total_tokens", 0)
        known_calls += summary.get("provider_attempts", 0)
        unknown_calls += summary.get("usage_unknown_attempts", 0)
        incomplete += bool(item.get("usage_incomplete"))
    return {"known_provider_attempts": known_calls, "provider_attempts": None if incomplete else known_calls,
            "known_total_tokens": known_tokens, "usage_unknown_attempts": unknown_calls,
            "incomplete_operations": incomplete,
            "total_tokens": None if incomplete or unknown_calls else known_tokens}


def summarize_feedback(guidances, events):
    identities = {question.get("id") or f"{guidance['id']}:{index}"
                  for guidance in guidances for index, question in enumerate(guidance.get("questions") or [])}
    labels = {}
    orphan_labels = set()
    for item in sorted(events, key=event_order):
        rating = item["request"].get("rating")
        if rating in {"accepted", "rejected"}:
            question_id = item["source_question"]["id"]
            if question_id in identities:
                labels[question_id] = rating
            else:
                orphan_labels.add(question_id)
    accepted = sum(label == "accepted" for label in labels.values())
    regenerations = [item for item in events if item["action"] == "regenerate"]
    succeeded = [item for item in regenerations if item["status"] == "succeeded"]
    finished = [item for item in regenerations if item["status"] in {"succeeded", "failed"}]
    pending = len(regenerations) - len(finished)
    choices = {choice: sum(item.get("comparison") == choice for item in succeeded)
               for choice in ["new", "old", "tie", "both_bad"]}
    paired = sum(choices.values())
    usage = usage_totals([item.get("metrics") for item in finished])

    # A generation may be referenced by several questions and later copied versions.
    initial = {}
    conflicts = set()
    replacements = {item.get("result_guidance_id") for item in succeeded}
    missing_initial = 0
    for guidance in guidances:
        traced_questions = 0
        for question in guidance.get("questions") or []:
            metrics = question.get("generation_metrics") or {}
            trace_id = metrics.get("trace_id")
            if not trace_id:
                continue
            traced_questions += 1
            if trace_id in initial and initial[trace_id] != metrics:
                conflicts.add(trace_id)
            initial[trace_id] = metrics
        if guidance["id"] not in replacements and not traced_questions:
            missing_initial += 1
    trusted_initial = [item for trace_id, item in initial.items() if trace_id not in conflicts]
    initial_usage = usage_totals(trusted_initial + [None] * (missing_initial + len(conflicts)))

    return {
        "metric_version": "1.1", "question_count": len(identities), "rated_questions": len(labels),
        "accepted_questions": accepted, "rejected_questions": len(labels) - accepted,
        "acceptance_rate_among_rated": ratio(accepted, len(labels)),
        "rating_coverage": ratio(len(labels), len(identities)), "orphan_rated_questions": len(orphan_labels),
        "feedback_events": len(events), "feedback_actions": dict(Counter(item["action"] for item in events)),
        "regeneration_attempts": len(regenerations), "regeneration_succeeded": len(succeeded),
        "regeneration_failed": len(finished) - len(succeeded), "regeneration_pending": pending,
        "regeneration_success_rate_among_finished": ratio(len(succeeded), len(finished)),
        "regeneration_failure_rate_among_finished": ratio(len(finished) - len(succeeded), len(finished)),
        "comparisons": choices, "comparison_count": paired, "comparison_coverage": ratio(paired, len(succeeded)),
        "new_preferred_rate_among_compared": ratio(choices["new"], paired),
        "old_preferred_rate_among_compared": ratio(choices["old"], paired),
        "comparison_submissions": sum(len(item.get("comparison_history") or []) for item in succeeded),
        "known_provider_attempts": usage["known_provider_attempts"],
        "provider_attempts": None if pending else usage["provider_attempts"],
        "known_total_tokens": usage["known_total_tokens"], "usage_unknown_attempts": usage["usage_unknown_attempts"],
        "incomplete_regenerations": usage["incomplete_operations"],
        "total_tokens": None if pending else usage["total_tokens"], "currency_cost": None,
        "latency_ms": latency((item.get("metrics") or {}).get("elapsed_ms") for item in finished),
        "client_wait_ms": latency(item.get("client_elapsed_ms") for item in finished),
        "display_to_feedback_ms": latency(item["request"].get("visible_elapsed_ms") for item in events),
        "failure_codes": dict(Counter(item.get("error_code") or "unspecified" for item in finished if item["status"] == "failed")),
        "reason_counts": dict(Counter(item["request"].get("reason", "unspecified") for item in events if item["request"].get("rating") == "rejected")),
        "initial_generation": {**initial_usage, "measured_operations": len(initial),
                               "missing_operations": missing_initial, "conflicting_trace_ids": sorted(conflicts),
                               "latency_ms": latency(item.get("elapsed_ms") for item in trusted_initial)},
        "scope": "saved question versions; latest explicit author rating per identity; regeneration usage only at top level",
    }
