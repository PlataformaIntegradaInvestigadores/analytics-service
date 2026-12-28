import copy

from app.domain.catalog_profile import CatalogProfiler


def test_profile_is_aggregate_and_never_changes_source():
    records = [
        {
            "title": "PRIVATE_TITLE marine research",
            "abstract": "PRIVATE_ABSTRACT longer research text",
            "doi": "https://doi.org/10.1234/shared",
            "publication_date": "2021-01-01",
            "corpus": False,
            "topics": ["PRIVATE_KEYWORD"],
        },
        {
            "title": "Another private study",
            "abstract": None,
            "doi": "10.1234/shared",
            "publication_date": "2022-01-01",
            "corpus": "False",
        },
        {
            "title": None,
            "abstract": None,
            "doi": "invalid",
            "publication_date": "unknown",
        },
        None,
    ]
    original = copy.deepcopy(records)
    profile = CatalogProfiler()
    for row in records:
        profile.observe(row)
    report = profile.summary()
    assert records == original
    assert report["counts"]["records"] == 4
    assert report["doi_groups_shared"] == 1
    assert report["doi_duplicate_excess"] == 1
    assert report["corpus_flag_values"]["false"] == 2
    assert report["source_year_counts"] == {"2021": 1, "2022": 1}
    assert report["text_candidates_by_year_before_deduplication"] == {"2021": 1}
    assert "PRIVATE" not in str(report)
    assert "10.1234" not in str(report)


def test_profile_reports_duplicates_and_does_not_infer_dates():
    row = {
        "title": "Marine research with several words",
        "abstract": "Real text field sample",
        "publication_date": "20210101",
        "doi": False,
        "corpus": 123,
    }
    profile = CatalogProfiler()
    profile.observe(row)
    profile.observe(row)
    report = profile.summary()
    assert report["normalized_text_duplicate_excess"] == 1
    assert report["counts"]["invalid_doi"] == 2
    assert report["counts"]["missing_or_invalid_date"] == 2
    assert report["source_year_counts"] == {}
