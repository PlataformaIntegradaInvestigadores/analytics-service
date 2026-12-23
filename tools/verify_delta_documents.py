"""Verify equivalent corpus reads over Delta and the source snapshot."""

import argparse
import hashlib
import math
from pathlib import Path
from time import perf_counter

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.provenance import sha256_file
from app.data.layers import LayerStore
from app.domain.common import canonical_json
from app.main import create_app

CORPUS = "/api/v1/corpus/"


def verify(lake, source, plan, release_id=None):
    archive = LayerStore(lake)
    release = archive.release(release_id)
    identifier = release["release_id"]
    lineage = release["lineage"]
    source_hash = sha256_file(source)
    assert source_hash == lineage["source_snapshot_sha256"], "Unmatched SQL snapshot"
    assert sha256_file(plan) == lineage["signed_plan_sha256"], "Unmatched plan"
    catalog_hash = sha256_file(archive.catalog)
    checks = []

    with (
        TestClient(create_app(Settings(lake_directory=lake))) as delta,
        TestClient(create_app(Settings(corpus_database=source))) as legacy,
    ):

        def read(client, path, params=None):
            response = client.get(path, params=params)
            assert response.status_code == 200, (path, response.status_code)
            return response

        def compare(endpoint, params=None):
            query = params or {}
            actual = read(delta, CORPUS + endpoint, {**query, "release_id": identifier})
            expected = read(legacy, CORPUS + endpoint, query)
            assert actual.headers["x-analytics-release"] == identifier
            assert actual.headers["x-analytics-corpus-backend"] == "delta"
            assert actual.json() == expected.json(), (endpoint, query)
            return actual.json()

        start = perf_counter()
        metadata = read(delta, CORPUS + "summary", {"release_id": identifier}).json()
        initial_seconds = round(perf_counter() - start, 3)
        reference = read(legacy, CORPUS + "summary").json()
        assert metadata["release_id"] == identifier
        assert metadata["status"] == reference["status"]
        assert metadata["training"] == reference["training"]
        assert all(
            reference["diagnostics"][key] == value
            for key, value in metadata["diagnostics"].items()
        )
        count = metadata["diagnostics"]["articles"]
        assert count == release["tables"]["silver_articles"]["rows"]

        # Compare every row in the list, including the last partial page.
        digest = hashlib.sha256()
        seen = 0
        sampled = []
        start = perf_counter()
        for offset in range(0, count, 100):
            page = compare("articles", {"limit": 100, "offset": offset})
            assert page["total"] == count
            if offset % 2500 == 0:
                sampled.append(page["items"][0]["article_id"])
            for row in page["items"]:
                digest.update((canonical_json(row) + "\n").encode())
                seen += 1
        assert seen == count
        parity_seconds = round(perf_counter() - start, 3)
        checks.append("all_ordered_article_rows_and_page_totals")

        descriptor_page = compare("descriptors", {"limit": 5})
        compare("descriptors", {"offset": descriptor_page["total"]})
        years = sorted(metadata["diagnostics"]["articles_by_year"])
        top_term = descriptor_page["items"][0]["descriptor"]
        for year in (years[0], years[len(years) // 2], years[-1]):
            for with_abstract in (True, False):
                compare("articles", {"year": year, "has_abstract": with_abstract})
        compare("articles", {"descriptor": top_term.upper()})
        compare("articles", {"descriptor": "__verifier_empty_filter__"})
        compare("articles", {"offset": count})
        compare("filter-options", {"kind": "descriptor", "q": top_term[:8]})

        with_author = None
        for article_id in sampled:
            detail = compare("articles/" + article_id)
            if with_author is None and detail["authors"]:
                with_author = detail["authors"][0]
        assert with_author is not None
        compare("articles", {"author": with_author, "descriptor": top_term})
        compare("filter-options", {"kind": "author", "q": with_author})
        compare("filter-options", {"kind": "author", "q": "gar"})
        checks.extend(("filters_descriptors_suggestions", "sampled_document_details"))

        # Preparation remains independently configured. Compare the read-only facts.
        delta_quality = read(delta, CORPUS + "quality").json()
        legacy_quality = read(legacy, CORPUS + "quality").json()
        for item in ("preview_enabled", "save_enabled"):
            assert delta_quality.pop(item) is False
            legacy_quality.pop(item)
        assert delta_quality == legacy_quality
        checks.append("published_quality_diagnostics")

        for params, status in [
            ({"release_id": "0" * 64}, 404),
            ({"release_id": "malformed"}, 422),
        ]:
            assert delta.get(CORPUS + "summary", params=params).status_code == status
        assert delta.get(CORPUS + "articles/absent-for-check").status_code == 404
        checks.append("absent_release_invalid_release_absent_article")

        query = {"release_id": identifier}
        study = read(delta, "/api/v1/study", query).json()
        assert study["storage_lineage"]["release_id"] == identifier
        assert study["run_id"] == lineage["study_run_id"]
        start_year, end_year = (
            study["protocol"]["validation_end"] + 1,
            study["protocol"]["test_end"],
        )
        period = {**query, "start_year": start_year, "end_year": end_year}
        topic_map = read(delta, "/api/v1/topic-map", period).json()
        assert topic_map["release_id"] == identifier
        assert topic_map["model_id"] == study["topic_model_id"]
        node = max(topic_map["nodes"], key=lambda item: item["count"])
        scope = {**period, "topic_id": node["topic_id"]}
        ranking = read(delta, "/api/v1/topic-map/terms", scope).json()
        term = next(row for row in ranking["items"] if row["article_count"])
        topic_docs = read(
            delta,
            "/api/v1/topic-map/documents",
            {**scope, "term": term["term"], "representative": "true", "limit": 5},
        ).json()
        assert topic_docs["release_id"] == ranking["release_id"] == identifier
        assert topic_docs["model_id"] == ranking["model_id"] == topic_map["model_id"]
        assert topic_docs["total"] == term["article_count"]
        assert ranking["denominator"] == node["count"] == term["denominator"]
        assert math.isclose(term["share"], term["article_count"] / node["count"])
        actual_years = [
            row
            for row in archive.read_table(release, "gold_annual_series")
            if row["topic_id"] == node["topic_id"]
            and start_year <= row["year"] <= end_year
        ]
        assert node["count"] == sum(row["count"] for row in actual_years)
        assert topic_map["denominator"] == sum(
            row["denominator"] for row in actual_years
        )
        for entry in topic_docs["items"]:
            detail = read(
                delta, CORPUS + "articles/" + entry["article_id"], query
            ).json()
            assert entry["title"] == detail["document"]["title"]
        forecast = next(
            row
            for row in study["prediction"]["forecasts"]
            if row["topic_id"] == node["topic_id"]
        )
        explanation = forecast["explanation"]
        assert math.isclose(
            explanation["base_value"] + sum(explanation["contributions"]),
            explanation["output_value"],
            rel_tol=1e-9,
            abs_tol=1e-9,
        )
        checks.append("map_terms_document_titles_annual_delta_series_and_forecast_xai")

    assert (
        sha256_file(source) == source_hash
        and sha256_file(archive.catalog) == catalog_hash
    )
    return {
        "status": "passed",
        "release_id": identifier,
        "study_run_id": lineage["study_run_id"],
        "model_id": study["topic_model_id"],
        "topics": len(topic_map["nodes"]),
        "catalog_documents": count,
        "rows_compared": seen,
        "ordered_article_response_sha256": digest.hexdigest(),
        "details_compared": len(sampled),
        "source_snapshot_sha256": source_hash,
        "signed_plan_sha256": lineage["signed_plan_sha256"],
        "initial_delta_summary_seconds": initial_seconds,
        "full_api_parity_seconds": parity_seconds,
        "checks": checks,
        "source_and_release_catalog_unchanged": True,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("lake", "source", "plan"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--release-id")
    options = parser.parse_args()
    result = verify(options.lake, options.source, options.plan, options.release_id)
    print(canonical_json(result))


if __name__ == "__main__":
    main()
