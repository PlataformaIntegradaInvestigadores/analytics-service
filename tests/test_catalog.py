"""Exercise paginated platform intake with HTTP contract fixtures."""

import httpx
import pytest

from app.catalog import ingest
from app.data.layers import LayerStore
from app.domain.common import AnalyticsError

URL = "http://search-service:8001/api-se/v1/articles/"


def test_normalized_dates_and_false_metadata_preserve_originals(tmp_path):
    import json

    row = article("one")
    row.update(
        publication_date=" 2020-01-01 ", corpus=False, topics=None, affiliations=None
    )

    def handler(request):
        return httpx.Response(
            200, json={"total": 1, "articles": [row], "next_page": None}
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = ingest(URL, tmp_path / "lake", "Approval", client=client)
    archive = LayerStore(tmp_path / "lake/catalog-intake")
    release = archive.release(result["release_id"])
    silver = list(archive.read_table(release, "silver_articles"))[0]
    assert silver["publication_date"] == "2020-01-01" and silver["year"] == 2020
    assert json.loads(silver["document"])["source_corpus_flag"] is False
    assert json.loads(silver["original"]) == row
    assert release["lineage"]["catalog_profile"]["corpus_flag_values"] == {"false": 1}


@pytest.mark.parametrize("value", [False, 0, ""])
def test_false_like_structural_fields_are_not_silently_treated_as_empty(
    tmp_path, value
):
    row = article("one")
    row["topics"] = value
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(
                200, json={"total": 1, "articles": [row], "next_page": None}
            )
        )
    ) as client:
        with pytest.raises(AnalyticsError, match="topic names"):
            ingest(URL, tmp_path / "lake", "Approval", client=client)


def article(identifier):
    return {
        "scopus_id": identifier,
        "title": "Marine forest research",
        "abstract": "Observed island biodiversity and marine forest conservation",
        "publication_date": "2020-01-01",
        "doi": None,
        "topics": ["marine"],
        "affiliations": [],
    }


def test_complete_intake_is_repeatable_and_preserves_metadata(tmp_path):
    def handler(request):
        page = int(request.url.params["page"])
        return httpx.Response(
            200,
            json={
                "total": 2,
                "articles": [article(str(page))],
                "next_page": 2 if page == 1 else None,
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = ingest(URL, tmp_path / "lake", "Danny approval", client=client)
        again = ingest(URL, tmp_path / "lake", "Danny approval", client=client)
    assert result["articles"] == 2
    assert again["status"] == "unchanged"
    assert again["release_id"] == result["release_id"]
    archive = LayerStore(tmp_path / "lake" / "catalog-intake")
    release = archive.release()
    assert release["tables"]["silver_articles"]["extension"] == ".delta"
    assert len(list(archive.read_table(release, "silver_articles"))) == 2


@pytest.mark.parametrize(
    "mode", ["cycle", "count", "conflict", "schema", "failure", "overlap"]
)
def test_failed_load_does_not_publish(tmp_path, mode):
    def handler(request):
        page = int(request.url.params["page"])
        if mode == "failure":
            return httpx.Response(503)
        payload = {
            "total": 2,
            "articles": [article("one")],
            "next_page": 2 if page == 1 else None,
        }
        if mode == "cycle":
            payload["next_page"] = 1
        if mode == "count":
            payload["total"] = 3 if page == 2 else 2
        if mode == "conflict" and page == 2:
            payload["articles"][0]["title"] = "Changed title"
        if mode == "schema":
            payload.pop("total")
        return httpx.Response(200, json=payload)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises((AnalyticsError, httpx.HTTPStatusError)):
            ingest(URL, tmp_path / "lake", "Danny approval", client=client)
    assert not (tmp_path / "lake" / "catalog-intake" / "catalog.sqlite").exists()


@pytest.mark.parametrize(
    "url",
    [
        "ftp://host/path",
        "http://user:secret@host/path",
        "http://host/path?q=1",
        "http://host/path#part",
        "http://bad host/path",
    ],
)
def test_rejects_ambiguous_catalogue_endpoints(tmp_path, url):
    with pytest.raises(AnalyticsError, match="endpoint"):
        ingest(url, tmp_path / "lake", "Approval")


def test_transport_retry_and_missing_dates_do_not_publish(tmp_path):
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) < 3:
            raise httpx.ConnectError("Unavailable", request=request)
        row = article("one")
        row["publication_date"] = None
        return httpx.Response(
            200, json={"total": 1, "articles": [row], "next_page": None}
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(AnalyticsError, match="curation"):
            ingest(URL, tmp_path / "lake", "Approval", client=client)
    assert len(calls) == 3
    assert not (tmp_path / "lake").exists()


@pytest.mark.parametrize("size", [0, 501])
def test_rejects_unbounded_page_sizes(tmp_path, size):
    with pytest.raises(AnalyticsError, match="bounded"):
        ingest(URL, tmp_path / "lake", "Approval", page_size=size)


def test_exhausted_transport_retries_are_reported(tmp_path):
    calls = []

    def handler(request):
        calls.append(request)
        raise httpx.ReadTimeout("timeout", request=request)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(AnalyticsError, match="request failed"):
            ingest(URL, tmp_path / "lake", "Approval", client=client)
    assert len(calls) == 3


def test_search_service_url_pagination_exact_multiple(tmp_path):
    calls = []

    def handler(request):
        page = int(request.url.params["page"])
        calls.append(page)
        rows = [article(str(page))] if page <= 2 else []
        return httpx.Response(
            200,
            json={
                "total": 2,
                "articles": rows,
                "next_page": (
                    f"http://search-service:8001/api-se/v1/articles/?page={page+1}&page_size=1"
                    if rows
                    else None
                ),
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = ingest(URL, tmp_path / "lake", "Approval", page_size=1, client=client)
    assert result["articles"] == 2
    assert calls == [1, 2, 3]


@pytest.mark.parametrize(
    "value",
    [
        True,
        [],
        "http://host/other?page=2&page_size=500",
        "http://host/api-se/v1/articles/?page=bad&page_size=500",
    ],
)
def test_rejects_invalid_next_page_contract(value):
    from app.catalog import next_page_number

    with pytest.raises(AnalyticsError):
        next_page_number(value, URL, 500)


@pytest.mark.parametrize(
    "field,value,code",
    [
        ("title", "  ", "missing_field"),
        ("doi", "not-a-doi", "invalid_doi"),
        ("publication_date", None, "missing_publication_date"),
    ],
)
def test_row_curation_keeps_bronze_and_reconciles_quarantine(
    tmp_path, field, value, code
):
    import json

    bad = article("bad")
    bad[field] = value
    rows = [article("good"), bad]

    def handler(request):
        return httpx.Response(
            200, json={"total": 2, "articles": rows, "next_page": None}
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = ingest(URL, tmp_path / "lake", "Approval", client=client)
        assert (
            ingest(URL, tmp_path / "lake", "Approval", client=client)["status"]
            == "unchanged"
        )
    assert result["articles"] == 1 and result["rejected"] == 1
    archive = LayerStore(tmp_path / "lake/catalog-intake")
    release = archive.release()
    assert release["lineage"]["received"] == 2
    assert release["tables"]["bronze_catalog_articles"]["rows"] == 2
    rejected = list(archive.read_table(release, "silver_catalog_rejections"))
    assert code in json.loads(rejected[0]["codes"])
    originals = [
        json.loads(r["payload"])
        for r in archive.read_table(release, "bronze_catalog_articles")
    ]
    assert bad in originals
