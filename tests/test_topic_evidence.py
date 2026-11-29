import json

import pytest

from app.domain.common import AnalyticsError
from app.domain.topic_evidence import topic_comparison


def candidate(name, score=0.25, count=5, **updates):
    metrics = {
        "document_count": count,
        "assigned_documents": 4,
        "topic_sizes": [2, 2],
        "mean_npmi": score,
        "term_diversity": 0.8,
        "coverage": 4 / count,
        **updates,
    }
    return {
        "candidate_id": name,
        "model_id": name + "-model",
        "training_json": json.dumps({"document_count": 8}),
        "validation_json": json.dumps(metrics),
    }


def test_selection_and_served_model_are_independent():
    result = topic_comparison(
        [candidate("served"), candidate("alternative", 0.5)], "served-model"
    )
    assert result["active_model_id"] == "served-model"
    assert result["selected_by_validation"] == "alternative"
    assert result["candidates"][0]["documents"] == 5
    assert result["candidates"][0]["coverage"] == 0.8


@pytest.mark.parametrize(
    "rows,active",
    [
        ([], "missing"),
        ([candidate("x")], "missing"),
        ([candidate("x"), candidate("x")], "x-model"),
        ([candidate("x"), candidate("y", count=6)], "x-model"),
        ([candidate("x", coverage=1)], "x-model"),
        ([candidate("x", topic_sizes=[4, 2])], "x-model"),
        ([candidate("x", score=float("nan"))], "x-model"),
    ],
)
def test_rejects_untraceable_comparisons(rows, active):
    with pytest.raises(AnalyticsError, match="cohort|candidates"):
        topic_comparison(rows, active)
