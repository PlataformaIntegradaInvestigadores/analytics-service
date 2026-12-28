"""Batch intake of the internal Centinela catalogue into an isolated Delta release."""

import argparse
import json
import os
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

import httpx

from app.data.layers import LayerStore
from app.domain.catalog_profile import CatalogProfiler
from app.domain.common import AnalyticsError, canonical_json, fingerprint
from app.domain.corpus import curate
from app.layer import _sql_table


def validate_url(value):
    url = urlsplit(value)
    if (
        url.scheme not in {"http", "https"}
        or not url.hostname
        or url.username
        or url.password
        or url.query
        or url.fragment
        or any(c.isspace() for c in value)
    ):
        raise AnalyticsError(
            "catalog_url", "Use an endpoint without credentials, query or fragment"
        )
    return value


def next_page_number(value, endpoint, page_size):
    """Read pagination URLs but always send requests to the configured endpoint."""
    if value is None or type(value) is int:
        return value
    if not isinstance(value, str):
        raise AnalyticsError("catalog_pagination", "Expected page number or URL")
    parsed = urlsplit(value)
    query = parse_qs(parsed.query)
    if (
        parsed.scheme not in {"http", "https"}
        or parsed.username
        or parsed.password
        or parsed.fragment
        or parsed.path != urlsplit(endpoint).path
        or set(query) != {"page", "page_size"}
        or len(query["page"]) != 1
        or query["page_size"] != [str(page_size)]
        or not query["page"][0].isdigit()
    ):
        raise AnalyticsError("catalog_pagination", "Unexpected pagination URL")
    return int(query["page"][0])


def fetch_page(client, url, page, page_size):
    for attempt in range(3):
        try:
            response = client.get(url, params={"page": page, "page_size": page_size})
            if response.status_code == 429 or response.status_code >= 500:
                if attempt < 2:
                    continue
            response.raise_for_status()
            return response.json()
        except httpx.TransportError:
            if attempt == 2:
                raise AnalyticsError(
                    "catalog_unavailable", "Catalogue request failed"
                ) from None
    raise AnalyticsError("catalog_unavailable", "Catalogue request failed")


