"""Model routing configuration loader (loopback OpenAI-compatible LiteRT-LM defaults)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yaml

DEFAULT_LLM_BASE_URL = "http://127.0.0.1:9379/v1"
DEFAULT_MODEL_ID = "medgemma-2-e4b-it"


@dataclass(frozen=True, slots=True)
class RoleConfig:
    role: str
    model: str
    temperature: float = 0.2
    max_tokens: int = 1536
    max_ctx: int = 8192
    top_p: float | None = 0.9
    top_k: int | None = 40
    json_schema: bool = True
    supports_native_tools: bool = False
    supports_vision: bool = False
    fallbacks: tuple[str, ...] = ()


@dataclass(slots=True)
class ModelRouter:
    base_url: str = DEFAULT_LLM_BASE_URL
    auto_fallback_to_first_loaded: bool = True
    roles: dict[str, RoleConfig] = field(default_factory=dict)

    def get(self, role: str) -> RoleConfig:
        if role in self.roles:
            return self.roles[role]
        return RoleConfig(role=role, model=DEFAULT_MODEL_ID)

    def resolve(self, available_models: list[str]) -> dict[str, str]:
        resolved: dict[str, str] = {}
        avail_set = set(available_models)
        first_loaded = available_models[0] if available_models else None
        for role, cfg in self.roles.items():
            if cfg.model in avail_set:
                resolved[role] = cfg.model
                continue
            fb = next((m for m in cfg.fallbacks if m in avail_set), None)
            if fb is not None:
                resolved[role] = fb
            elif self.auto_fallback_to_first_loaded and first_loaded is not None:
                resolved[role] = first_loaded
        return resolved

    def unusable(self, available_models: list[str]) -> list[str]:
        resolved = self.resolve(available_models)
        return [role for role in self.roles if role not in resolved]


def load_model_router(path: str | Path) -> ModelRouter:
    p = Path(path)
    if not p.exists():
        return ModelRouter(
            roles={
                "synthesis": RoleConfig(
                    "synthesis", DEFAULT_MODEL_ID, temperature=0.2, max_tokens=1800
                ),
                "chat": RoleConfig(
                    "chat",
                    DEFAULT_MODEL_ID,
                    temperature=0.15,
                    max_tokens=1536,
                    supports_native_tools=True,
                ),
                "vision": RoleConfig(
                    "vision",
                    DEFAULT_MODEL_ID,
                    temperature=0.0,
                    max_tokens=1536,
                    supports_vision=True,
                ),
            }
        )
    raw: dict[str, Any] = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    schema_version = int(raw.get("schema_version", 2))
    if schema_version not in {2, 3}:
        raise ValueError(f"unsupported models.yaml schema_version: {schema_version}")
    server = raw.get("server") or {}
    roles: dict[str, RoleConfig] = {}
    for name, item in (raw.get("roles") or {}).items():
        if not isinstance(item, dict):
            continue
        role_name = str(name)
        roles[role_name] = RoleConfig(
            role=role_name,
            model=str(item.get("model") or DEFAULT_MODEL_ID),
            temperature=float(item.get("temperature", 0.0 if role_name == "vision" else 0.2)),
            max_tokens=int(item.get("max_tokens", 1536)),
            max_ctx=int(item.get("max_ctx", 8192)),
            top_p=float(item["top_p"]) if item.get("top_p") is not None else 0.9,
            top_k=int(item["top_k"]) if item.get("top_k") is not None else 40,
            json_schema=bool(item.get("json_schema", True)),
            supports_native_tools=bool(
                item.get("supports_native_tools", role_name == "chat" and schema_version >= 3)
            ),
            supports_vision=bool(item.get("supports_vision", role_name == "vision")),
            fallbacks=tuple(str(x) for x in (item.get("fallbacks") or [])),
        )
    base_url = str(server.get("base_url") or DEFAULT_LLM_BASE_URL)
    parsed = urlparse(base_url)
    if (
        parsed.username
        or parsed.password
        or parsed.scheme not in {"http", "https"}
        or (parsed.hostname or "").lower() not in {"127.0.0.1", "localhost", "::1"}
    ):
        raise ValueError("model router base_url must be a credential-free loopback URL")
    return ModelRouter(
        base_url=base_url,
        auto_fallback_to_first_loaded=bool(server.get("auto_fallback_to_first_loaded", True)),
        roles=roles,
    )


__all__ = [
    "DEFAULT_LLM_BASE_URL",
    "DEFAULT_MODEL_ID",
    "ModelRouter",
    "RoleConfig",
    "load_model_router",
]
