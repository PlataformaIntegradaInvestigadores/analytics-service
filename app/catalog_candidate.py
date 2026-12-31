"""Build an unpromoted quality candidate from a pinned institutional intake."""

import argparse
import json
from collections import Counter
from pathlib import Path

from app.application.topic_map import frozen_study
from app.catalog_publication import prepare, publish
from app.catalog_results import summarize
from app.catalog_verify import verify
from app.core.provenance import sha256_file
from app.data.layers import LayerStore
from app.domain.common import AnalyticsError, canonical_json, fingerprint
from app.research_execution import run_study
from app.schemas.study import StudyProtocol


def _memberships(archive, release):
    assignments = {
        r["document_id"]: r["topic_id"] or "unassigned"
        for r in archive.read_table(release, "silver_topic_assignments")
    }
    return {
        r["article_id"]: assignments[r["document_id"]]
        for r in archive.read_table(release, "silver_prepared_documents")
    }


def build(intake, baseline, work, plan, protocol):
    work, plan = Path(work).resolve(), Path(plan).resolve()
    if (work.exists() and (not work.is_dir() or any(work.iterdir()))) or any(
        work.is_relative_to(root)
        for root in (
            Path(__file__).resolve().parents[1],
            Path(intake).resolve(),
            Path(baseline).resolve(),
        )
    ):
        raise AnalyticsError(
            "candidate_output", "Use a new external candidate directory"
        )
    archive = LayerStore(baseline)
    parent = archive.release()
    archive.verify(parent["release_id"])
    if parent["lineage"].get("source") != "centinela-platform-api":
        raise AnalyticsError("candidate_source", "Institutional baseline required")
    source = LayerStore(intake)
    source_id = parent["lineage"]["catalog_release_id"]
    source.verify(source_id)
    policy = StudyProtocol.model_validate(protocol)
    if not policy.institutional_quality:
        raise AnalyticsError(
            "candidate_protocol", "Explicit quality and exposure protocol required"
        )
    baseline_study = frozen_study(archive, parent)
    if [
        getattr(policy, k)
        for k in ("start_year", "topic_fit_end", "validation_end", "test_end")
    ] != [
        baseline_study["protocol"][k]
        for k in ("start_year", "topic_fit_end", "validation_end", "test_end")
    ]:
        raise AnalyticsError(
            "candidate_protocol", "Preserve baseline temporal boundaries"
        )
    if sha256_file(plan) != parent["lineage"]["signed_plan_sha256"]:
        raise AnalyticsError("candidate_plan", "Signed plan differs from the baseline")
    work.mkdir(parents=True, exist_ok=True)
    baseline_before = parent["release_id"]
    corpus = work / "prepared-source.sqlite"
    manifest = prepare(intake, source_id, corpus, institutional_quality=True)
    run_study(corpus, work / "study", policy.model_dump())
    publish(intake, source_id, corpus, work / "study", plan, work / "publication")
    checked = verify(work / "publication")
    candidate = LayerStore(work / "publication")
    release = candidate.release()
    summary = summarize(work / "publication", release["release_id"])
    old_topics = _memberships(archive, parent)
    new_topics = _memberships(candidate, release)
    old, new = set(old_topics), set(new_topics)
    shared = old & new
    transitions = Counter((old_topics[a], new_topics[a]) for a in shared)
    support = Counter(old_topics[a] for a in shared)
    comparison = {
        "baseline_release_id": baseline_before,
        "candidate_release_id": release["release_id"],
        "catalog_release_id": source_id,
        "source_version_preserved": manifest["source_version"]
        == parent["lineage"]["dataset"],
        "baseline_unchanged": archive.release()["release_id"] == baseline_before,
        "cohort": {
            "baseline": len(old),
            "candidate": len(new),
            "shared": len(old & new),
            "removed": len(old - new),
            "added": len(new - old),
        },
        "topic_transitions": [
            {
                "baseline_topic": left,
                "candidate_topic": right,
                "documents": count,
                "baseline_shared_documents": support[left],
                "share_within_baseline_shared": count / support[left],
            }
            for (left, right), count in sorted(transitions.items())
        ],
        "baseline_topic_count": len(baseline_study["topics"]),
        "candidate_topic_count": len(summary["topics"]),
        "forecast_mae_cross_release_comparable": False,
        "interpretation": (
            "Topic definitions may change even for equal k/cohort. Compare "
            "methods within each frozen candidate; do not claim predictive "
            "improvement from reaggregation."
        ),
        "observed_evaluation_years": policy.previously_observed_years,
        "scientific_review_required": True,
    }
    if (
        not comparison["baseline_unchanged"]
        or not comparison["source_version_preserved"]
    ):
        raise AnalyticsError("candidate_source_changed", "Baseline identity changed")
    for filename, value in (
        ("verification.json", checked),
        ("quality-comparison.json", comparison),
        ("quality-results.json", summary),
    ):
        (work / filename).write_text(canonical_json(value), encoding="utf-8")
    receipt = {
        "status": "quality_candidate_verified_not_activated",
        "verification": checked,
        "comparison": comparison,
        "results_sha256": summary["results_sha256"],
        "protocol_sha256": fingerprint(policy.model_dump()),
    }
    (work / "completion.json").write_text(canonical_json(receipt), encoding="utf-8")
    return receipt


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("intake", "baseline", "work", "plan", "protocol"):
        p.add_argument("--" + name, required=True, type=Path)
    a = p.parse_args()
    result = build(
        a.intake,
        a.baseline,
        a.work,
        a.plan,
        json.loads(a.protocol.read_text(encoding="utf-8")),
    )
    print(canonical_json(result))


if __name__ == "__main__":
    main()
