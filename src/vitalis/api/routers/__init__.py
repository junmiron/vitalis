"""Combined `/v1` API router with Host/CSRF/Auth protection."""

from fastapi import APIRouter, Depends

from ..security import verify_request_origin_and_auth
from . import admin, analytics, assistant, health, imports, labs, references, twins

router = APIRouter(prefix="/v1", dependencies=[Depends(verify_request_origin_and_auth)])
router.include_router(health.router)
router.include_router(imports.router)
router.include_router(analytics.router)
router.include_router(labs.router)
router.include_router(references.router)
router.include_router(assistant.router)
router.include_router(admin.router)
router.include_router(twins.router)

__all__ = ["router"]
