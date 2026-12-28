"""Aggregate catalogue diagnostics; no records or text are emitted."""

import re
from collections import Counter
from datetime import date
from urllib.parse import unquote

from app.domain.text import prepare_text


class CatalogProfiler:
    def __init__(self):
        self.counts = Counter()
        self.years = Counter()
        self.candidates = Counter()
        self.dois = Counter()
        self.texts = Counter()
        self.flags = Counter()
        self.fields = Counter()
        self.descriptors = set()

    def observe(self, row):
        self.counts["records"] += 1
        if not isinstance(row, dict):
            self.counts["invalid_record"] += 1
            return
        for key in (
            "title",
            "abstract",
            "doi",
            "publication_date",
            "corpus",
            "language",
            "topics",
            "affiliations",
            "authors",
            "author_count",
        ):
            self.fields[key] += int(key in row)
        flag = row.get("corpus")
        category = str(flag).strip().casefold() if flag is not None else "missing"
        self.flags[
            (
                category
                if category in ("true", "false")
                else "missing" if flag is None else "other"
            )
        ] += 1
        day = row.get("publication_date")
        try:
            parsed = date.fromisoformat(day.strip())
            if parsed.isoformat() != day.strip():
                raise ValueError()
            year = str(parsed.year)
            self.years[year] += 1
            self.counts["day_one"] += int(parsed.day == 1)
            self.counts["january_one"] += int(parsed.day == 1 and parsed.month == 1)
        except (ValueError, TypeError, AttributeError):
            year = None
            self.counts["missing_or_invalid_date"] += 1
        doi = row.get("doi")
        if doi is None or doi == "":
            self.counts["missing_doi"] += 1
        elif isinstance(doi, str):
            value = re.sub(
                r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)",
                "",
                unquote(doi.strip()).lower(),
            )
            if re.fullmatch(r"10\.\d{4,9}/\S+", value):
                self.dois[value] += 1
            else:
                self.counts["invalid_doi"] += 1
        else:
            self.counts["invalid_doi"] += 1
        title, abstract = row.get("title"), row.get("abstract")
        valid_title = (
            isinstance(title, str) and len(title) <= 100_000 and bool(title.strip())
        )
        valid_abstract = (
            isinstance(abstract, str)
            and len(abstract) <= 100_000
            and bool(abstract.strip())
        )
        self.counts["missing_or_invalid_title"] += int(not valid_title)
        self.counts["missing_or_invalid_abstract"] += int(not valid_abstract)
        if valid_title:
            text = prepare_text(title, abstract if valid_abstract else None)
            self.texts[text["duplicate_key"]] += 1
            if valid_abstract and year and text["token_count"] >= 5:
                self.candidates[year] += 1
        topics = row.get("topics")
        if isinstance(topics, list):
            self.descriptors.update(
                t.strip().casefold() for t in topics if isinstance(t, str) and t.strip()
            )

    def summary(self):
        return {
            "policy": "catalog-profile-v1",
            "counts": dict(self.counts),
            "source_year_counts": dict(sorted(self.years.items())),
            "text_candidates_by_year_before_deduplication": dict(
                sorted(self.candidates.items())
            ),
            "doi_groups_shared": sum(v > 1 for v in self.dois.values()),
            "doi_duplicate_excess": sum(v - 1 for v in self.dois.values()),
            "normalized_text_duplicate_excess": sum(v - 1 for v in self.texts.values()),
            "corpus_flag_values": dict(self.flags),
            "fields_present": dict(self.fields),
            "distinct_source_descriptors": len(self.descriptors),
            "limits": (
                "Metadata diagnostics, not proof of completeness, language, "
                "unique scientific works, topic equivalence or predictive quality. "
                "Candidates are not the final prepared cohort."
            ),
        }
