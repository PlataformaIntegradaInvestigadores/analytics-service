"""Versioned document reads and local preparation under the existing access policy."""

from functools import lru_cache, partial
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from app.api.access import analytics_read_access
from app.api.analytics import router as analytics_router
from app.api.layers import _release, _store
from app.core.provenance import sha256_file
from app.data import documents, quality
from app.domain.common import AnalyticsError
from app.schemas.documents import (
    ArticlePage,
    Candidate,
    CorpusQuality,
    DescriptorPage,
    Detail,
    Preparation,
    TopicOutputs,
    WorksetCreation,
    WorksetSummary,
)

router = APIRouter(
    tags=["Local corpus"],
    dependencies=[Depends(analytics_read_access)],
    responses=analytics_router.responses,
)


def corpus_path(request: Request):
    path = request.app.state.settings.corpus_database
    if path is None:
        raise HTTPException(
            503,
            detail={
                "code": "corpus_unconfigured",
                "message": "Configure the local corpus snapshot",
            },
        )
    return path


def workset_path(request: Request):
    path = request.app.state.settings.workset_database
    if path is None:
        raise HTTPException(
            503,
            detail={
                "code": "workset_unconfigured",
                "message": "Configure a prepared working set",
            },
        )
    return path


corpus_dependency = Depends(corpus_path)
workset_dependency = Depends(workset_path)


class _LegacyCorpus:
    def __init__(self, path):
        self.path = path
        self.article_page = partial(documents.article_page, path)
        self.article_detail = partial(documents.article_detail, path)
        self.descriptor_page = partial(documents.descriptor_page, path)
        self.filter_options = partial(documents.filter_options, path)
        self.summary = partial(documents.summary, path)

    @property
    def quality_report(self):
        return quality.quality_report(self.path)


@lru_cache(maxsize=4)
def _snapshot_digest(path, size, modified_ns):
    # Compatibility reads certify the same immutable snapshot only once per file.
    return sha256_file(path)


def corpus_reader(request: Request, response: Response, release_id: str | None = None):
    settings = request.app.state.settings
    backend = settings.corpus_read_backend or (
        "delta" if settings.lake_directory is not None else "sqlite"
    )
    release = None
    if backend == "delta":
        release = _release(request, release_id)
        try:
            reader = request.app.state.delta_corpora.open(_store(request), release)
        except AnalyticsError as exc:
            raise HTTPException(
                503 if exc.code == "corpus_delta_unavailable" else 409,
                detail={"code": exc.code, "message": str(exc)},
            ) from exc
    else:
        path = corpus_path(request)
        if release_id is not None:
            release = _release(request, release_id)
            expected = release["lineage"].get("source_snapshot_sha256")
            try:
                stat = path.stat()
                compatible = expected is not None and expected == _snapshot_digest(
                    path.resolve(), stat.st_size, stat.st_mtime_ns
                )
            except OSError:
                compatible = False
            if not compatible:
                raise HTTPException(
                    409,
                    detail={
                        "code": "corpus_release_mismatch",
                        "message": "SQLite snapshot does not match this publication",
                    },
                )
        reader = _LegacyCorpus(path)
    if release is not None:
        response.headers["X-Analytics-Release"] = release["release_id"]
    response.headers["X-Analytics-Corpus-Backend"] = backend
    return reader


corpus_read = Depends(corpus_reader)


@router.get("/corpus/articles", response_model=ArticlePage)
def articles(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0, le=1000000),
    year: int | None = Query(None, ge=1, le=9999),
    has_abstract: bool | None = None,
    author: str | None = Query(None, min_length=1, max_length=256),
    descriptor: str | None = Query(None, min_length=1, max_length=256),
    reader=corpus_read,
):
    return reader.article_page(
        limit=limit,
        offset=offset,
        year=year,
        has_abstract=has_abstract,
        author=author,
        descriptor=descriptor,
    )


@router.get("/corpus/articles/{identifier}", response_model=Detail)
def detail(identifier: str, reader=corpus_read):
    try:
        return reader.article_detail(identifier)
    except AnalyticsError as exc:
        if exc.code == "article_not_found":
            raise HTTPException(
                404, detail={"code": exc.code, "message": str(exc)}
            ) from exc
        raise


@router.get("/corpus/descriptors", response_model=DescriptorPage)
def descriptors(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0, le=1000000),
    reader=corpus_read,
):
    return reader.descriptor_page(limit, offset)


@router.get("/corpus/filter-options")
def filter_options(
    kind: Literal["author", "descriptor"],
    q: str = Query(min_length=2, max_length=120),
    limit: int = Query(8, ge=1, le=20),
    reader=corpus_read,
) -> list[dict[str, str]]:
    return reader.filter_options(kind, q, limit)


@router.get("/corpus/summary", response_model=dict)
def summary(response: Response, reader=corpus_read):
    result = reader.summary()
    release = response.headers.get("X-Analytics-Release")
    return {**result, "release_id": release} if release else result


@router.get("/corpus/quality", response_model=CorpusQuality)
def corpus_quality(request: Request, reader=corpus_read):
    settings = request.app.state.settings
    source = settings.corpus_database
    local_preparation = (
        settings.environment == "local" and source is not None and source.is_file()
    )
    return {
        **reader.quality_report,
        "preview_enabled": local_preparation,
        "save_enabled": local_preparation and settings.workset_directory is not None,
    }


@router.post(
    "/corpus/preparation/preview",
    response_model=WorksetSummary,
    response_model_exclude_none=True,
)
def preparation_preview(configuration: Preparation, path=corpus_dependency):
    return quality.preview(path, configuration.model_dump())


@router.post(
    "/corpus/worksets", response_model=WorksetSummary, response_model_exclude_none=True
)
def create_workset(payload: WorksetCreation, request: Request, path=corpus_dependency):
    directory = request.app.state.settings.workset_directory
    if directory is None:
        raise HTTPException(
            503,
            detail={
                "code": "workset_storage_unconfigured",
                "message": "Configure external workset storage",
            },
        )
    return quality.create_workset(
        path, directory, payload.configuration.model_dump(), payload.expected_workset_id
    )


@router.get(
    "/corpus/worksets/{identifier}",
    response_model=WorksetSummary,
    response_model_exclude_none=True,
)
def stored_workset(identifier: str, request: Request):
    directory = request.app.state.settings.workset_directory
    if directory is None:
        raise HTTPException(
            503,
            detail={
                "code": "workset_storage_unconfigured",
                "message": "Configure external workset storage",
            },
        )
    try:
        return quality.stored_workset(directory, identifier)
    except AnalyticsError as exc:
        if exc.code == "workset_not_found":
            raise HTTPException(
                404, detail={"code": exc.code, "message": str(exc)}
            ) from exc
        raise


@router.post("/corpus/worksets/preview", response_model=dict)
def preview(configuration: Preparation, path=corpus_dependency):
    return documents.preview(path, configuration.model_dump())


@router.get("/corpus/workset", response_model=dict)
def workset(path=workset_dependency):
    return documents.working_manifest(path)


@router.post("/topics/candidates/protocol", response_model=dict)
def protocol(candidate: Candidate, path=workset_dependency):
    return documents.candidate_protocol(path, candidate.model_dump())


@router.post("/topics/outputs/evaluate", response_model=dict)
def evaluate(payload: TopicOutputs, path=workset_dependency):
    return documents.evaluate_outputs(path, payload.model_dump())
