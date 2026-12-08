"""Contract/rollback fixtures, separate from the real-corpus execution evidence."""

import csv
import io
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.provenance import sha256_file
from app.data import documents, quality, research_corpus
from app.data.layers import LayerStore
from app.domain.common import AnalyticsError
from app.layer import corpus_objects
from app.main import create_app
from app.research import main


def write_rows(directory, name, rows, *, wrapped=False, index=False):
    header = list(research_corpus.SCHEMAS[name])
    if index:
        header.insert(0, "")
    with (directory / (name + ".csv")).open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        for row in rows:
            if wrapped:
                buffer = io.StringIO(newline="")
                csv.writer(buffer).writerow(row)
                writer.writerow([buffer.getvalue().rstrip("\r\n")])
            else:
                writer.writerow(row)


@pytest.fixture
def delivery(tmp_path):
    directory = tmp_path / "source"
    directory.mkdir()
    rows = {
        "articles": [
            [
                "001",
                "Text mining",
                "2020-01-01",
                "https://doi.org/10.9999/SAME",
                "Scientific text and topics",
                "9",
                "8",
                "False",
            ],
            [
                "002",
                "Forecast research",
                "2021-01-01",
                "10.9999/same",
                "Annual research patterns",
                "1",
                "1",
                "True",
            ],
            ["003", "Title only", "2022-01-01", "invalid", "None", "0", "0", "False"],
        ],
        "authors": [["007", "A", "B", "B A", "A"]],
        "affiliations": [["008", "Institution", "", "Country"]],
        "author_keywords": [["009", "text mining"]],
        "articles_authors": [
            ["0", "001", "007"],
            ["1", "001", "007"],
            ["2", "absent", "007"],
        ],
        "articles_affiliations": [["0", "001", "008"]],
        "articles_author_keywords": [["0", "001", "009", "different label"]],
        "authors_affiliations": [["0", "007", "008"]],
    }
    for name, values in rows.items():
        write_rows(
            directory,
            name,
            values,
            wrapped=name == "articles",
            index=name in research_corpus.RELATIONSHIPS,
        )
    return directory


def ingest(delivery, target):
    return research_corpus.ingest_research(
        delivery, target, approval_reference="test contract reference"
    )


def test_preserve_source_identity_and_raw_relationships(delivery, tmp_path):
    before = research_corpus._hashes(delivery)
    target = tmp_path / "research.sqlite"
    report = ingest(delivery, target)
    assert report["articles"] == 3
    assert report["files"]["articles"]["decoded_wrapped_records"] == 3
    assert report["missing_abstracts"] == 1
    assert report["invalid_doi_syntax"] == 1
    assert not report["source_flags_applied_as_filter"]
    assert report["relationships"]["articles_authors"] == {
        "original": 3,
        "orphan_rows": 1,
        "duplicate_valid_pairs": 1,
        "valid_distinct": 1,
    }
    first = documents.article_detail(target, "001")["document"]
    second = documents.article_detail(target, "002")["document"]
    assert first["doi"] == second["doi"] == "10.9999/same"
    assert first["document_id"] != second["document_id"]
    assert first["source_corpus_flag"] == "False" and first["abstract"]
    assert first["available_on"] is None and first["full_text"] is None
    assert documents.article_detail(target, "003")["document"]["doi"] is None
    assert documents.article_page(target, author="007")["total"] == 1
    assert documents.article_page(target, descriptor="TEXT MINING")["total"] == 1
    with sqlite3.connect(target) as db:
        assert (
            db.execute("SELECT COUNT(*) FROM raw_articles_authors").fetchone()[0] == 3
        )
        assert (
            db.execute(
                "SELECT author_keyword FROM raw_articles_author_keywords"
            ).fetchone()[0]
            == "different label"
        )
        assert (
            json.loads(
                db.execute(
                    "SELECT original FROM articles WHERE article_id='001'"
                ).fetchone()[0]
            )["author_count"]
            == "9"
        )
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert before == research_corpus._hashes(delivery)
    assert not list(tmp_path.glob(".research-*"))


