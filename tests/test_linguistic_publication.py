"""Exercise the production linguistic pipeline on deterministic test-only data."""

import json
import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from app import linguistic_release, linguistic_study
from app.core.config import Settings
from app.core.provenance import sha256_file
from app.data.layers import LayerStore
from app.data.models import ModelStore
from app.domain.common import AnalyticsError
from app.layer import _sql_table
from app.main import create_app
from app.research_execution import run_study


def write_corpus(path):
    texts = (
        "island islands population populations ocean archipelago endemic coast "
        "marine coral shore lagoon",
        "forest forests tropical trees conservation timber canopy biomass "
        "woodland leaf soil carbon",
    )
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TABLE articles(article_id TEXT, year TEXT, "
            "publication_date TEXT, document TEXT)"
        )
        rows = []
        for year in range(2000, 2013):
            for topic, text in enumerate(texts):
                for index in range(12 + year % 3):
                    identifier = f"unit-{year}-{topic}-{index}"
                    day = f"{year}-01-01"
                    variation = ("sampling river", "survey terrain", "habitat climate")[
                        index % 3
                    ]
                    rows.append(
                        (
                            identifier,
                            str(year),
                            day,
                            json.dumps(
                                {
                                    "document_id": identifier,
                                    "title": f"{text} {variation} {year} {index}",
                                    "abstract": (
                                        "The evidence from the field and the " f"{text}"
                                    ),
                                    "publication_date": day,
                                }
                            ),
                        )
                    )
        db.executemany("INSERT INTO articles VALUES(?,?,?,?)", rows)
        db.execute("CREATE TABLE manifest(payload TEXT)")
        db.execute(
            "INSERT INTO manifest VALUES(?)",
            (
                json.dumps(
                    {
                        "use_scope": "research_authorized_as_declared",
                        "source_version": "f" * 64,
                        "articles": len(rows),
                    }
                ),
            ),
        )


@pytest.fixture
def lexical_run(tmp_path, monkeypatch):
    corpus = tmp_path / "source.sqlite"
    plan = tmp_path / "plan.txt"
    plan.write_text("Plan fixture only", encoding="utf8")
    write_corpus(corpus)
    digest = sha256_file(corpus)
    settings = {
        "start_year": 2000,
        "topic_fit_end": 2008,
        "validation_end": 2010,
        "test_end": 2012,
        "topic_candidates": [2],
        "ridge_alphas": [1.0],
        "min_df": 1,
        "max_features": 100,
        "approval_reference": "Contract fixture only",
        "rationale": "Fixed partitions for a technical test with no empirical claims",
    }
    protocol = tmp_path / "protocol.json"
    protocol.write_text(json.dumps(settings), encoding="utf8")
    baseline = tmp_path / "baseline"
    run_study(corpus, baseline, settings)
    report = linguistic_release.read(baseline / "report.json")
    base_model = ModelStore(baseline / "models.sqlite").load(report["topic_model_id"])
    archive = LayerStore(tmp_path / "reference", create=True, table_format="delta")
    tables = linguistic_release._derived_tables(
        report, [], baseline / "prepared.sqlite", base_model
    )
    del tables["gold_topic_comparison"], tables["silver_topic_term_articles"]
    tables["silver_articles"] = _sql_table(corpus, "articles", layer="silver")
    parent = archive.publish(
        tables,
        {
            "study_results": {"layer": "gold", "path": baseline / "report.json"},
            "study_topic_models": {
                "layer": "models",
                "path": baseline / "models.sqlite",
            },
            "source_note": {"layer": "bronze", "path": plan},
        },
        {
            "signed_plan_sha256": sha256_file(plan),
            "source_snapshot_sha256": digest,
            "study_run_id": report["run_id"],
        },
    )
    # Keep the same pipeline and chronological partitions on the small test vocabulary.
    monkeypatch.setattr(linguistic_study, "GRID", [("baseline", 2), ("corrected", 2)])
    out = tmp_path / "experiment"
    result = linguistic_study.run(
        corpus,
        baseline / "models.sqlite",
        parent["release_id"],
        base_model["model_id"],
        protocol,
        out,
        workers=2,
    )
    assert result["status"] == "candidate_pending_semantic_review"
    decision = linguistic_release.read(out / "decision.json")
    assert decision["candidate_id"] == "corrected_k2"
    assert sha256_file(corpus) == digest
    experiment = linguistic_release.read(out / "topic-experiment.json")
    assert all(c["validation"]["coverage"] == 1 for c in experiment)
    assert experiment[1]["validation"]["lexical_redundancy"] < (
        experiment[0]["validation"]["lexical_redundancy"]
    )
    evidence = linguistic_release.read(out / "forecast-evidence.json")
    assert evidence["fidelity"]["value"] < 1e-10
    assert len(evidence["xai_sensitivity"]["cases"]) == 2
    assert evidence["paired"]["diagnostic"]["overall"]["ridge"]["n"] == 4
    assert {r["config"]["id"] for r in evidence["additional_references"]} == {
        "last_value",
        "mean3",
        "drift3",
    }
    semantic = tmp_path / "review.json"
    linguistic_release.save(
        semantic,
        {
            "decision": "publish_local",
            "run_id": result["run_id"],
            "model_id": decision["model_id"],
            "topics_reviewed": ["topic-0", "topic-1"],
        },
    )
    return archive, parent, out, plan, semantic


