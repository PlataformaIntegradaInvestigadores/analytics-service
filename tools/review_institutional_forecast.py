"""Review Ridge on existing aggregate series without refitting or moving topics."""

import argparse
import json
from pathlib import Path

from app.domain.common import AnalyticsError, canonical_json, fingerprint
from app.domain.forecast_evidence import forecast_comparison
from app.research_execution import forecast_study
from app.schemas.study import StudyProtocol


def review(result, protocol):
    content = {k: v for k, v in result.items() if k != "results_sha256"}
    if fingerprint(content) != result.get("results_sha256"):
        raise AnalyticsError("results_integrity", "Verified aggregate report required")
    policy = StudyProtocol.model_validate(protocol)
    if not policy.institutional_quality or any(
        getattr(policy, k) != result["protocol"][k]
        for k in ("start_year", "topic_fit_end", "validation_end", "test_end")
    ):
        raise AnalyticsError("review_protocol", "Preserve temporal boundaries/exposure")
    prediction, _ = forecast_study(result["series"], policy)
    comparison = forecast_comparison(result["series"], policy.model_dump(), prediction)
    scores = {
        partition: {
            "ridge": comparison[partition]["overall"]["ridge"],
            "last_value": comparison[partition]["overall"]["last_value"],
            **comparison[partition]["alternative_metrics"],
        }
        for partition in ("validation", "diagnostic")
    }
    content = {
        "release_id": result["release_id"],
        "input_results_sha256": result["results_sha256"],
        "protocol_sha256": fingerprint(policy.model_dump()),
        "topic_count": len(result["series"]),
        "selection_years": list(
            range(policy.topic_fit_end + 1, policy.validation_end + 1)
        ),
        "already_observed_years": policy.previously_observed_years,
        "selected_alpha": prediction["selected_alpha"],
        "selected_variant": prediction["selected_variant"],
        "validation_candidates": prediction["validation_candidates"],
        "scores": scores,
        "recommended_by_development": min(
            scores["validation"], key=lambda k: (scores["validation"][k]["mae"], k)
        ),
        "max_additivity_residual": prediction["fidelity"]["value"],
        "scope": (
            "Real frozen institutional aggregate series; fixed old topics/cohort. "
            "Exploratory review, not a new thematic publication, pristine final "
            "test, causal coverage correction or proof of future accuracy. "
            "2024 diagnostics do not choose the variant."
        ),
    }
    return {**content, "review_sha256": fingerprint(content)}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--results", required=True, type=Path)
    p.add_argument("--protocol", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    args = p.parse_args()
    if args.output.resolve().is_relative_to(Path(__file__).resolve().parents[1]):
        raise AnalyticsError("unsafe_output", "Use external evidence storage")
    value = review(
        json.loads(args.results.read_text(encoding="utf-8")),
        json.loads(args.protocol.read_text(encoding="utf-8")),
    )
    with args.output.open("x", encoding="utf-8") as stream:
        stream.write(canonical_json(value))
    print(canonical_json(value))


if __name__ == "__main__":
    main()
