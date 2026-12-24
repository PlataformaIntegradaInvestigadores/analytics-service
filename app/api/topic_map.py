"""Authorized, read-only thematic exploration of committed layer releases."""

import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.api.access import analytics_read_access
from app.api.layers import _release, _store
from app.application.topic_map import frozen_map, frozen_model, frozen_study
from app.application.topic_terms import (
    corpus_term_ranking,
    prepared_token_sets,
    term_ranking,
    topic_term_data,
    topic_term_weights,
)
from app.domain.common import AnalyticsError

router = APIRouter(tags=["Topic map"], dependencies=[Depends(analytics_read_access)])


@router.get("/topic-map")
def topic_map(
    request: Request,
    release_id: str | None = None,
    start_year: int | None = Query(None, ge=1900, le=2100),
    end_year: int | None = Query(None, ge=1900, le=2100),
    threshold: float = Query(0.2, ge=0, le=1),
):
    archive = _store(request)
    release = _release(request, release_id)
    result, _ = frozen_map(archive, release, start_year, end_year, threshold)
    return result


def _topic_scope(request, topic_id, release_id, start_year, end_year):
    archive = _store(request)
    release = _release(request, release_id)
    result, selected = frozen_map(archive, release, start_year, end_year)
    node = next((n for n in result["nodes"] if n["topic_id"] == topic_id), None)
    if node is None:
        raise HTTPException(404, detail={"code": "topic_not_found"})
    return (
        archive,
        release,
        result,
        node,
        [d for d in selected if d["topic_id"] == topic_id],
    )


def _corpus_scope(archive, release, start, end, *, with_text):
    if start is not None and end is not None and start > end:
        raise AnalyticsError("invalid_year_range", "Start year exceeds end year")

    import pyarrow.compute as pc

    columns = ["article_id", "year"]
    if with_text:
        columns.append("text")
    table = archive.arrow_table(release, "silver_prepared_documents", columns=columns)
    if start is not None:
        table = table.filter(pc.greater_equal(table["year"], start))
    if end is not None:
        table = table.filter(pc.less_equal(table["year"], end))
    if pc.count_distinct(table["article_id"]).as_py() != len(table):
        raise AnalyticsError("map_assignment_integrity", "Unique articles required")
    return table.to_pylist()


def _corpus_vocabulary(archive, release, study):
    model = frozen_model(archive, release, study["topic_model_id"])
    terms = {
        term for node in study["topics"] for term in topic_term_weights(model, node)
    }
    return terms, model


@router.get("/topic-map/terms")
def topic_terms(
    request: Request,
    release_id: str,
    topic_id: str | None = None,
    start_year: int | None = Query(None, ge=1900, le=2100),
    end_year: int | None = Query(None, ge=1900, le=2100),
):
    if topic_id is None:
        archive = _store(request)
        release = _release(request, release_id)
        study = frozen_study(archive, release)
        model_id = study["topic_model_id"]
        docs = _corpus_scope(archive, release, start_year, end_year, with_text=True)
        vocabulary, model = _corpus_vocabulary(archive, release, study)
        items = corpus_term_ranking(docs, vocabulary, model)
    else:
        archive, release, result, node, docs = _topic_scope(
            request, topic_id, release_id, start_year, end_year
        )
        model_id = result["model_id"]
        weights, matches = topic_term_data(archive, release, result, node, docs)
        items = term_ranking(weights, matches, len(docs))
    return {
        "release_id": release["release_id"],
        "model_id": model_id,
        "topic_id": topic_id,
        "start_year": start_year,
        "end_year": end_year,
        "denominator": len(docs),
        "presence_unit": "unique_articles_with_exact_model_token",
        "weight_unit": "nmf_component_weight" if topic_id is not None else None,
        "items": items,
    }


@router.get("/topic-map/documents")
def topic_documents(
    request: Request,
    release_id: str,
    topic_id: str | None = None,
    start_year: int | None = Query(None, ge=1900, le=2100),
    end_year: int | None = Query(None, ge=1900, le=2100),
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=50),
    term: str | None = Query(None, min_length=1, max_length=80),
    representative: bool = False,
    sort: Literal["affinity", "year_desc", "year_asc"] | None = None,
):
    if topic_id is None:
        archive = _store(request)
        release = _release(request, release_id)
        study = frozen_study(archive, release)
        model_id = study["topic_model_id"]
        selected = _corpus_scope(
            archive, release, start_year, end_year, with_text=term is not None
        )
        representative = False
    else:
        archive, release, result, node, selected = _topic_scope(
            request, topic_id, release_id, start_year, end_year
        )
        model_id = result["model_id"]
    if term is not None:
        if topic_id is None:
            vocabulary, model = _corpus_vocabulary(archive, release, study)
            if term not in vocabulary:
                raise HTTPException(404, detail={"code": "topic_term_not_found"})
            wanted_ids = {
                article_id
                for article_id, tokens in prepared_token_sets(selected, {term}, model)
                if tokens
            }
        else:
            weights, matches = topic_term_data(archive, release, result, node, selected)
            if term not in weights:
                raise HTTPException(404, detail={"code": "topic_term_not_found"})
            wanted_ids = {article_id for value, article_id in matches if value == term}
        selected = [d for d in selected if d["article_id"] in wanted_ids]
    ordering = sort or ("affinity" if representative else "year_asc")
    if ordering == "affinity" and topic_id is None:
        raise HTTPException(422, detail={"code": "topic_required_for_affinity"})
    selected.sort(
        key=(
            (lambda d: (-d["assignment_share"], d["article_id"]))
            if ordering == "affinity"
            else (
                (lambda d: (-d["year"], d["article_id"]))
                if ordering == "year_desc"
                else (lambda d: (d["year"], d["article_id"]))
            )
        )
    )
    page = selected[offset : offset + limit]
    wanted = {d["article_id"] for d in page}
    # Apply the small page of IDs in Arrow before materializing text in Python.
    # The version, schema and integrity checks remain in LayerStore.arrow_table.
    import pyarrow as pa
    import pyarrow.compute as pc

    articles = archive.arrow_table(release, "silver_articles").select(
        ["article_id", "document"]
    )
    subset = articles.filter(
        pc.is_in(
            articles["article_id"], value_set=pa.array(sorted(wanted), type=pa.string())
        )
    )
    titles = {
        row["article_id"]: json.loads(row["document"]) for row in subset.to_pylist()
    }
    return {
        "release_id": release["release_id"],
        "model_id": model_id,
        "topic_id": topic_id,
        "term": term,
        "order": (
            "descending_assignment_share_then_article_id"
            if ordering == "affinity"
            else (
                "descending_year_then_article_id"
                if ordering == "year_desc"
                else "year_then_article_id"
            )
        ),
        "total": len(selected),
        "offset": offset,
        "limit": limit,
        "items": [
            {
                "article_id": d["article_id"],
                "year": d["year"],
                "title": titles[d["article_id"]]["title"],
                "abstract_excerpt": (titles[d["article_id"]].get("abstract") or "")[
                    :240
                ],
                **(
                    {"assignment_share": d["assignment_share"]}
                    if topic_id is not None
                    else {}
                ),
            }
            for d in page
        ],
    }
