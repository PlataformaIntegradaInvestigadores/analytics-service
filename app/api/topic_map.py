"""Authorized, read-only thematic exploration of committed layer releases."""

import json

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.api.access import analytics_read_access
from app.api.layers import _release, _store
from app.application.topic_map import frozen_map
from app.application.topic_terms import term_ranking, topic_term_data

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


@router.get("/topic-map/terms")
def topic_terms(
    request: Request,
    topic_id: str,
    release_id: str,
    start_year: int | None = Query(None, ge=1900, le=2100),
    end_year: int | None = Query(None, ge=1900, le=2100),
):
    archive, release, result, node, docs = _topic_scope(
        request, topic_id, release_id, start_year, end_year
    )
    weights, matches = topic_term_data(archive, release, result, node, docs)
    return {
        "release_id": release["release_id"],
        "model_id": result["model_id"],
        "topic_id": topic_id,
        "start_year": start_year,
        "end_year": end_year,
        "denominator": len(docs),
        "presence_unit": "unique_articles_with_exact_model_token",
        "weight_unit": "nmf_component_weight",
        "items": term_ranking(weights, matches, len(docs)),
    }


@router.get("/topic-map/documents")
def topic_documents(
    request: Request,
    topic_id: str,
    release_id: str,
    start_year: int | None = Query(None, ge=1900, le=2100),
    end_year: int | None = Query(None, ge=1900, le=2100),
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=50),
    term: str | None = Query(None, min_length=1, max_length=80),
    representative: bool = False,
):
    archive, release, result, node, selected = _topic_scope(
        request, topic_id, release_id, start_year, end_year
    )
    if term is not None:
        weights, matches = topic_term_data(archive, release, result, node, selected)
        if term not in weights:
            raise HTTPException(404, detail={"code": "topic_term_not_found"})
        wanted_ids = {article_id for value, article_id in matches if value == term}
        selected = [d for d in selected if d["article_id"] in wanted_ids]
    selected.sort(
        key=(
            (lambda d: (-d["assignment_share"], d["article_id"]))
            if representative
            else (lambda d: (d["year"], d["article_id"]))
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
        "model_id": result["model_id"],
        "topic_id": topic_id,
        "term": term,
        "order": (
            "descending_assignment_share_then_article_id"
            if representative
            else "year_then_article_id"
        ),
        "total": len(selected),
        "offset": offset,
        "limit": limit,
        "items": [
            {
                "article_id": d["article_id"],
                "year": d["year"],
                "title": titles[d["article_id"]]["title"],
                **(
                    {
                        "assignment_share": d["assignment_share"],
                        "abstract_excerpt": (
                            titles[d["article_id"]].get("abstract") or ""
                        )[:240],
                    }
                    if representative
                    else {}
                ),
            }
            for d in page
        ],
    }
