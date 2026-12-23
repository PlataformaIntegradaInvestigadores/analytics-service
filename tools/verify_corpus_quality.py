"""Reconcile frozen corpus scope, textual transformations and derived assets."""

import argparse
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

from app.application.topic_map import frozen_map
from app.core.provenance import sha256_file
from app.data.documents import read_database
from app.data.layers import LayerStore
from app.domain.common import canonical_json, fingerprint
from app.domain.linguistic_quality import normalize_model_text
from app.research_execution import prepare_text


def verify(lake, source, plan, release_id):
    archive = LayerStore(lake)
    release = archive.release(release_id)
    hashes = (sha256_file(source), sha256_file(plan))
    assert hashes == (
        release["lineage"]["source_snapshot_sha256"],
        release["lineage"]["signed_plan_sha256"],
    )
    assert release["lineage"]["preprocessing"] == "centinela-lexical-v2"
    report = json.loads(archive.read_blob(release, "study_results"))
    assert report["run_id"] == release["lineage"]["study_run_id"]
    model_id = report["topic_model_id"]
    assert fingerprint(archive.read_topic_model(release, model_id)) == model_id

    rows = archive.read_table(release, "silver_prepared_documents")
    members = {row["article_id"]: row for row in rows}
    assert len(members) == len(rows) == report["preparation"]["included"]
    years = Counter()
    changed = Counter()
    source_count = 0
    with read_database(source) as db:
        for article, payload in db.execute("SELECT article_id,document FROM articles"):
            source_count += 1
            if article not in members:
                continue
            record = json.loads(payload)
            row = members.pop(article)
            assert row["document_id"] == record["document_id"]
            assert row["year"] == int(record["publication_date"][:4])
            raw = prepare_text(record["title"], record["abstract"])
            assert raw["has_abstract"]
            normalized, language = normalize_model_text(raw["text"])
            assert row["text"] == normalized
            years[row["year"]] += 1
            changed[language] += normalized != raw["text"]
    assert not members
    assert source_count == report["preparation"]["input_articles"]
    exclusions = report["preparation"]["decisions"]
    assert sum(exclusions.values()) == source_count
    assert exclusions["included"] == len(rows)
    tables = archive.read_table(release, "silver_topic_term_articles")
    index = defaultdict(set)
    for record in tables:
        topic_term = (record["topic_id"], record["term"])
        assert record["article_id"] not in index[topic_term]
        index[topic_term].add(record["article_id"])
    graph, observations = frozen_map(archive, release)
    assigned = defaultdict(set)
    for document in observations:
        if document["topic_id"] is not None:
            assigned[document["topic_id"]].add(document["article_id"])
    assert all(ids <= assigned[topic] for (topic, _), ids in index.items())
    assert graph["denominator"] == len(rows)
    assert sum(node["count"] for node in graph["nodes"]) + graph["unassigned"] == len(
        rows
    )
    series = archive.read_table(release, "gold_annual_series")
    assert all(point["denominator"] == years[point["year"]] for point in series)
    for row in report["prediction"]["forecasts"]:
        explanation = row["explanation"]
        assert math.isclose(
            explanation["base_value"] + math.fsum(explanation["contributions"]),
            explanation["output_value"],
            abs_tol=1e-9,
            rel_tol=1e-9,
        )
    assert (sha256_file(source), sha256_file(plan)) == hashes
    return {
        "status": "passed",
        "release_id": release["release_id"],
        "model_id": model_id,
        "source_count": source_count,
        "prepared_count": len(rows),
        "cohort_by_year": dict(years),
        "transformed_by_language_hint": dict(changed),
        "preparation_decisions": exclusions,
        "term_article_memberships_checked": len(tables),
        "year_topic_rows_checked": len(series),
        "forecast_additive_checks": len(report["prediction"]["forecasts"]),
        "source_and_plan_unchanged": True,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("lake", "source", "plan"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--release-id", required=True)
    args = parser.parse_args()
    print(canonical_json(verify(args.lake, args.source, args.plan, args.release_id)))


if __name__ == "__main__":
    main()
