"""Versioned topic vocabulary and document-level presence."""

import re
import unicodedata
from collections import Counter

from app.domain.common import AnalyticsError


def topic_term_weights(model, node):
    component = model["components"][int(node["topic_id"].split("-")[-1])]
    vocabulary = model["vocabulary"]
    ranked = sorted(vocabulary, key=lambda term: (-component[vocabulary[term]], term))
    terms = dict.fromkeys(
        [
            *node["terms"],
            *[term for term in ranked[:30] if component[vocabulary[term]] > 0],
        ]
    )
    return {term: component[vocabulary[term]] for term in terms if term in vocabulary}


def prepared_token_sets(documents, vocabulary, model):
    if not vocabulary:
        return
    configuration = model["configuration"].get("vectorizer", {})
    token_pattern = re.compile(configuration.get("token_pattern", r"(?u)\b\w\w+\b"))
    strip_accents = configuration.get("strip_accents")
    # Replay the published unigram analyzer against already prepared text.
    for document in documents:
        text = document["text"].lower()
        if strip_accents and not text.isascii():
            decomposed = unicodedata.normalize("NFKD", text)
            if strip_accents == "ascii":
                text = decomposed.encode("ascii", "ignore").decode("ascii")
            elif strip_accents == "unicode":
                text = "".join(
                    char for char in decomposed if not unicodedata.combining(char)
                )
        yield document["article_id"], vocabulary.intersection(
            token_pattern.findall(text)
        )


def term_membership(documents, terms, model):
    return [
        {"article_id": article_id, "term": term}
        for article_id, tokens in prepared_token_sets(documents, set(terms), model)
        for term in sorted(tokens)
    ]


def corpus_term_ranking(documents, vocabulary, model):
    counts = Counter()
    for _, tokens in prepared_token_sets(documents, vocabulary, model):
        counts.update(tokens)
    denominator = len(documents)
    return [
        {
            "term": term,
            "article_count": count,
            "denominator": denominator,
            "share": count / denominator,
        }
        for term, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    ]


def topic_term_data(archive, release, result, node, documents):
    model = archive.read_topic_model(release, result["model_id"])
    weights = topic_term_weights(model, node)
    if "silver_topic_term_articles" in release["tables"]:
        import pyarrow as pa
        import pyarrow.compute as pc

        table = archive.arrow_table(release, "silver_topic_term_articles")
        ids = pa.array(sorted({d["article_id"] for d in documents}), type=pa.string())
        rows = (
            table.filter(
                pc.and_(
                    pc.equal(table["topic_id"], node["topic_id"]),
                    pc.is_in(table["article_id"], value_set=ids),
                )
            )
            .select(["article_id", "term"])
            .to_pylist()
        )
        # The historical index covers the original displayed terms.
        indexed = set(
            table.filter(pc.equal(table["topic_id"], node["topic_id"]))[
                "term"
            ].to_pylist()
        )
        uncatalogued = set(weights).difference(indexed, node["terms"])
        rows.extend(term_membership(documents, uncatalogued, model))
    else:
        rows = term_membership(documents, weights, model)
    matches = {(r["term"], r["article_id"]) for r in rows}
    if len(matches) != len(rows) or any(term not in weights for term, _ in matches):
        raise AnalyticsError(
            "topic_term_integrity", "Invalid term membership in release"
        )
    return weights, matches


def term_ranking(weights, matches, denominator):
    counts = Counter(term for term, _ in matches)
    return sorted(
        [
            {
                "term": term,
                "article_count": counts[term],
                "denominator": denominator,
                "share": counts[term] / denominator if denominator else 0,
                "nmf_weight": weight,
            }
            for term, weight in weights.items()
        ],
        key=lambda row: (-row["article_count"], -row["nmf_weight"], row["term"]),
    )
