"""Regression coverage for linguistic rules and term presence semantics."""

from app.application.topic_terms import term_membership, term_ranking
from app.domain.linguistic_quality import audit_tokens, normalize_model_text


def test_markup_is_distinct_from_acronym_and_preserves_formula():
    raw = "The results from the group and the islands studied TiO<inf>2</inf> and INF."
    clean, lang = normalize_model_text(raw)
    assert lang == "en"
    assert "TiO2" in clean and "INF" in clean and "<inf>" not in clean
    assert "the island studied" in clean
    assert audit_tokens(raw) == ({"islands", "inf"}, 2)
    assert audit_tokens("TiO<inf>2</inf>") == (set(), 2)
    escaped = "NO&lt inf&gt 3&lt /inf&gt"
    assert audit_tokens(escaped) == (set(), 2)
    assert normalize_model_text(escaped)[0].strip() == "NO 3"


def test_language_and_proper_name_are_preserved_when_uncertain():
    assert normalize_model_text("islands populations forests")[0] == (
        "island populations forests"
    )
    clean, lang = normalize_model_text(
        "The story of the Galápagos Islands and the forest habitats from the mainland"
    )
    assert lang == "en" and "galapagos_islands" in clean and "forest habitat" in clean


def test_protected_phrases_and_cross_language_ambiguity():
    raw = (
        "Islas Galápagos; Galápagos Islands; Canary Islands; islands; genes; INF; "
        "<p>TiO<sub>2</sub></p>"
    )
    clean, lang = normalize_model_text(raw)
    assert lang == "unknown"
    assert clean.count("galapagos_islands") == 2
    assert "canary_islands; island; genes; INF;" in clean
    assert "TiO2" in clean and "<p>" not in clean


def test_presence_counts_unique_documents_and_separates_weight():
    model = {"configuration": {"vectorizer": {"strip_accents": "unicode"}}}
    documents = [
        {"article_id": "a", "text": "island island island"},
        {"article_id": "b", "text": "forest"},
        {"article_id": "c", "text": "tropical island"},
    ]
    weights = {"forest": 0.9, "island": 0.4, "water": 0.2}
    rows = term_membership(documents, weights, model)
    matches = {(row["term"], row["article_id"]) for row in rows}
    ranking = term_ranking(weights, matches, 3)
    assert [(r["term"], r["article_count"]) for r in ranking] == [
        ("island", 2),
        ("forest", 1),
        ("water", 0),
    ]
    assert ranking[0]["share"] == 2 / 3
    assert ranking[0]["nmf_weight"] == weights["island"]
    assert term_ranking(weights, set(), 0)[0]["share"] == 0
