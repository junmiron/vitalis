"""Zero-network static educational reference endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request

from .health import state_of

router = APIRouter(prefix="/references", tags=["references"])


@router.get("", response_model=list[dict[str, object]])
def list_references(
    request: Request,
    kind: str | None = Query(None),
    language: str = Query("en"),
) -> list[dict[str, object]]:
    state = state_of(request)
    return [entry.as_dict(language) for entry in state.ref_catalog.list_all(kind=kind)]


@router.get("/{topic_id}", response_model=dict[str, object])
def get_reference(
    request: Request, topic_id: str, language: str = Query("en")
) -> dict[str, object]:
    entry = state_of(request).ref_catalog.get(topic_id)
    if entry is None:
        raise HTTPException(
            404,
            detail={
                "code": "reference_not_found",
                "message": f"no educational reference for {topic_id!r}",
            },
        )
    return entry.as_dict(language)