def publish_documents(archive, delivery, snapshot, previous=None):
    with documents.read_database(snapshot) as db:
        report = documents.manifest(db)
    tables, _ = corpus_objects(delivery, snapshot)
    corpus_tables = {
        name: tables[name]
        for name in ("silver_articles", "silver_articles_authors", "bronze_authors")
    }
    return archive.publish(
        corpus_tables,
        {},
        {
            "dataset": report["source_version"],
            "source_sha256": report["source_sha256"],
            "source_snapshot_sha256": sha256_file(snapshot),
        },
        expected_parent=previous,
    )["release_id"]


def test_delta_documents_match_sqlite_without_configuring_the_legacy_corpus(
    delivery, tmp_path
):
    snapshot = tmp_path / "research.sqlite"
    ingest(delivery, snapshot)
    archive = LayerStore(tmp_path / "lake", create=True, table_format="delta")
    release = publish_documents(archive, delivery, snapshot)
    before = sha256_file(archive.catalog)
    cases = [
        ("articles", {}),
        (
            "articles",
            {
                "year": 2020,
                "has_abstract": True,
                "author": "007",
                "descriptor": "ＴＥＸＴ   MINING",
            },
        ),
        ("articles", {"has_abstract": False}),
        ("articles", {"offset": 1, "limit": 1}),
        ("articles", {"offset": 100}),
        ("articles", {"descriptor": "nonexistent"}),
        ("articles/001", {}),
        ("articles/003", {}),
        ("descriptors", {}),
        ("descriptors", {"offset": 123}),
        ("filter-options", {"kind": "author", "q": " B A "}),
        ("filter-options", {"kind": "author", "q": "007"}),
        ("filter-options", {"kind": "descriptor", "q": "ｍｉｎｉｎｇ"}),
        ("filter-options", {"kind": "descriptor", "q": " x "}),
    ]
    with (
        TestClient(create_app(Settings(lake_directory=archive.root))) as delta,
        TestClient(create_app(Settings(corpus_database=snapshot))) as legacy,
    ):
        for endpoint, params in cases:
            path = "/api/v1/corpus/" + endpoint
            actual = delta.get(path, params={**params, "release_id": release})
            expected = legacy.get(path, params=params)
            assert actual.status_code == expected.status_code == 200, endpoint
            assert actual.json() == expected.json(), endpoint
            assert actual.headers["x-analytics-release"] == release
            assert actual.headers["x-analytics-corpus-backend"] == "delta"
        summary = delta.get("/api/v1/corpus/summary").json()
        legacy_summary = legacy.get("/api/v1/corpus/summary").json()
        assert summary["release_id"] == release
        assert all(
            legacy_summary["diagnostics"][name] == value
            for name, value in summary["diagnostics"].items()
        )
        actual = delta.get("/api/v1/corpus/quality").json()
        expected = legacy.get("/api/v1/corpus/quality").json()
        assert actual.pop("preview_enabled") is False
        assert expected.pop("preview_enabled") is True
        assert actual == expected
        for url, status, code in [
            ("articles/missing", 404, "article_not_found"),
            ("articles?release_id=invalid", 422, "invalid_release_id"),
            ("articles?release_id=" + "a" * 64, 404, "release_not_found"),
            ("articles?descriptor=%20", 422, "invalid_filter"),
        ]:
            result = delta.get("/api/v1/corpus/" + url)
            assert (
                result.status_code == status and result.json()["detail"]["code"] == code
            )
    assert sha256_file(archive.catalog) == before