def test_publish_and_query_preserves_historical_release(lexical_run, tmp_path):
    archive, parent, out, plan, semantic = lexical_run
    destination = tmp_path / "candidate"
    result = linguistic_release.publish(archive.root, out, destination, plan, semantic)
    old_id, new_id = parent["release_id"], result["new"]["release_id"]
    assert old_id != new_id and result["parent"]["release_id"] == old_id
    assert result["parent"]["status"] == result["new"]["status"] == "passed"
    assert archive.release()["release_id"] == old_id
    assert LayerStore(destination).release()["parent"] == old_id
    with TestClient(create_app(Settings(lake_directory=destination))) as client:
        path = "/api/v1/topic-map"
        for release in (old_id, new_id):
            payload = client.get(path, params={"release_id": release}).json()
            topic = payload["nodes"][0]["topic_id"]
            filters = {
                "release_id": release,
                "topic_id": topic,
                "start_year": 2007,
                "end_year": 2007,
            }
            response = client.get(path + "/terms", params=filters)
            assert response.status_code == 200
            terms = response.json()
            term = next(t for t in terms["items"] if t["article_count"])
            params = {
                **filters,
                "term": term["term"],
                "representative": True,
                "limit": 3,
            }
            docs = client.get(path + "/documents", params=params).json()
            page = client.get(
                path + "/documents", params={**params, "offset": 3}
            ).json()
            chronological = client.get(
                path + "/documents",
                params={**params, "representative": False, "limit": 50},
            ).json()
            for ordering in ("affinity", "year_desc", "year_asc"):
                full = client.get(
                    path + "/documents",
                    params={
                        "release_id": release,
                        "topic_id": topic,
                        "sort": ordering,
                        "limit": 50,
                    },
                ).json()
                first = client.get(
                    path + "/documents",
                    params={
                        "release_id": release,
                        "topic_id": topic,
                        "sort": ordering,
                        "limit": 5,
                    },
                ).json()
                second = client.get(
                    path + "/documents",
                    params={
                        "release_id": release,
                        "topic_id": topic,
                        "sort": ordering,
                        "limit": 5,
                        "offset": 5,
                    },
                ).json()
                assert first["items"] + second["items"] == full["items"][:10]
                key = (
                    (lambda d: (-d["assignment_share"], d["article_id"]))
                    if ordering == "affinity"
                    else (
                        lambda d, ordering=ordering: (
                            (-d["year"] if ordering == "year_desc" else d["year"]),
                            d["article_id"],
                        )
                    )
                )
                assert full["items"] == sorted(full["items"], key=key)
                assert all(
                    "assignment_share" in d and d["abstract_excerpt"]
                    for d in full["items"]
                )
            assert (
                client.get(
                    path + "/documents",
                    params={"release_id": release, "sort": "affinity"},
                ).status_code
                == 422
            )
            assert (
                client.get(
                    path + "/documents",
                    params={"release_id": release, "sort": "invalid"},
                ).status_code
                == 422
            )
            by_id = {d["article_id"]: d for d in chronological["items"]}
            for document in docs["items"]:
                assert (
                    by_id[document["article_id"]]["assignment_share"]
                    == document["assignment_share"]
                )
                assert (
                    by_id[document["article_id"]]["abstract_excerpt"]
                    == document["abstract_excerpt"]
                )
            assert docs["total"] == term["article_count"]
            assert term["share"] == term["article_count"] / terms["denominator"]
            assert all(
                d["year"] == 2007 and d["abstract_excerpt"] for d in docs["items"]
            )
            assert {d["article_id"] for d in docs["items"]}.isdisjoint(
                d["article_id"] for d in page["items"]
            )
            assert (
                client.get(
                    path + "/documents", params={**filters, "term": "absent-model-term"}
                ).status_code
                == 404
            )
            empty = client.get(
                path + "/terms",
                params={**filters, "start_year": 2022, "end_year": 2022},
            ).json()
            assert empty["denominator"] == 0
            assert all(x["article_count"] == x["share"] == 0 for x in empty["items"])
        response = client.get("/api/v1/study", params={"release_id": new_id})
        assert response.status_code == 200
        data = response.json()
        assert data["topic_comparison"]["selected_by_validation"] == "corrected_k2"
        assert data["forecast_comparison"]["diagnostic_scope"] == (
            "previously_observed_exploratory"
        )


def test_reject_cross_run_review_and_tampered_artifact(lexical_run, tmp_path):
    archive, parent, out, plan, semantic = lexical_run
    destination = tmp_path / "candidate"
    review = linguistic_release.read(semantic)
    linguistic_release.save(semantic, {**review, "run_id": "wrong"})
    with pytest.raises(AnalyticsError, match="matching technical semantic review"):
        linguistic_release.publish(archive.root, out, destination, plan, semantic)
    linguistic_release.save(semantic, review)
    (out / "forecast-models.json").write_text("[]", encoding="utf8")
    with pytest.raises(AnalyticsError, match="artifact changed"):
        linguistic_release.publish(archive.root, out, destination, plan, semantic)
    assert not destination.exists()
    assert archive.release()["release_id"] == parent["release_id"]


@pytest.mark.parametrize(
    "overrides",
    [
        {"coverage": 0.98},
        {"common_reference_npmi": 0.10},
        {"lexical_redundancy": 2},
        {"topic_sizes": [20, 19]},
    ],
)
def test_selection_retains_reference_when_a_gate_fails(overrides):
    metrics = {
        "coverage": 1.0,
        "common_reference_npmi": 0.25,
        "lexical_redundancy": 1,
        "topic_sizes": [30, 30],
    }
    baseline = {"k": 2, "validation": {**metrics, "lexical_redundancy": 2}}
    candidate = {"k": 2, "seed_stability": 0.8, "validation": metrics}
    assert linguistic_study.choice([baseline, candidate]) is candidate
    assert (
        linguistic_study.choice(
            [baseline, {**candidate, "validation": {**metrics, **overrides}}]
        )
        is None
    )
    assert (
        linguistic_study.choice([baseline, {**candidate, "seed_stability": 0.5}])
        is None
    )