def ingest(
    url,
    lake,
    approval_reference,
    *,
    articles_key="articles",
    page_size=500,
    max_pages=10000,
    client=None,
):
    """Stage a complete catalogue independently of analytical models."""
    validate_url(url)
    if not approval_reference.strip() or not 1 <= page_size <= 500 or max_pages < 1:
        raise AnalyticsError(
            "catalog_configuration", "Authorization and bounded pagination required"
        )
    lake = Path(lake).resolve()
    if lake.is_relative_to(Path(__file__).resolve().parents[1]):
        raise AnalyticsError(
            "unsafe_layer_output", "Use private storage outside the repository"
        )
    own_client = client is None
    client = client or httpx.Client(timeout=30, follow_redirects=False)
    try:
        with TemporaryDirectory(prefix="centinela-catalog-") as directory:
            database = Path(directory) / "catalog.sqlite"
            with closing(sqlite3.connect(database)) as db, db:
                db.execute(
                    "CREATE TABLE incoming(article_id TEXT PRIMARY KEY,payload TEXT)"
                )
                db.execute(
                    "CREATE TABLE articles(article_id TEXT PRIMARY KEY,"
                    "publication_date TEXT,"
                    "year INTEGER,document TEXT,original TEXT)"
                )
                db.execute(
                    "CREATE TABLE rejections(article_id TEXT PRIMARY KEY,codes TEXT)"
                )
                page, expected_total, received, duplicates = 1, None, 0, 0
                seen_pages = set()
                while page is not None:
                    if (
                        type(page) is not int
                        or page < 1
                        or page in seen_pages
                        or len(seen_pages) >= max_pages
                    ):
                        raise AnalyticsError(
                            "catalog_pagination", "Invalid or cyclic pagination"
                        )
                    seen_pages.add(page)
                    payload = fetch_page(client, url, page, page_size)
                    if (
                        not isinstance(payload, dict)
                        or type(payload.get("total")) is not int
                    ):
                        raise AnalyticsError(
                            "catalog_schema", "Expected total and an article list"
                        )
                    rows = payload.get(articles_key)
                    total = payload["total"]
                    if (
                        not isinstance(rows, list)
                        or len(rows) > page_size
                        or total < 0
                        or "next_page" not in payload
                    ):
                        raise AnalyticsError("catalog_schema", "Invalid catalogue page")
                    if expected_total is not None and total != expected_total:
                        raise AnalyticsError(
                            "catalog_changed", "Catalogue count changed during the load"
                        )
                    expected_total = total
                    for row in rows:
                        if (
                            not isinstance(row, dict)
                            or not isinstance(row.get("scopus_id"), str)
                            or not row["scopus_id"].strip()
                        ):
                            raise AnalyticsError(
                                "catalog_article",
                                "Article needs a nonempty Scopus identifier",
                            )
                        identifier, encoded = row["scopus_id"], canonical_json(row)
                        prior = db.execute(
                            "SELECT payload FROM incoming WHERE article_id=?",
                            (identifier,),
                        ).fetchone()
                        if prior:
                            if prior[0] != encoded:
                                raise AnalyticsError(
                                    "catalog_conflict",
                                    "Repeated article has different content",
                                )
                            duplicates += 1
                        else:
                            db.execute(
                                "INSERT INTO incoming VALUES(?,?)",
                                (identifier, encoded),
                            )
                        received += 1
                    page = next_page_number(payload["next_page"], url, page_size)
                    if page is not None and not rows:
                        raise AnalyticsError(
                            "catalog_pagination", "Empty nonterminal page"
                        )
                unique = db.execute("SELECT COUNT(*) FROM incoming").fetchone()[0]
                if received != expected_total or unique != expected_total:
                    raise AnalyticsError(
                        "catalog_count", "Received count differs from catalogue total"
                    )
                retrieved = datetime.now(UTC).isoformat()
                profile = CatalogProfiler()
                for identifier, encoded in db.execute(
                    "SELECT article_id,payload FROM incoming ORDER BY article_id"
                ):
                    row = json.loads(encoded)
                    profile.observe(row)
                    raw = {
                        "source": "centinela-platform",
                        "source_id": identifier,
                        "title": row.get("title"),
                        "abstract": row.get("abstract"),
                        "doi": row.get("doi"),
                        "publication_date": row.get("publication_date"),
                        "retrieved_at": retrieved,
                        "access": "metadata_only",
                    }
                    result = curate([raw], "empirical")
                    normalized_date = (
                        result["documents"][0]["publication_date"]
                        if result["documents"]
                        else None
                    )
                    if result["quality"]["rejected_rows"] or not normalized_date:
                        codes = sorted({r["code"] for r in result["rejections"]})
                        if not normalized_date and not codes:
                            codes.append("missing_publication_date")
                        db.execute(
                            "INSERT INTO rejections VALUES(?,?)",
                            (identifier, canonical_json(codes)),
                        )
                        continue
                    doc = result["documents"][0]
                    # Keep source topics separate from learned NMF topics.
                    topics = [] if row.get("topics") is None else row["topics"]
                    affiliations = (
                        [] if row.get("affiliations") is None else row["affiliations"]
                    )
                    if not isinstance(topics, list) or not all(
                        isinstance(t, str) for t in topics
                    ):
                        raise AnalyticsError("catalog_schema", "Expected topic names")
                    if not isinstance(affiliations, list) or not all(
                        isinstance(a, str) for a in affiliations
                    ):
                        raise AnalyticsError(
                            "catalog_schema", "Expected affiliation names"
                        )
                    doc["keywords"] = sorted({t.strip() for t in topics if t.strip()})
                    doc["source_corpus_flag"] = row.get("corpus")
                    doc["source_topics"] = row.get("topics", [])
                    doc["source_affiliations"] = row.get("affiliations", [])
                    db.execute(
                        "INSERT INTO articles VALUES(?,?,?,?,?)",
                        (
                            identifier,
                            normalized_date,
                            int(normalized_date[:4]),
                            canonical_json(doc),
                            encoded,
                        ),
                    )
                rejected = db.execute("SELECT COUNT(*) FROM rejections").fetchone()[0]
                accepted = db.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
                if not accepted:
                    raise AnalyticsError(
                        "catalog_empty_curated",
                        "Catalogue curation left no valid articles",
                    )
                if accepted + rejected != expected_total:
                    raise AnalyticsError(
                        "catalog_count", "Curated and rejected counts differ from total"
                    )
            archive = LayerStore(
                lake / "catalog-intake", create=True, table_format="delta"
            )
            try:
                previous = archive.release()
            except AnalyticsError as error:
                if error.code != "release_not_found":
                    raise
                previous = None
            source = fingerprint([r for r in sqlite3_rows(database)])
            if (
                previous
                and previous["lineage"].get("source_version") == source
                and previous["lineage"].get("curation_policy")
                == "catalog-quarantine-v2"
            ):
                archive.verify(previous["release_id"])
                return {
                    "status": "unchanged",
                    "release_id": previous["release_id"],
                    "articles": previous["tables"]["silver_articles"]["rows"],
                    "rejected": rejected,
                }
            lineage = {
                "source_version": source,
                "source_endpoint": url,
                "contract_reference": "search-service@39c1d41",
                "descriptor_origin": "author_keywords_from_search_topics",
                "approval_reference_sha256": fingerprint(approval_reference),
                "retrieved_at": retrieved,
                "received": received,
                "accepted": accepted,
                "rejected": rejected,
                "curation_policy": "catalog-quarantine-v2",
                "catalog_profile": profile.summary(),
                "duplicates": duplicates,
                "pages": len(seen_pages),
                "purpose": "platform intake pending analytical publication",
            }
            release = archive.publish(
                {
                    "bronze_catalog_articles": _sql_table(
                        database, "incoming", layer="bronze"
                    ),
                    "silver_articles": _sql_table(
                        database, "articles", layer="silver", integers=("year",)
                    ),
                    "silver_catalog_rejections": _sql_table(
                        database, "rejections", layer="silver"
                    ),
                },
                {},
                lineage,
                expected_parent=previous["release_id"] if previous else None,
            )
            archive.verify(release["release_id"])
            return {
                "status": "staged",
                "release_id": release["release_id"],
                "articles": release["tables"]["silver_articles"]["rows"],
                "duplicates": duplicates,
                "rejected": rejected,
            }
    finally:
        if own_client:
            client.close()


def sqlite3_rows(database):
    with closing(sqlite3.connect(database)) as db:
        yield from db.execute(
            "SELECT article_id,payload FROM incoming ORDER BY article_id"
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=os.environ.get("ANALYTICS_CATALOG_URL"))
    parser.add_argument("--lake", type=Path, required=True)
    parser.add_argument("--approval-reference", required=True)
    parser.add_argument("--articles-key", default="articles")
    args = parser.parse_args()
    if not args.url:
        parser.error("Set ANALYTICS_CATALOG_URL or --url")
    print(
        canonical_json(
            ingest(
                args.url,
                args.lake,
                args.approval_reference,
                articles_key=args.articles_key,
            )
        )
    )


if __name__ == "__main__":
    main()