def test_delta_documents_remain_pinned_when_a_new_publication_is_committed(
    delivery, tmp_path
):
    snapshot = tmp_path / "first.sqlite"
    ingest(delivery, snapshot)
    archive = LayerStore(tmp_path / "lake", create=True, table_format="delta")
    first = publish_documents(archive, delivery, snapshot)
    with TestClient(create_app(Settings(lake_directory=archive.root))) as client:
        base = "/api/v1/corpus/"
        assert client.get(base + "summary").json()["release_id"] == first
        write_rows(
            delivery,
            "articles",
            [
                [
                    "001",
                    "Revised Delta publication",
                    "2020-01-01",
                    "",
                    "Abstract",
                    "1",
                    "1",
                    "True",
                ]
            ],
        )
        revised = tmp_path / "revised.sqlite"
        ingest(delivery, revised)
        second = publish_documents(archive, delivery, revised, first)
        assert client.get(base + "summary").json()["release_id"] == second
        assert client.get(base + "articles/001").json()["document"]["title"] == (
            "Revised Delta publication"
        )
        historical = client.get(base + "articles/001", params={"release_id": first})
        assert historical.headers["x-analytics-release"] == first
        assert historical.json()["document"]["title"] == "Text mining"
        assert (
            client.get(base + "articles", params={"release_id": first}).json()["total"]
            == 3
        )
        assert client.get(base + "articles").json()["total"] == 1

    rollback = Settings(
        lake_directory=archive.root,
        corpus_database=snapshot,
        corpus_read_backend="sqlite",
    )
    with TestClient(create_app(rollback)) as client:
        response = client.get(base + "summary", params={"release_id": first})
        assert response.status_code == 200
        assert response.json()["release_id"] == first
        assert response.headers["x-analytics-corpus-backend"] == "sqlite"
        response = client.get(base + "summary", params={"release_id": second})
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "corpus_release_mismatch"


def test_delta_missing_tables_and_tampered_files_do_not_fall_back(delivery, tmp_path):
    snapshot = tmp_path / "legacy.sqlite"
    ingest(delivery, snapshot)
    parquet = LayerStore(tmp_path / "parquet", create=True, table_format="parquet")
    publish_documents(parquet, delivery, snapshot)
    configured = Settings(lake_directory=parquet.root, corpus_database=snapshot)
    with TestClient(create_app(configured)) as client:
        response = client.get("/api/v1/corpus/articles")
        assert response.status_code == 503
        assert response.json()["detail"]["code"] == "corpus_delta_unavailable"
    lake = LayerStore(tmp_path / "delta", create=True, table_format="delta")
    publish_documents(lake, delivery, snapshot)
    path = next((lake.root / "tables" / "silver_articles").glob("*.parquet"))
    with path.open("ab") as stream:
        stream.write(b"tamper-fixture")
    configured.lake_directory = lake.root
    with TestClient(create_app(configured)) as client:
        response = client.get("/api/v1/corpus/articles")
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "layer_integrity"


def test_queries_preparation_quality_and_api(delivery, tmp_path):
    target = tmp_path / "research.sqlite"
    ingest(delivery, target)
    assert documents.summary(target)["status"] == "ready_for_research_preparation"
    config = {"start_year": 2020, "end_year": 2022, "min_tokens": 1}
    preview = documents.preview(target, config)
    assert preview["counts"]["included"] == 2
    assert preview["purpose"] == "research_preparation_not_final_temporal_partition"
    assert preview["training"] == "pending_model_protocol"
    assert quality.quality_report(target)["policy"].startswith("Research snapshot;")
    app = create_app(Settings(corpus_database=target))
    with TestClient(app) as client:
        page = client.get("/api/v1/corpus/articles", params={"has_abstract": False})
        assert page.status_code == 200 and page.json()["total"] == 1
        assert (
            client.get("/api/v1/corpus/articles/001").json()["document"]["provenance"][
                0
            ]["source"]
            == research_corpus.SOURCE
        )
        assert client.get("/api/v1/corpus/quality").status_code == 200


@pytest.mark.parametrize(
    "mutation,code",
    [
        ("duplicate", "research_identity_conflict"),
        ("width", "research_row_width"),
        ("schema", "research_schema_mismatch"),
        ("blank_id", "research_invalid_id"),
        ("date", "invalid_date"),
        ("title", "research_invalid_article"),
        ("empty", "empty_corpus"),
    ],
)
def test_failure_never_publishes_partial_snapshot(delivery, tmp_path, mutation, code):
    row = ["001", "Title", "2020-01-01", "", "Text", "1", "1", "False"]
    if mutation == "schema":
        (delivery / "articles.csv").write_text("wrong\n", encoding="utf-8")
    else:
        if mutation == "width":
            row.pop()
        if mutation == "blank_id":
            row[0] = " 001"
        if mutation == "date":
            row[2] = "2020-99-99"
        if mutation == "title":
            row[1] = "None"
        rows = [row, row] if mutation == "duplicate" else [row]
        write_rows(delivery, "articles", [] if mutation == "empty" else rows)
    target = tmp_path / "research.sqlite"
    with pytest.raises(AnalyticsError) as error:
        ingest(delivery, target)
    assert error.value.code == code
    assert not target.exists() and not list(tmp_path.glob(".research-*"))


