from typing import Annotated, Literal

from fastapi import APIRouter, Query

from backend.api.v2.build import call
from backend.capabilities.collections import CollectionQuery, ShelfDetail, ShelfList

router = APIRouter()


@router.get("/knowledge/collections", response_model=ShelfList)
def collections(query: Annotated[CollectionQuery, Query()]) -> ShelfList:
    return call("collection.list", query.model_dump())


@router.get("/knowledge/collections/{collection_id}", response_model=ShelfDetail)
def collection(
    collection_id: str,
    state: Literal["published", "working", "all"] = "published",
    article_id: str = "",
    page: int = 1,
    page_size: int = 24,
) -> ShelfDetail:
    return call(
        "collection.get",
        {
            "collection_id": collection_id,
            "state": state,
            "article_id": article_id,
            "page": page,
            "page_size": page_size,
        },
    )
