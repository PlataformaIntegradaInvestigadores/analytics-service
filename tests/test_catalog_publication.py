"""Run HTTP intake, real modelling, Delta publication and read APIs together."""

import json
import sqlite3
from contextlib import closing

import httpx
import pytest
from fastapi.testclient import TestClient
from test_linguistic_publication import write_corpus

from app.catalog import ingest
from app.catalog_publication import prepare, publish
from app.catalog_results import summarize
from app.core.config import Settings
from app.data.layers import LayerStore
from app.domain.common import AnalyticsError
from app.main import create_app
from app.research_execution import run_study


@pytest.mark.parametrize(
    "with_rejection,shared_doi,short_window",
    [(False, False, False), (True, False, False), (True, True, True)],
)
def test_catalogue_to_queryable_analytical_publication(
    tmp_path, monkeypatch, with_rejection, shared_doi, short_window
):
    source = tmp_path / "source.sqlite"
    write_corpus(source)
    with closing(sqlite3.connect(source)) as db:
        records = [
            dict(json.loads(row[0]), scopus_id=row[1])
            for row in db.execute(
                "SELECT document,article_id FROM articles ORDER BY article_id"
            )
        ]

    if short_window:
        records = [r for r in records if int(r["publication_date"][:4]) >= 2007]
        # Twenty requested components require sufficiently diverse training
        # texts; the legacy fixture contains only two lexical families.
        families = [
            "marine coral ocean reef",
            "forest woodland canopy timber",
            "patient clinical hospital therapy",
            "quantum photon particle spin",
            "software compiler programming algorithm",
            "galaxy stellar cosmic telescope",
            "volcano seismic magma eruption",
            "river watershed hydrology stream",
            "crop irrigation harvest agriculture",
            "robot actuator sensor automation",
            "gene genome molecular sequence",
            "battery electrode lithium voltage",
            "education classroom student curriculum",
            "economy finance market inflation",
            "architecture concrete building construction",
            "protein enzyme metabolism peptide",
            "solar wind renewable turbine",
            "transport traffic vehicle highway",
            "archaeology artifact ancient excavation",
            "polymer material composite tensile",
        ]
        for index, record in enumerate(records):
            record["publication_date"] = (
                str(int(record["publication_date"][:4]) + 12) + "-01-01"
            )
            family = families[index % len(families)]
            record["title"] = family + " technical fixture " + record["scopus_id"]
            record["abstract"] = (family + " ") * 5 + "observed technical measurements"
    if shared_doi:
        for record in records:
            record["doi"] = "10.1234/technical-shared-doi"
    wire_records = records + (
        [dict(records[0], scopus_id="invalid-title-fixture", title="")]
        if with_rejection
        else []
    )

    def handler(request):
        page = int(request.url.params["page"])
        size = int(request.url.params["page_size"])
        return httpx.Response(
            200,
            json={
                "total": len(wire_records),
                "articles": wire_records[(page - 1) * size : page * size],
                "next_page": page + 1 if page * size < len(wire_records) else None,
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        loaded = ingest(
            "http://search-service:8001/api-se/v1/articles/",
            tmp_path / "lake",
            "Contract test",
            page_size=100,
            client=client,
        )
    intake = tmp_path / "lake" / "catalog-intake"
    corpus = tmp_path / "corpus.sqlite"
    manifest = prepare(intake, loaded["release_id"], corpus)
    assert manifest["articles"] == len(records)
    assert manifest["document_identity_policy"] == "centinela-platform-scopus-v1"
    with closing(sqlite3.connect(corpus)) as db:
        rows = list(db.execute("SELECT article_id,document,original FROM articles"))
    assert len({json.loads(r[1])["document_id"] for r in rows}) == len(records)
    if shared_doi:
        assert all(
            json.loads(r[1])["doi"] == "10.1234/technical-shared-doi" for r in rows
        )
        assert all(json.loads(r[2])["document_id"].startswith("doi:") for r in rows)
    protocol = {
        "start_year": 2000,
        "topic_fit_end": 2008,
        "validation_end": 2010,
        "test_end": 2012,
        "topic_candidates": [2],
        "ridge_alphas": [1.0],
        "min_df": 1,
        "max_features": 100,
        "approval_reference": "Technical contract fixture",
        "rationale": "Prespecified partitions for technical contract validation",
    }
    if short_window:
        protocol.update(
            start_year=2019,
            topic_fit_end=2022,
            validation_end=2023,
            test_end=2024,
            min_topic_fit_years=4,
            topic_candidates=[20],
            max_features=1000,
        )
    run_study(corpus, tmp_path / "study", protocol)
    plan = tmp_path / "plan.pdf"
    plan.write_bytes(b"Plan fixture")
    target = tmp_path / "publication"
    result = publish(
        intake, loaded["release_id"], corpus, tmp_path / "study", plan, target
    )
    assert result["status"] == "passed"
    archive = LayerStore(target)
    release = archive.release()
    assert release["lineage"]["catalog_release_id"] == loaded["release_id"]
    aggregate = summarize(target, result["release_id"])
    assert aggregate["catalog_received"] == len(wire_records)
    assert len(aggregate["topics"]) == protocol["topic_candidates"][0]
    projected_topics = {p["topic_id"] for p in aggregate["prediction"]["projections"]}
    assert projected_topics == set(aggregate["series"])
    assert projected_topics <= {t["topic_id"] for t in aggregate["topics"]}
    assert {
        a["topic_id"] for a in aggregate["prediction"]["local_projection_attributions"]
    } == projected_topics
    assert aggregate["prediction"]["forecast_topic_count"] == len(projected_topics)
    assert {
        t["topic_id"] for t in aggregate["topics"] if not t["forecast_available"]
    } == set(aggregate["prediction"]["topics_without_projection"])
    assert (
        aggregate["prediction"]["attribution_scale"] == "log1p_snapshot_article_count"
    )
    assert (
        sum(t["prepared_documents"] for t in aggregate["topics"])
        + aggregate["unassigned_documents"]
        == aggregate["prepared_documents"]
    )
    for topic in aggregate["topics"]:
        for term in topic["frequent_terms"]:
            assert 0 <= term["article_count"] <= term["denominator"]
            assert 0 <= term["document_presence_percent"] <= 100
    for private in ("approval_reference", "representative_article_ids", "article_id"):
        assert private not in json.dumps(aggregate)
    with TestClient(
        create_app(Settings(lake_directory=target, corpus_read_backend="delta"))
    ) as client:
        pending = client.get("/api/v1/study/review")
        assert pending.status_code == 503
        assert pending.json()["detail"]["code"] == "review_pending"
        study = client.get("/api/v1/study")
        assert study.status_code == 200, study.text
        graph = client.get("/api/v1/topic-map")
        assert graph.status_code == 200, graph.text
        data = graph.json()
        assert (
            sum(n["count"] for n in data["nodes"]) + data["unassigned"]
            == data["denominator"]
        )
        assert data["model_id"] == study.json()["topic_model_id"]
        docs = client.get(
            "/api/v1/topic-map/documents",
            params={
                "topic_id": data["nodes"][0]["topic_id"],
                "representative": True,
                "release_id": result["release_id"],
            },
        )
        assert docs.status_code == 200, docs.text
        assert all("assignment_share" in d for d in docs.json()["items"])
        summary = client.get("/api/v1/corpus/summary")
        assert summary.status_code == 200, summary.text
        articles = client.get("/api/v1/corpus/articles")
        assert articles.status_code == 200, articles.text
    # Exercise the deployment entry point using the same HTTP transport fixture.
    from app import catalog_publication

    protocol_file = tmp_path / "protocol.json"
    protocol_file.write_text(json.dumps(protocol))
    cli_work = tmp_path / "cli-work"
    monkeypatch.setattr(
        "sys.argv",
        [
            "catalog-publication",
            "--url",
            "http://search-service:8001/api-se/v1/articles/",
            "--lake",
            str(tmp_path / "lake"),
            "--work",
            str(cli_work),
            "--plan",
            str(plan),
            "--protocol",
            str(protocol_file),
            "--approval-reference",
            "Technical contract fixture",
        ],
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as transport:

        def load(*args, **kwargs):
            return ingest(*args, **kwargs, client=transport)

        monkeypatch.setattr(catalog_publication, "ingest", load)
        catalog_publication.main()
    assert LayerStore(cli_work / "publication").verify()["status"] == "passed"
    receipt = json.loads((cli_work / "completion.json").read_text())
    assert receipt["catalog_release_id"] == loaded["release_id"]
    from app.catalog_verify import verify

    verified = verify(cli_work / "publication")
    assert verified["source_articles"] == len(records)
    assert verified["catalog_received"] == len(wire_records)
    assert verified["catalog_rejected"] == int(with_rejection)
    with pytest.raises(FileExistsError):
        prepare(intake, loaded["release_id"], corpus)
    report = tmp_path / "study" / "protocol.json"
    report.write_text("{}")
    with pytest.raises(AnalyticsError, match="Study files changed"):
        publish(
            intake,
            loaded["release_id"],
            corpus,
            tmp_path / "study",
            plan,
            tmp_path / "tampered",
        )