def test_destinations_authorization_and_cli(delivery, tmp_path, capsys):
    with pytest.raises(AnalyticsError, match="external"):
        ingest(delivery, delivery / "inside.sqlite")
    target = tmp_path / "cli.sqlite"
    assert (
        main(
            [
                "ingest",
                "--directory",
                str(delivery),
                "--database",
                str(target),
                "--approval-reference",
                "test contract reference",
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["articles"] == 3
    before = target.read_bytes()
    with pytest.raises(AnalyticsError) as error:
        ingest(delivery, target)
    assert error.value.code == "corpus_destination_exists"
    assert before == target.read_bytes()
    with pytest.raises(AnalyticsError) as error:
        research_corpus.ingest_research(
            delivery, tmp_path / "none.sqlite", approval_reference=""
        )
    assert error.value.code == "approval_reference_required"
    assert (
        main(
            [
                "ingest",
                "--directory",
                str(delivery),
                "--database",
                str(target),
                "--approval-reference",
                "test",
            ]
        )
        == 2
    )
    assert json.loads(capsys.readouterr().err)["error"] == "corpus_destination_exists"


def test_detect_source_change_and_rollback(delivery, tmp_path, monkeypatch):
    original = research_corpus._hashes
    calls = 0

    def changed(directory):
        nonlocal calls
        result = original(directory)
        calls += 1
        if calls > 1:
            result["articles.csv"] = "changed"
        return result

    monkeypatch.setattr(research_corpus, "_hashes", changed)
    target = tmp_path / "changed.sqlite"
    with pytest.raises(AnalyticsError) as error:
        ingest(delivery, target)
    assert error.value.code == "corpus_source_changed"
    assert not target.exists() and not list(tmp_path.glob(".research-*"))


def test_delta_intake_before_and_after_analysis(delivery, tmp_path):
    from app.data.layers import LayerStore
    from app.layer import stage_corpus

    lake = tmp_path / "lake"
    first = stage_corpus(delivery, lake, "local test authorization")
    again = stage_corpus(delivery, lake, "local test authorization")
    assert first == again and first["source_articles"] == 3
    assert not (lake / "catalog.sqlite").exists()
    with (delivery / "authors.csv").open("a", encoding="utf-8", newline="") as f:
        csv.writer(f).writerow(["010", "Test", "Only", "Test Only", "T"])
    with pytest.raises(AnalyticsError, match="Head changed"):
        stage_corpus(delivery, lake, "local test authorization")
    second = stage_corpus(
        delivery, lake, "local test authorization", first["release_id"]
    )
    assert first["dataset"] != second["dataset"]
    store = LayerStore(lake / "intake")
    assert len(store.history()) == 2
    assert store.release(first["release_id"])["tables"]["bronze_authors"]["rows"] == 1
    assert store.release()["tables"]["bronze_authors"]["rows"] == 2
    assert not (lake / "catalog.sqlite").exists()


def test_filter_catalog_links_display_values_to_exact_article_query(delivery, tmp_path):
    target = tmp_path / "research.sqlite"
    ingest(delivery, target)
    client = TestClient(create_app(Settings(corpus_database=target)))
    for kind, query, value, label in [
        ("author", "B A", "007", "A B"),
        ("descriptor", "min", "text mining", "text mining"),
    ]:
        response = client.get(
            "/api/v1/corpus/filter-options", params={"kind": kind, "q": query}
        )
        assert response.status_code == 200
        assert response.json() == [{"value": value, "label": label}]
        assert (
            client.get("/api/v1/corpus/articles", params={kind: value}).json()["total"]
            == 1
        )
    assert (
        client.get(
            "/api/v1/corpus/filter-options", params={"kind": "author", "q": "%_"}
        ).json()
        == []
    )
    assert (
        client.get(
            "/api/v1/corpus/filter-options", params={"kind": "author", "q": "A"}
        ).status_code
        == 422
    )
