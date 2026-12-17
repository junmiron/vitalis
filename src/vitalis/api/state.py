"""Process-wide application state container (single DuckDB store + optional LLM gateway)."""

from __future__ import annotations

import contextlib
import json
import secrets
import threading
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vitalis.analytics import (
    TwinCalibration,
    TwinShapeRegression,
    load_twin_calibration,
    load_twin_shape_regression,
)
from vitalis.canonical import Catalog, DuckDBStore, load_catalog
from vitalis.llm import (
    GatewayError,
    LLMGateway,
    ModelRouter,
    RoleConfig,
    ensure_loopback_url,
    load_model_router,
)
from vitalis.references import ReferenceCatalog, load_reference_catalog
from vitalis.twin import TwinEngineService

from .config import Settings


def _llm_settings_path(settings: Settings) -> Path:
    return settings.data_dir / "llm_settings.json"


def _apply_llm_overrides(router: ModelRouter, raw: dict[str, Any]) -> str | None:
    """Apply persisted LLM configuration overrides onto `router` in place."""
    base_url = raw.get("base_url")
    resolved_url: str | None = None
    if isinstance(base_url, str) and base_url.strip():
        resolved_url = ensure_loopback_url(base_url.strip())
        router.base_url = resolved_url

    if "auto_fallback_to_first_loaded" in raw:
        router.auto_fallback_to_first_loaded = bool(raw["auto_fallback_to_first_loaded"])

    model = str(raw.get("model") or "").strip()
    temp = raw.get("temperature")
    top_p = raw.get("top_p")
    top_k = raw.get("top_k")
    max_tokens = raw.get("max_tokens")

    for role_name in ("chat", "synthesis", "vision"):
        existing = router.roles.get(role_name) or RoleConfig(
            role=role_name,
            model="medgemma-2-e4b-it",
            temperature=0.0 if role_name == "vision" else 0.2,
            supports_native_tools=(role_name == "chat"),
            supports_vision=(role_name == "vision"),
        )
        next_temp = (
            0.0
            if role_name == "vision"
            else (float(temp) if temp is not None else existing.temperature)
        )
        router.roles[role_name] = replace(
            existing,
            model=model or existing.model,
            temperature=next_temp,
            top_p=float(top_p) if top_p is not None else existing.top_p,
            top_k=int(top_k) if top_k is not None else existing.top_k,
            max_tokens=int(max_tokens) if max_tokens is not None else existing.max_tokens,
        )
    return resolved_url


RESEARCH_PREVIEW_NOTICE_VERSION = "1.0"


@dataclass
class AppState:
    settings: Settings
    catalog: Catalog
    twin_calibration: TwinCalibration | None
    ref_catalog: ReferenceCatalog
    store: DuckDBStore
    router: ModelRouter
    gateway: LLMGateway | None
    twin_calibrations: dict[str, TwinCalibration] = field(default_factory=dict)
    operation_lock: threading.Lock = field(default_factory=threading.Lock)
    csrf_token: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    research_preview_enabled: bool = False
    research_preview_acknowledged_at: str | None = None
    research_preview_notice_version: str | None = None
    twin_shape_regression: TwinShapeRegression | None = None
    twin_service: TwinEngineService | None = None

    def set_research_preview(
        self,
        enabled: bool,
        *,
        acknowledged: bool = False,
        notice_version: str = RESEARCH_PREVIEW_NOTICE_VERSION,
    ) -> None:
        """Session-scoped Research Preview opt-in/out with immutable local audit logging."""
        if enabled:
            if not acknowledged or notice_version != RESEARCH_PREVIEW_NOTICE_VERSION:
                raise ValueError(
                    "Experimental AI Research Preview requires explicit acknowledgment of notice "
                    f"version {RESEARCH_PREVIEW_NOTICE_VERSION}."
                )
            self.research_preview_enabled = True
            self.research_preview_acknowledged_at = datetime.now(UTC).isoformat()
            self.research_preview_notice_version = notice_version
        else:
            self.research_preview_enabled = False
        self.store.append_audit(
            "research_preview_consent",
            actor="user",
            entity="research_preview",
            detail={
                "enabled": self.research_preview_enabled,
                "acknowledged": bool(acknowledged),
                "notice_version": notice_version,
            },
        )

    async def probe_llm(self) -> tuple[bool, list[str]]:
        if self.gateway is None:
            return False, []
        try:
            models = await self.gateway.inventory()
            return True, models
        except GatewayError:
            return False, []

    async def update_llm_config(
        self,
        *,
        base_url: str,
        model: str,
        temperature: float,
        top_p: float,
        top_k: int,
        max_tokens: int,
        auto_fallback_to_first_loaded: bool = True,
    ) -> None:
        clean_url = ensure_loopback_url(base_url.strip())
        clean_model = model.strip() or "local-model"
        payload: dict[str, Any] = {
            "base_url": clean_url,
            "model": clean_model,
            "temperature": float(temperature),
            "top_p": float(top_p),
            "top_k": int(top_k),
            "max_tokens": int(max_tokens),
            "auto_fallback_to_first_loaded": bool(auto_fallback_to_first_loaded),
        }
        _apply_llm_overrides(self.router, payload)
        cfg_path = _llm_settings_path(self.settings)
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        cfg_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

        if self.gateway is not None:
            with contextlib.suppress(Exception):
                await self.gateway.aclose()
        api_key = (
            self.settings.lms_api_key
            if clean_url.rstrip("/") == self.settings.lms_base_url.rstrip("/")
            else None
        )
        self.gateway = LLMGateway(
            base_url=clean_url,
            api_key=api_key,
            router=self.router,
            timeout_s=self.settings.lms_timeout_s,
            audit_callback=lambda meta: self.store.append_audit(
                "llm_call",
                actor=str(meta.get("model_id") or "local-llm"),
                entity=str(meta.get("role") or "chat"),
                detail={"usage": meta.get("usage") or {}},
            ),
        )
        self.store.append_audit(
            "llm_config_updated",
            actor="user",
            entity=clean_model,
            detail={
                "base_url": clean_url,
                "temperature": temperature,
                "top_p": top_p,
                "top_k": top_k,
            },
        )

    async def aclose(self) -> None:
        if self.gateway is not None:
            await self.gateway.aclose()
        self.store.close()


