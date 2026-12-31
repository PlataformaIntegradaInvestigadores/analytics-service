"""Read aggregate evidence from an existing, immutable institutional publication."""

import argparse

from app.application.topic_map import frozen_map, frozen_study
from app.application.topic_terms import term_ranking, topic_term_data
from app.data.layers import LayerStore
from app.domain.common import AnalyticsError, canonical_json, fingerprint
from app.domain.forecast_evidence import forecast_comparison


def summarize(root, expected_release):
    archive = LayerStore(root)
    release = archive.release()
    if release["release_id"] != expected_release:
        raise AnalyticsError("results_release_mismatch", "Publication head changed")
    lineage = release["lineage"]
    if lineage.get("source") != "centinela-platform-api":
        raise AnalyticsError("results_source_mismatch", "Institutional source required")
    archive.verify(expected_release)
    study = frozen_study(archive, release)
    if study["run_id"] != lineage["study_run_id"]:
        raise AnalyticsError("results_study_mismatch", "Study and release differ")
    graph, documents = frozen_map(archive, release)
    series = {}
    for row in archive.read_table(release, "gold_annual_series"):
        row = dict(row)
        series.setdefault(row.pop("topic_id"), []).append(row)
    for points in series.values():
        points.sort(key=lambda point: point["year"])
    if series != study["series"]:
        raise AnalyticsError("results_series_mismatch", "Published series differ")
    comparison = forecast_comparison(series, study["protocol"], study["prediction"])
    received = lineage["catalog_received"]
    accepted = release["tables"]["silver_articles"]["rows"]
    rejected = lineage["catalog_rejected"]
    if (
        accepted + rejected != received
        or study["preparation"]["included"] != graph["denominator"]
    ):
        raise AnalyticsError("results_count_mismatch", "Publication counts differ")
    topics = [
        {
            "rank": rank,
            "topic_id": node["topic_id"],
            "label": node.get("label") or " · ".join(node["terms"][:2]),
            "label_origin": (
                "stored_model_label" if node.get("label") else "first_two_nmf_terms"
            ),
            "top_terms": node["terms"],
            "prepared_documents": node["count"],
            "share_of_prepared_percent": node["share"] * 100,
        }
        for rank, node in enumerate(
            sorted(graph["nodes"], key=lambda node: (-node["count"], node["topic_id"])),
            1,
        )
    ]
    projected_topics = {
        record["topic_id"] for record in study["prediction"]["forecasts"]
    }
    for topic in topics:
        topic["forecast_available"] = topic["topic_id"] in projected_topics
        node = next(n for n in graph["nodes"] if n["topic_id"] == topic["topic_id"])
        selected = [d for d in documents if d["topic_id"] == topic["topic_id"]]
        weights, matches = topic_term_data(archive, release, graph, node, selected)
        topic["frequent_terms"] = [
            {
                "term": row["term"],
                "article_count": row["article_count"],
                "denominator": row["denominator"],
                "document_presence_percent": row["share"] * 100,
                "nmf_weight": row["nmf_weight"],
            }
            for row in term_ranking(weights, matches, len(selected))[:10]
        ]
    prediction = study["prediction"]
    # Explicit fields only: no documents, representative IDs, approval text,
    # software paths, full vocabulary, fitted models or arbitrary report fields.
    result = {
        "schema": "centinela-institutional-results-v1",
        "status": "verified_aggregate_results",
        "release_id": expected_release,
        "catalog_release_id": lineage["catalog_release_id"],
        "study_run_id": study["run_id"],
        "topic_model_id": study["topic_model_id"],
        "catalog_received": received,
        "catalog_accepted": accepted,
        "catalog_rejected": rejected,
        "prepared_documents": graph["denominator"],
        "unassigned_documents": graph["unassigned"],
        "source_year_counts": lineage.get("catalog_profile", {}).get(
            "source_year_counts", {}
        ),
        "preparation": {
            key: study["preparation"][key]
            for key in (
                "input_articles",
                "included",
                "decisions",
                "text_policy",
                "duplicate_policy",
            )
            if key in study["preparation"]
        },
        "protocol": {
            key: study["protocol"][key]
            for key in (
                "start_year",
                "topic_fit_end",
                "validation_end",
                "test_end",
                "min_topic_fit_years",
                "topic_candidates",
                "ridge_alphas",
                "seed",
                "min_df",
                "max_features",
            )
            if key in study["protocol"]
        },
        "topics": topics,
        "series": {
            topic: [
                {
                    key: point[key]
                    for key in (
                        "year",
                        "count",
                        "denominator",
                        "share",
                        "unassigned_documents",
                    )
                }
                for point in points
            ]
            for topic, points in series.items()
        },
        "topic_candidates": [
            {
                **{
                    key: candidate[key]
                    for key in (
                        "topics",
                        "model_id",
                        "mean_npmi",
                        "term_diversity",
                        "iterations",
                    )
                },
                "warning_count": len(candidate.get("warnings", [])),
            }
            for candidate in study["topic_candidates"]
        ],
        "topic_quality": {
            partition: {
                key: study["topic_quality_" + partition][key]
                for key in ("document_count", "mean_npmi", "term_diversity")
            }
            for partition in ("train", "test")
        },
        "prediction": {
            "method": prediction["method"],
            "features": prediction["features"],
            "selected_alpha": prediction["selected_alpha"],
            "forecast_topic_count": len(projected_topics),
            "topics_without_projection": [
                topic["topic_id"] for topic in topics if not topic["forecast_available"]
            ],
            "comparison": comparison,
            "evaluation_records": {
                partition: [
                    {
                        key: record[key]
                        for key in (
                            "topic_id",
                            "year",
                            "observed_through",
                            "observed",
                            "prediction",
                            "baseline_last_value",
                        )
                    }
                    for record in prediction[records]
                ]
                for partition, records in (
                    ("validation", "validation_records"),
                    ("test", "test_records"),
                )
            },
            "projections": [
                {
                    key: record[key]
                    for key in (
                        "topic_id",
                        "year",
                        "observed_through",
                        "prediction",
                        "baseline_last_value",
                    )
                }
                for record in prediction["forecasts"]
            ],
            "global_attributions": [
                {key: feature[key] for key in ("feature", "mean_absolute_attribution")}
                for feature in prediction["global_explanation"]["features"]
            ],
            "local_projection_attributions": [
                {
                    "topic_id": record["topic_id"],
                    "year": record["year"],
                    **{
                        key: record["explanation"][key]
                        for key in (
                            "features",
                            "feature_values",
                            "reference_values",
                            "base_value",
                            "output_value",
                            "contributions",
                            "additivity_residual",
                            "output_scale",
                        )
                    },
                }
                for record in prediction["forecasts"]
            ],
            "attribution_scale": prediction["global_explanation"]["output_scale"],
            "additivity_residual": prediction["fidelity"]["value"],
            "attribution_drift": prediction["stability"]["value"],
            "attribution_drift_n": prediction["stability"]["n"],
            "prediction_intervals_available": prediction.get("intervals") is not None,
        },
        "scope": (
            "Existing institutional publication; no ingestion, fitting or activation. "
            "Shares describe prepared documents, not population coverage. "
            "Term presence uses its topic's documents; NMF weight is not a percent. "
            "The post-cutoff projection is retrospective. "
            "A single topic candidate does not establish optimal topic count. "
            "Login and human evaluation are not checked by this report."
        ),
    }
    if study.get("quality_review"):
        review = study["quality_review"]
        result["quality_review"] = {
            k: review[k]
            for k in (
                "selection_years",
                "previously_observed_years",
                "recommended_by_development",
                "primary_displayed_model",
                "promotion_status",
                "validation_scores",
                "scope",
                "vocabulary_audit",
            )
        }
        result["preparation"]["lexical_audit"] = study["preparation"].get(
            "lexical_audit", {}
        )
        result["prediction"]["selected_variant"] = prediction.get(
            "selected_variant", "unscaled_all"
        )
        result["topic_candidate_diagnostics"] = [
            {
                k: c[k]
                for k in (
                    "topics",
                    "validation_npmi",
                    "validation_diversity",
                    "validation_documents",
                    "validation_coverage",
                    "validation_topic_sizes",
                    "stability",
                )
            }
            for c in study["topic_candidates"]
        ]
    return {**result, "results_sha256": fingerprint(result)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lake", required=True)
    parser.add_argument("--expected-release", required=True)
    args = parser.parse_args()
    print(canonical_json(summarize(args.lake, args.expected_release)))


if __name__ == "__main__":
    main()
