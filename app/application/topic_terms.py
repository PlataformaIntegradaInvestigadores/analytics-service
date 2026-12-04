"""Versioned topic vocabulary and document-level presence."""

from collections import Counter

from app.domain.common import AnalyticsError


def topic_term_weights(model, node):
    component = model["components"][int(node["topic_id"].split("-")[-1])]
    return {
        term: component[model["vocabulary"][term]]
        for term in node["terms"]
        if term in model["vocabulary"]
    }


def term_membership(documents, terms, model):
    from sklearn.feature_extraction.text import CountVectorizer

    if not documents or not terms:
        return []
    names = sorted(terms)
    configuration = model["configuration"].get("vectorizer", {})
    vectorizer = CountVectorizer(
        vocabulary={term: i for i, term in enumerate(names)},
        binary=True,
        strip_accents=configuration.get("strip_accents"),
        token_pattern=configuration.get("token_pattern", r"(?u)\b\w\w+\b"),
    )
    rows = vectorizer.transform([d["text"] for d in documents]).tocoo()
    return [
        {"article_id": documents[i]["article_id"], "term": names[j]}
        for i, j in zip(rows.row, rows.col, strict=True)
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
