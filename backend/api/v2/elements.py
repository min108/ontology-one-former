"""Catalog REST bindings share the same capability gate as assistants."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from backend.api.v2.build import call
from backend.capabilities.element_models import ElementDetailResult, ElementListResult
from backend.capabilities.elements import ElementList
from backend.capabilities.semantic import DescribeResult
from backend.capabilities.semantic_models import TraceResult

router = APIRouter()


@router.get("/elements", response_model=ElementListResult)
def elements(query: Annotated[ElementList, Query()]) -> ElementListResult:
    return call("element.list", query.model_dump(exclude_unset=True))


@router.get("/elements/{id}", response_model=ElementDetailResult)
def element(id: str) -> ElementDetailResult:
    return call("element.get", {"entity_id": id})


@router.get("/elements/{id}/edition", response_model=DescribeResult)
def edition(id: str, as_of: Annotated[str, Query(min_length=1, max_length=40)]) -> DescribeResult:
    return call("semantic.describe", {"entity_id": id, "as_of": as_of})


@router.get("/elements/{id}/passage", response_model=TraceResult)
def passage(
    id: str,
    chunk_id: str | None = None,
    anchor_id: str | None = None,
    source_version: str | None = None,
    citing_entity_id: str | None = None,
    citing_relation_id: str | None = None,
) -> TraceResult:
    if not (chunk_id or anchor_id):
        raise HTTPException(422, "请指定原文片段。")
    return call(
        "evidence.trace",
        {
            "entity_id": id,
            "chunk_id": chunk_id,
            "anchor_id": anchor_id,
            "source_version": source_version,
            "citing_entity_id": citing_entity_id,
            "citing_relation_id": citing_relation_id,
        },
    )