def build_state(settings: Settings, *, gateway: LLMGateway | None = None) -> AppState:
    catalog = load_catalog(settings.catalog_path, loinc_seed_path=settings.loinc_seed_path)
    explicit = settings.model_fields_set
    study_path = (
        settings.twin_calibration_study_path
        if "twin_calibration_study_path" in explicit
        else settings.twin_calibration_path
        if "twin_calibration_path" in explicit
        else settings.twin_calibration_study_path
    )
    calibration_paths = {
        "study:masculine": study_path,
        "study:feminine": settings.twin_calibration_study_feminine_path,
        "studio:masculine": settings.twin_calibration_studio_path,
        "studio:feminine": settings.twin_calibration_studio_feminine_path,
    }
    twin_calibrations: dict[str, TwinCalibration] = {}
    for key, path in calibration_paths.items():
        try:
            twin_calibrations[key] = load_twin_calibration(path)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    twin_calibration = twin_calibrations.get("study:masculine")
    try:
        twin_shape_regression = load_twin_shape_regression(settings.twin_shape_regression_path)
    except (OSError, ValueError, KeyError, TypeError):
        twin_shape_regression = None
    ref_catalog = load_reference_catalog(settings.references_path)
    store = DuckDBStore(settings.duckdb_file)
    store.sync_catalog(catalog)
    router = load_model_router(settings.models_config)

    if "lms_base_url" in settings.model_fields_set:
        effective_base_url = settings.lms_base_url
        router.base_url = effective_base_url
    else:
        effective_base_url = router.base_url or settings.lms_base_url

    cfg_path = _llm_settings_path(settings)
    if cfg_path.is_file():
        try:
            saved = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                override_url = _apply_llm_overrides(router, saved)
                if override_url:
                    effective_base_url = override_url
        except (OSError, json.JSONDecodeError, GatewayError, ValueError, TypeError):
            pass

    if gateway is None:
        try:
            persisted_api_key = (
                settings.lms_api_key
                if effective_base_url.rstrip("/") == settings.lms_base_url.rstrip("/")
                else None
            )
            gateway = LLMGateway(
                base_url=effective_base_url,
                api_key=persisted_api_key,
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

    twin_service = TwinEngineService(
        store,
        cache_dir=settings.data_dir / "twin-cache",
        assets_dir=settings.twin_assets_dir,
        anny_cache_dir=settings.anny_cache_dir,
    )

    return AppState(
        settings=settings,
        catalog=catalog,
        twin_calibration=twin_calibration,
        twin_calibrations=twin_calibrations,
        twin_shape_regression=twin_shape_regression,
        twin_service=twin_service,
        ref_catalog=ref_catalog,
        store=store,
        router=router,
        gateway=gateway,
    )


__all__ = ["AppState", "build_state"]
