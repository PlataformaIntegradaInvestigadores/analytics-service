"""Local registry metadata queries with no training or write endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.api.access import analytics_read_access
from app.api.layers import _release
from app.data import model_queries
from app.data.layers import LayerStore
from app.domain.common import AnalyticsError
from app.schemas.models import ModelPage, ModelSummary

router = APIRouter(tags=["Models"], dependencies=[Depends(analytics_read_access)])


def query(request, operation, *args, release_id=None):
    settings = request.app.state.settings
    use_archive = release_id is not None or settings.corpus_read_backend == "delta"
    release = _release(request, release_id) if use_archive else None
    try:
        path = (
            LayerStore(settings.lake_directory).object_path(
                release, "study_topic_models"
            )
            if release is not None
            else settings.model_database
        )
        if path is None or not path.is_file():
            raise HTTPException(
                503,
                detail={
                    "code": "models_unconfigured",
                    "message": "Configure an existing model registry",
                },
            )
        result = operation(path, *args)
        return (
            {**result, "release_id": release["release_id"]}
            if release is not None
            else result
        )
    except AnalyticsError as exc:
        status = {
            "model_integrity": 409,
            "model_not_found": 404,
            "layer_integrity": 409,
            "layer_object_missing": 404,
        }.get(exc.code, 422)
        raise HTTPException(
            status, detail={"code": exc.code, "message": str(exc)}
        ) from exc


@router.get("/models", response_model=ModelPage)
def models(
    request: Request,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0, le=1000000),
    release_id: str | None = None,
):
    return query(
        request, model_queries.model_page, limit, offset, release_id=release_id
    )


@router.get("/models/{identifier}", response_model=ModelSummary)
def model(request: Request, identifier: str, release_id: str | None = None):
    return query(request, model_queries.model_detail, identifier, release_id=release_id)
