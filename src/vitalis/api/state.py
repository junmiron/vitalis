"""Process-wide application state container (single DuckDB store + optional LLM gateway)."""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field

from vitalis.canonical import Catalog, DuckDBStore, load_catalog
from vitalis.llm import GatewayError, LLMGateway, ModelRouter, load_model_router
from vitalis.references import ReferenceCatalog, load_reference_catalog

from .config import Settings


@dataclass
class AppState:
    settings: Settings
    catalog: Catalog
    ref_catalog: ReferenceCatalog
    store: DuckDBStore
    router: ModelRouter
    gateway: LLMGateway | None
    csrf_token: str = field(default_factory=lambda: secrets.token_urlsafe(32))

    async def probe_llm(self) -> tuple[bool, list[str]]:
        if self.gateway is None:
            return False, []
        try:
            models = await self.gateway.inventory()
            return True, models
        except GatewayError:
            return False, []

    async def aclose(self) -> None:
        if self.gateway is not None:
            await self.gateway.aclose()
        self.store.close()


def build_state(settings: Settings, *, gateway: LLMGateway | None = None) -> AppState:
    catalog = load_catalog(settings.catalog_path)
    ref_catalog = load_reference_catalog(settings.references_path)
    store = DuckDBStore(settings.duckdb_file)
    store.sync_catalog(catalog)
    router = load_model_router(settings.models_config)

    if gateway is None:
        try:
            gateway = LLMGateway(
                base_url=settings.lms_base_url,
                api_key=settings.lms_api_key,
                router=router,
                timeout_s=settings.lms_timeout_s,
                audit_callback=lambda meta: store.append_audit(
                    "llm_call",
                    actor=str(meta.get("model_id") or "local-llm"),
                    entity=str(meta.get("role") or "chat"),
                    detail={"usage": meta.get("usage") or {}},
                ),
            )
        except GatewayError:
            gateway = None

    return AppState(
        settings=settings,
        catalog=catalog,
        ref_catalog=ref_catalog,
        store=store,
        router=router,
        gateway=gateway,
    )


__all__ = ["AppState", "build_state"]
