"""Replay a pinned intake through a new candidate; never modify its baseline."""

import json
import sqlite3
from contextlib import closing

import httpx
import pytest
from test_linguistic_publication import write_corpus

from app import catalog_candidate
from app.catalog import ingest
from app.catalog_publication import prepare, publish
from app.catalog_results import summarize
from app.core.provenance import sha256_file
from app.data.layers import LayerStore
from app.domain.common import AnalyticsError, fingerprint
from app.research_execution import run_study


@pytest.fixture(scope="module")
def candidate_archive(tmp_path_factory):
    root = tmp_path_factory.mktemp("quality-contract")
    source = root / "source.sqlite"
    write_corpus(source)
    with closing(sqlite3.connect(source)) as db:
        records = [
            dict(json.loads(row[0]), scopus_id=row[1])
            for row in db.execute(
                "SELECT document,article_id FROM articles ORDER BY article_id"
            )
        ]

    def handler(request):
        page = int(request.url.params["page"])
        size = int(request.url.params["page_size"])
        return httpx.Response(
            200,
            json={
                "total": len(records),
                "articles": records[(page - 1) * size : page * size],
                "next_page": page + 1 if page * size < len(records) else None,
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        load = ingest(
            "http://search-service:8001/api-se/v1/articles/",
            root / "lake",
            "Contract fixture",
            page_size=100,
            client=client,
        )
    intake = root / "lake/catalog-intake"
    corpus = root / "legacy.sqlite"
    prepare(intake, load["release_id"], corpus)
    protocol = {
        "start_year": 2000,
        "topic_fit_end": 2008,
        "validation_end": 2010,
        "test_end": 2012,
        "topic_candidates": [2],
        "ridge_alphas": [1.0],
        "min_df": 1,
        "max_features": 100,
        "approval_reference": "Test fixture",
        "rationale": "Contract fixture without empirical performance claims",
    }
    run_study(corpus, root / "baseline-study", protocol)
    plan = root / "plan.pdf"
    plan.write_bytes(b"Signed plan fixture")
    baseline = root / "baseline"
    publish(intake, load["release_id"], corpus, root / "baseline-study", plan, baseline)
    protocol.update(
        institutional_quality=True,
        topic_seeds=[42, 101],
        topic_candidates=[2, 3],
        ridge_variants=["unscaled_all", "scaled_lags"],
        previously_observed_years=[2009, 2010, 2011, 2012],
    )
    before = LayerStore(baseline).release()["release_id"]
    receipt = catalog_candidate.build(
        intake, baseline, root / "candidate", plan, protocol
    )
    return root, intake, baseline, plan, protocol, before, receipt


def test_candidate_is_reproducible_separate_and_queryable(candidate_archive):
    root, intake, baseline, plan, protocol, before, receipt = candidate_archive
    assert receipt["status"] == "quality_candidate_verified_not_activated"
    assert receipt["comparison"]["baseline_unchanged"]
    assert receipt["comparison"]["source_version_preserved"]
    assert receipt["comparison"]["forecast_mae_cross_release_comparable"] is False
    assert (
        sum(row["documents"] for row in receipt["comparison"]["topic_transitions"])
        == receipt["comparison"]["cohort"]["shared"]
    )
    assert LayerStore(baseline).release()["release_id"] == before
    work = root / "candidate"
    candidate = LayerStore(work / "publication").release()["release_id"]
    result = summarize(work / "publication", candidate)
    assert result["results_sha256"] == receipt["results_sha256"]
    assert fingerprint({k: v for k, v in result.items() if k != "results_sha256"}) == (
        result["results_sha256"]
    )
    review = result["quality_review"]
    assert review["previously_observed_years"] == [2009, 2010, 2011, 2012]
    assert review["recommended_by_development"] in {
        "ridge",
        "last_value",
        "mean3",
        "drift3",
    }
    assert review["vocabulary_audit"]["review_required"]
    assert len(result["topic_candidate_diagnostics"]) == 2
    assert len(result["topic_candidate_diagnostics"][0]["stability"]["results"]) == 1
    assert "article_id" not in json.dumps(result)
    assert "Signed plan fixture" not in json.dumps(result)
    with closing(sqlite3.connect(work / "prepared-source.sqlite")) as db:
        normalized, original = map(
            json.loads,
            db.execute("SELECT document,original FROM articles LIMIT 1").fetchone(),
        )
        assert "document_id" in original
        assert original["title"] != normalized["title"]
        assert "islands" in original["title"]
    assert (
        sha256_file(plan)
        == LayerStore(baseline).release()["lineage"]["signed_plan_sha256"]
    )


@pytest.mark.parametrize("error", ["occupied", "protocol", "years", "plan", "inside"])
def test_candidate_rejects_unsafe_or_incompatible_replay(
    candidate_archive, tmp_path, error
):
    _, intake, baseline, plan, protocol, _, _ = candidate_archive
    p = dict(protocol)
    work = tmp_path / "new-candidate"
    if error == "occupied":
        work.mkdir()
        (work / "do-not-overwrite").touch()
    if error == "protocol":
        p["institutional_quality"] = False
    if error == "years":
        p["test_end"] = 2013
        p["previously_observed_years"] = list(range(2009, 2014))
    if error == "plan":
        plan = tmp_path / "wrong.pdf"
        plan.write_bytes(b"Different plan")
    if error == "inside":
        work = intake / "must-not-write"
    with pytest.raises(AnalyticsError):
        catalog_candidate.build(intake, baseline, work, plan, p)


def test_candidate_cli_passes_only_explicit_paths(monkeypatch, tmp_path, capsys):
    protocol = tmp_path / "protocol.json"
    protocol.write_text('{"explicit":true}')
    monkeypatch.setattr(
        "sys.argv",
        [
            "candidate",
            "--intake",
            "in",
            "--baseline",
            "base",
            "--work",
            "out",
            "--plan",
            "plan.pdf",
            "--protocol",
            str(protocol),
        ],
    )

    def build(*args):
        assert args[-1] == {"explicit": True}
        return {"status": "candidate"}

    monkeypatch.setattr(catalog_candidate, "build", build)
    catalog_candidate.main()
    assert json.loads(capsys.readouterr().out) == {"status": "candidate"}
