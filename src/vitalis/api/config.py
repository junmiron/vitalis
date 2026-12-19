"""Runtime configuration for Vitalis v2 (pydantic-settings, loopback-only defaults)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlparse

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from vitalis.runtime_paths import bundle_root, default_data_dir, is_frozen

REPO_ROOT = bundle_root()


def _resolve_path(value: Path) -> Path:
    return value if value.is_absolute() else (REPO_ROOT / value).resolve()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="VITALIS_",
        env_file=str(default_data_dir() / ".env") if is_frozen() else ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Optional local OpenAI-compatible inference host (strictly loopback)
    lms_base_url: str = "http://127.0.0.1:9379/v1"
    lms_api_key: str | None = None
    lms_timeout_s: float = 120.0

    # Local storage & static reference files
    data_dir: Path = Field(default_factory=default_data_dir)
    db_path: Path | None = None
    catalog_path: Path = Path("./data/metrics-catalog.csv")
    twin_calibration_path: Path = Path("./data/twin-calibration.json")
    twin_calibration_study_path: Path = Path("./data/twin-calibration-study-masculine.json")
    twin_calibration_studio_path: Path = Path("./data/twin-calibration-studio-masculine.json")
    twin_calibration_study_feminine_path: Path = Path("./data/twin-calibration-study-feminine.json")
    twin_calibration_studio_feminine_path: Path = Path(
        "./data/twin-calibration-studio-feminine.json"
    )
    twin_shape_regression_path: Path = Path("./data/twin-shape-regression.json")
    loinc_seed_path: Path = Path("./data/loinc-seed.csv")
    references_path: Path = Path("./data/educational-references.yaml")
    models_config: Path = Path("./configs/models.yaml")
    examples_dir: Path = Path("./examples/synthetic-exports")
    web_dist_dir: Path = Path("./apps/web/dist")
    twin_assets_dir: Path = Path("./apps/web/src/assets")
    anny_cache_dir: Path | None = None

    # HTTP bind & CORS
    host: str = "127.0.0.1"
    port: int = 8777
    cors_origins: Annotated[tuple[str, ...], NoDecode] = (
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    )
    log_level: str = "INFO"
    api_token: str | None = None

    # Locale & subject
    timezone: str = "UTC"
    language: str = "en"
    subject_id: str = "local"

    @field_validator("db_path", "api_token", "lms_api_key", "anny_cache_dir", mode="before")
    @classmethod
    def _blank_to_none(cls, v: Any) -> Any:
        if isinstance(v, str) and not v.strip():
            return None
        return v

    @field_validator(
        "data_dir",
        "catalog_path",
        "twin_calibration_path",
        "twin_calibration_study_path",
        "twin_calibration_studio_path",
        "twin_calibration_study_feminine_path",
        "twin_calibration_studio_feminine_path",
        "twin_shape_regression_path",
        "loinc_seed_path",
        "references_path",
        "models_config",
        "examples_dir",
        "web_dist_dir",
        "twin_assets_dir",
        mode="before",
    )
    @classmethod
    def _blank_path_guard(cls, v: Any, info: Any) -> Any:
        if isinstance(v, str) and not v.strip():
            defaults = {
                "data_dir": default_data_dir(),
                "catalog_path": "./data/metrics-catalog.csv",
                "twin_calibration_path": "./data/twin-calibration.json",
                "twin_calibration_study_path": "./data/twin-calibration-study-masculine.json",
                "twin_calibration_studio_path": "./data/twin-calibration-studio-masculine.json",
                "twin_calibration_study_feminine_path": "./data/twin-calibration-study-feminine.json",
                "twin_calibration_studio_feminine_path": "./data/twin-calibration-studio-feminine.json",
                "twin_shape_regression_path": "./data/twin-shape-regression.json",
                "loinc_seed_path": "./data/loinc-seed.csv",
                "references_path": "./data/educational-references.yaml",
                "models_config": "./configs/models.yaml",
                "examples_dir": "./examples/synthetic-exports",
                "web_dist_dir": "./apps/web/dist",
                "twin_assets_dir": "./apps/web/src/assets",
            }
            return defaults[info.field_name]
        return v

    @field_validator(
        "data_dir",
        "catalog_path",
        "twin_calibration_path",
        "twin_calibration_study_path",
        "twin_calibration_studio_path",
        "twin_calibration_study_feminine_path",
        "twin_calibration_studio_feminine_path",
        "twin_shape_regression_path",
        "loinc_seed_path",
        "references_path",
        "models_config",
        "examples_dir",
        "web_dist_dir",
        "twin_assets_dir",
    )
    @classmethod
    def _resolve_required_paths(cls, v: Path) -> Path:
        return _resolve_path(v)

    @field_validator("db_path", "anny_cache_dir")
    @classmethod
    def _resolve_optional_db(cls, v: Path | None) -> Path | None:
        return None if v is None else _resolve_path(v)

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _parse_cors(cls, v: Any) -> Any:
        if isinstance(v, str):
            return tuple(p.strip() for p in v.split(",") if p.strip())
        return v

    @field_validator("lms_base_url")
    @classmethod
    def _check_loopback_llm(cls, v: str) -> str:
        parsed = urlparse(v)
        host = (parsed.hostname or "").lower()
        if parsed.scheme not in {"http", "https"} or host not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError(
                f"VITALIS_LMS_BASE_URL must point to loopback (127.0.0.1 / localhost / ::1), got {v!r}"
            )
        return v.rstrip("/")

    @property
    def duckdb_file(self) -> Path:
        return self.db_path or (self.data_dir / "vitalis.duckdb")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


__all__ = ["REPO_ROOT", "Settings", "get_settings"]
