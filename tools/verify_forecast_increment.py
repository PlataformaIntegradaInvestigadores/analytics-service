"""Replay the forecast comparison and freeze the published one-year estimates."""

import argparse
import json
from pathlib import Path

from app.data.layers import LayerStore
from app.domain.common import canonical_json, fingerprint
from app.domain.forecast_evidence import forecast_comparison
from app.domain.forecast_review import compare_annual, error_breakdown


def evidence(archive, release_id):
    release = archive.release(release_id)
    study = json.loads(archive.read_blob(release, "study_results"))
    digest = study.pop("report_sha256")
    if fingerprint(study) != digest:
        raise ValueError("Study checksum does not match its publication")
    series, protocol = study["series"], study["protocol"]
    published = forecast_comparison(series, protocol, study["prediction"])
    trial, models = compare_annual(series, protocol)
    end = protocol["test_end"]
    model_diagnostics = {}
    for candidate in trial["candidates"]:
        groups = {}
        for name, lower, upper in (
            ("validation", protocol["topic_fit_end"], protocol["validation_end"]),
            ("diagnostic", protocol["validation_end"], end),
        ):
            groups[name] = error_breakdown(
                [row for row in candidate["records"] if lower < row["year"] <= upper]
            )
        model_diagnostics[candidate["config"]["id"]] = groups
    frozen = {
        "release_id": release["release_id"],
        "source_snapshot_sha256": release["lineage"]["source_snapshot_sha256"],
        "run_id": study["run_id"],
        "topic_model_id": study["topic_model_id"],
        "study_sha256": digest,
        "observed_through": end,
        "projection_year": end + 1,
        "series_sha256": fingerprint(series),
        "projections": {
            row["topic_id"]: {
                "ridge": row["prediction"],
                "ridge_model_id": row["model_id"],
                "last_value": row["baseline_last_value"],
                **published["alternative_projections"][row["topic_id"]],
            }
            for row in study["prediction"]["forecasts"]
        },
    }
    return {
        "freeze": frozen,
        "freeze_sha256": fingerprint(frozen),
        "comparison": trial,
        "breakdown": model_diagnostics,
        "model_count": len(models),
        "institutional_observations_used": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lake", type=Path, required=True)
    parser.add_argument("--release-id", required=True)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    result = evidence(LayerStore(args.lake), args.release_id)
    with args.out.open("x", encoding="utf-8") as stream:
        stream.write(canonical_json(result))
    print(
        canonical_json(
            {
                "freeze_sha256": result["freeze_sha256"],
                "comparison_selected": result["comparison"]["selected_by_development"],
                "candidate_count": result["comparison"]["candidate_count"],
            }
        )
    )


if __name__ == "__main__":
    main()
