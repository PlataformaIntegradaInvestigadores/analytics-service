"""Version-pinned document queries over the committed research Delta tables."""

import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import cached_property
from itertools import islice
from threading import Lock

from app.data import documents, quality
from app.data.centinela import normalized
from app.domain.common import AnalyticsError

DELTA_FORMAT = "centinela-delta-layers-v1"


def _table(archive, release, name, columns):
    table = release["tables"].get(name)
    if table is None or table["extension"] != ".delta":
        raise AnalyticsError(
            "corpus_delta_unavailable", f"Publication has no Delta table: {name}"
        )
    if not set(columns).issubset(table["schema"]):
        raise AnalyticsError(
            "corpus_delta_integrity", f"Unexpected schema for Delta table: {name}"
        )
    return archive.arrow_table(release, name, columns=columns)


@dataclass(frozen=True, slots=True)
class _Article:
    position: int
    title: str
    publication: str
    year: int
    has_abstract: bool
    authors: tuple[str, ...]
    descriptors: tuple[str, ...]
    canonical_descriptors: frozenset[str]


class DeltaCorpus:
    """An immutable in-memory index of one verified Delta publication."""

    def __init__(self, archive, release):
        if release["format"] != DELTA_FORMAT:
            raise AnalyticsError(
                "corpus_delta_unavailable", "Select a Delta publication"
            )
        article_table = _table(
            archive,
            release,
            "silver_articles",
            ["article_id", "publication_date", "year", "document"],
        ).sort_by("article_id")
        identifiers = article_table["article_id"].to_pylist()
        if len(set(identifiers)) != len(identifiers) or not all(identifiers):
            raise AnalyticsError("corpus_delta_integrity", "Invalid Delta article IDs")
        links = _table(
            archive, release, "silver_articles_authors", ["article_id", "author_id"]
        )
        linked_authors = defaultdict(set)
        for link in links.to_pylist():
            linked_authors[link["article_id"]].add(link["author_id"])
        if not set(linked_authors).issubset(identifiers):
            raise AnalyticsError("corpus_delta_integrity", "Unknown linked article")

        self._documents = article_table["document"]
        self._articles: dict[str, _Article] = {}
        years, flags, descriptor_totals = Counter(), Counter(), Counter()
        missing_abstracts = day_one = january_one = descriptor_links = 0
        for position, (identifier, publication, year) in enumerate(
            zip(
                identifiers,
                article_table["publication_date"].to_pylist(),
                article_table["year"].to_pylist(),
                strict=True,
            )
        ):
            # The research ingest sets keywords from distinct validated descriptor
            # links and retains the original strings in the Silver document.
            doc = self._document(position)
            descriptors = tuple(sorted(set(doc["keywords"])))
            canonical = frozenset(map(normalized, descriptors))
            has_abstract = doc["abstract"] is not None
            self._articles[identifier] = _Article(
                position,
                doc["title"],
                publication,
                year,
                has_abstract,
                tuple(sorted(linked_authors[identifier])),
                descriptors,
                canonical,
            )
            years[str(year)] += 1
            flags[doc["source_corpus_flag"]] += 1
            missing_abstracts += not has_abstract
            day_one += publication.endswith("-01")
            january_one += publication.endswith("-01-01")
            descriptor_links += len(descriptors)
            descriptor_totals.update(canonical)
        self._descriptor_terms = sorted(descriptor_totals)
        self._descriptor_ranking = sorted(
            descriptor_totals.items(), key=lambda row: (-row[1], row[0])
        )

        authors = _table(
            archive,
            release,
            "bronze_authors",
            ["identifier", "first_name", "last_name", "auth_name"],
        )
        used_authors = {value for values in linked_authors.values() for value in values}
        options = []
        for row in authors.to_pylist():
            identifier = row["identifier"]
            if identifier in used_authors:
                alternate = row["auth_name"]
                label = documents.author_label(
                    row["first_name"], row["last_name"], alternate, identifier
                )
                options.append(
                    (label, identifier, normalized(label), normalized(alternate or ""))
                )
        if {option[1] for option in options} != used_authors:
            raise AnalyticsError("corpus_delta_integrity", "Unknown linked author")
        self._authors = sorted(options)

        lineage = release["lineage"]
        self._origin = {
            "source": lineage.get("source", "centinela-research-delivery"),
            "source_version": lineage["dataset"],
            "source_sha256": lineage["source_sha256"],
            "use_scope": "research_authorized_as_declared",
            "articles": len(self._articles),
            "articles_by_year": dict(sorted(years.items())),
            "missing_abstracts": missing_abstracts,
            "source_flags": dict(flags),
            "source_flags_applied_as_filter": False,
            "day_01_articles": day_one,
            "january_01_articles": january_one,
            "author_links": sum(len(row.authors) for row in self._articles.values()),
            "descriptor_links": descriptor_links,
            "descriptor_origin": lineage.get(
                "descriptor_origin", "author_keywords_not_fitted_topics"
            ),
            "date_precision": "unverified",
            "coverage": "unverified_snapshot",
            "historical_availability": "unknown",
        }

        if "author_catalog_available" in lineage:
            self._origin["author_catalog_available"] = lineage[
                "author_catalog_available"
            ]

    def _document(self, position):
        return json.loads(self._documents[position].as_py())

    def article_page(self, *, limit, offset, year, has_abstract, author, descriptor):
        documents.pagination(limit, offset)
        documents.validate_article_filters(year, has_abstract, author, descriptor)
        canonical = normalized(descriptor) if descriptor is not None else None
        matches = [
            (identifier, row)
            for identifier, row in self._articles.items()
            if (year is None or row.year == year)
            and (has_abstract is None or row.has_abstract == has_abstract)
            and (author is None or author in row.authors)
            and (canonical is None or canonical in row.canonical_descriptors)
        ]
        items = [
            {
                "article_id": identifier,
                "title": row.title,
                "publication_date": row.publication,
                "has_abstract": row.has_abstract,
                "author_count": len(row.authors),
                "descriptor_count": len(row.canonical_descriptors),
            }
            for identifier, row in matches[offset : offset + limit]
        ]
        return documents.page_response(len(matches), limit, offset, items)

    def article_detail(self, identifier):
        row = self._articles.get(identifier)
        if row is None:
            raise AnalyticsError("article_not_found", "Unknown article")
        return {
            "article_id": identifier,
            "document": self._document(row.position),
            "authors": list(row.authors),
            "descriptors": list(row.descriptors),
        }

    def descriptor_page(self, limit, offset):
        documents.pagination(limit, offset)
        return documents.page_response(
            len(self._descriptor_ranking),
            limit,
            offset,
            [
                {"descriptor": term, "articles": count}
                for term, count in self._descriptor_ranking[offset : offset + limit]
            ],
        )

    def filter_options(self, kind, query, limit):
        term = normalized(query)
        if len(term) < 2:
            return []
        if kind == "descriptor":
            values = ((name, name) for name in self._descriptor_terms if term in name)
        else:
            values = (
                (identifier, label)
                for label, identifier, folded_label, folded_alt in self._authors
                if term in identifier or term in folded_label or term in folded_alt
            )
        options = list(islice(values, limit))
        if not options and len(term) >= 3 and not term.isdecimal():
            entries = (
                ((name, name, (name,)) for name in self._descriptor_terms)
                if kind == "descriptor"
                else (
                    (identifier, label, (folded_label, folded_alt))
                    for label, identifier, folded_label, folded_alt in self._authors
                )
            )
            options = documents.nearby_filter_values(term, entries, limit)
        return [{"value": identifier, "label": label} for identifier, label in options]

    def summary(self):
        return documents.corpus_summary(self._origin)

    @cached_property
    def quality_report(self):
        return quality.report_from_documents(
            self._origin,
            (
                (row.publication, self._document(row.position))
                for row in self._articles.values()
            ),
        )


class DeltaCorpusCache:
    """Reuse the most recently loaded immutable publication per worker."""

    def __init__(self):
        self._lock = Lock()
        self._key = None
        self._corpus = None

    def open(self, archive, release):
        key = (archive.root, release["release_id"])
        with self._lock:
            if key == self._key:
                return self._corpus
            try:
                corpus = DeltaCorpus(archive, release)
            except AnalyticsError:
                raise
            except (KeyError, TypeError, ValueError) as exc:
                raise AnalyticsError(
                    "corpus_delta_integrity",
                    "Invalid document data in Delta publication",
                ) from exc
            self._corpus = corpus
            self._key = key
            return corpus
