"""Comparable validation metrics for candidates fitted to the same text partitions."""

import json
import math

from app.domain.common import AnalyticsError


def topic_comparison(rows, active_model):
    candidates = []
    seen = set()
    partition_sizes = set()
    for row in rows:
        name = row["candidate_id"]
        validation = json.loads(row["validation_json"])
        training = json.loads(row["training_json"])
        count = validation["document_count"]
        assigned = validation["assigned_documents"]
        coherence = validation["mean_npmi"]
        diversity = validation["term_diversity"]
        coverage = validation["coverage"]
        common_coherence = validation.get("common_reference_npmi")
        if (
            name in seen
            or count <= 0
            or training["document_count"] <= 0
            or not 0 <= assigned <= count
            or sum(validation["topic_sizes"]) != assigned
            or not -1 <= coherence <= 1
            or (common_coherence is not None and not -1 <= common_coherence <= 1)
            or not 0 <= diversity <= 1
            or not math.isclose(coverage, assigned / count)
        ):
            raise AnalyticsError(
                "topic_comparison_invalid", "Invalid validation cohort or metric"
            )
        partition_sizes.add((training["document_count"], count))
        seen.add(name)
        candidates.append(
            {
                "candidate_id": name,
                "model_id": row["model_id"],
                "topics": len(validation["topic_sizes"]),
                "npmi": coherence,
                **(
                    {"common_npmi": common_coherence}
                    if common_coherence is not None
                    else {}
                ),
                "diversity": diversity,
                "coverage": coverage,
                "documents": count,
            }
        )
    if (
        len(partition_sizes) != 1
        or sum(c["model_id"] == active_model for c in candidates) != 1
    ):
        raise AnalyticsError(
            "topic_comparison_invalid", "Incompatible candidates or active model"
        )
    candidates.sort(
        key=lambda c: (c["npmi"], c["diversity"], c["candidate_id"]), reverse=True
    )
    return {
        "selected_by_validation": candidates[0]["candidate_id"],
        "active_model_id": active_model,
        "candidates": candidates,
    }
