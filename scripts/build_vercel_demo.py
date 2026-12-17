"""Generate static Vercel demo fixtures from the real offline app.

The script runs the existing demo loader and analytics in-process, then writes:
  apps/web/public/demo/responses.json   precomputed API responses
  apps/web/public/demo/assistant.json    staged answers (standard + preserved research-preview)
  apps/web/public/demo/tables/*.parquet  canonical tables for DuckDB-WASM

No live service, personal data or LLM is involved.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from vitalis.api.config import REPO_ROOT, Settings
from vitalis.api.main import create_app

WEB = REPO_ROOT / "apps" / "web"
PUBLIC = WEB / "public" / "demo"
TABLES = PUBLIC / "tables"
TWINS_DIR = PUBLIC / "twins"
TWINS_DELTAS_DIR = TWINS_DIR / "deltas"
TWIN_V2_MAX_POINTS = 12
WINDOWS = (30, 60, 90, 180, 365)
STARTERS_EN = [
    "In the month with my highest recorded VO2 max, what were my body composition measurements (weight, body fat %, muscle mass) and my closest lab HDL value? Show the data visually too.",
    "Summarize my resting heart rate and daily steps trends",
    "Which metric pairs show the strongest statistical associations?",
    "Where are the largest data coverage gaps in my records?",
    "Explain how Hamed-Rao Mann-Kendall and Cliff’s delta work",
]
STARTERS_ES = [
    "Resume las tendencias de mi frecuencia cardiaca reposo y pasos diarios",
    "¿Qué pares de métricas muestran las asociaciones estadísticas más fuertes?",
    "¿Dónde están los mayores huecos de cobertura en mis datos?",
    "Explica cómo funcionan Hamed-Rao Mann-Kendall y delta de Cliff",
]


def _key(text: str) -> str:
    import hashlib

    return hashlib.sha256("|".join(text.split()).encode("utf-8")).hexdigest()[:16]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--engine",
        choices=("auto", "anny", "studio_morph"),
        default="auto",
        help="Twin v2 engine used to precompute base GLBs and deltas (default: auto).",
    )
    args = parser.parse_args()

    default_anny_cache = (
        Path(os.environ["ANNY_CACHE_DIR"])
        if os.environ.get("ANNY_CACHE_DIR")
        else (REPO_ROOT / "var" / "tools" / "anny-cache")
    )
    anny_cache_dir = default_anny_cache if default_anny_cache.is_dir() else None

    TABLES.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(TWINS_DELTAS_DIR, ignore_errors=True)
    TWINS_DELTAS_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="vitalis-vercel-demo-") as tmp:
        settings = Settings(
            _env_file=None,
            data_dir=Path(tmp),
            db_path=Path(tmp) / "demo.duckdb",
            twin_assets_dir=REPO_ROOT / "apps" / "web" / "src" / "assets",
            anny_cache_dir=anny_cache_dir,
            lms_base_url="http://127.0.0.1:1/v1",
            lms_timeout_s=1.0,
        )
        app = create_app(settings)
        responses: dict[str, object] = {}
        with TestClient(app) as client:
            health = client.get("/v1/healthz").json()
            csrf = health["csrf_token"]
            headers = {"X-Vitalis-CSRF": csrf}
            loaded = client.post("/v1/imports/demo", json={}, headers=headers)
            loaded.raise_for_status()

            def get(path: str, *, allow_missing: bool = False) -> None:
                response = client.get(path)
                if response.status_code == 404 and allow_missing:
                    responses[path] = None
                    return
                response.raise_for_status()
                responses[path] = response.json()

            def post(path: str, body: dict, key: str | None = None) -> None:
                response = client.post(path, json=body, headers=headers)
                response.raise_for_status()
                responses[key or path] = response.json()

            get("/v1/healthz")
            get("/v1/catalog/metrics")
            get("/v1/imports/connectors")
            get("/v1/imports/history")
            get("/v1/imports/quarantine")
            get("/v1/labs/review?status=pending")
            get("/v1/labs/timeline")
            get("/v1/audit/events")
            get("/v1/audit/verify")
            get("/v1/assistant/llm-config")
            for lang in ("en", "es"):
                for topic in ("weight.kg", "hr.resting"):
                    get(f"/v1/references/{topic}?language={lang}")

            for days in WINDOWS:
                for lang in ("en", "es"):
                    for plain in (False, True):
                        suffix = "&plain_language=true" if plain else ""
                        post(
                            "/v1/assistant/summarize",
                            {"window_days": days, "language": lang, "plain_language": plain},
                            key=f"/v1/assistant/summarize?window_days={days}&language={lang}{suffix}",
                        )
                get(f"/v1/analytics/overview?window_days={days}")
                get(f"/v1/analytics/quality?window_days={days}")
                get(f"/v1/analytics/outliers?window_days={days}")
                get(f"/v1/analytics/correlations?window_days={days}")
                get(f"/v1/analytics/change-points?window_days={days}")

            metrics = responses["/v1/catalog/metrics"]
            for metric in metrics:
                metric_id = metric["metric_id"]
                for days in (30, 60, 90, 180, 365):
                    get(f"/v1/analytics/series/{metric_id}?window_days={days}")
                    get(f"/v1/analytics/trends/{metric_id}?window_days={days}")
                get(f"/v1/analytics/compare?metric_id={metric_id}&days=30")
                get(f"/v1/references/{metric_id}?language=en", allow_missing=True)
                get(f"/v1/references/{metric_id}?language=es", allow_missing=True)

            for preset in ("study", "studio"):
                for presentation in ("masculine", "feminine"):
                    get(
                        f"/v1/analytics/body-model?preset={preset}&presentation={presentation}"
                        "&window_days=3650&max_points=400"
                    )

            delta_files_written = 0
            resolved_engine = args.engine
            for presentation in ("masculine", "feminine"):
                base_resp = client.get(
                    f"/v1/twins/base-mesh?presentation={presentation}&engine={args.engine}"
                )
                base_resp.raise_for_status()
                (TWINS_DIR / f"base-{presentation}.glb").write_bytes(base_resp.content)
                for use_filtered in (True, False):
                    uf = "true" if use_filtered else "false"
                    tl_resp = client.get(
                        f"/v1/twins/timeline?presentation={presentation}"
                        f"&window_days=3650&max_points={TWIN_V2_MAX_POINTS}"
                        f"&use_filtered={uf}&engine={args.engine}"
                    )
                    tl_resp.raise_for_status()
                    tl_payload = tl_resp.json()
                    resolved_engine = tl_payload["engine"]
                    responses[
                        f"/v1/twins/timeline?presentation={presentation}&use_filtered={uf}"
                    ] = tl_payload
                    for pt in tl_payload["points"]:
                        delta_key = pt["delta_key"]
                        delta_path = TWINS_DELTAS_DIR / f"{delta_key}.bin"
                        if not delta_path.exists():
                            delta_resp = client.get(f"/v1/twins/deltas/{delta_key}")
                            delta_resp.raise_for_status()
                            delta_path.write_bytes(delta_resp.content)
                            delta_files_written += 1

            staged: dict[str, dict] = {}
            for language, starters in (("en", STARTERS_EN), ("es", STARTERS_ES)):
                for question in starters:
                    response = client.post(
                        "/v1/assistant/chat",
                        json={
                            "question": question,
                            "history": [],
                            "window_days": 90,
                            "language": language,
                            "research_preview": False,
                        },
                        headers=headers,
                    )
                    response.raise_for_status()
                    payload = response.json()
                    key = _key(f"{question}|{language}|90|standard")
                    staged[key] = {"question": question, "language": language, "response": payload}

            store = client.app.state.vitalis.store
            cursor = store.cursor()
            for table in (
                "obs_numeric",
                "metric",
                "source_precedence",
                "lab_observation",
                "lab_panel",
            ):
                target = (TABLES / f"{table}.parquet").as_posix()
                cursor.execute(
                    f"COPY (SELECT * FROM {table} ORDER BY ALL) TO '{target}' (FORMAT PARQUET)"
                )

    (PUBLIC / "responses.json").write_text(
        json.dumps(responses, separators=(",", ":")), encoding="utf-8"
    )
    # Preserve committed research-preview staged answers; this builder emits standard-mode only.
    preserved_research = {}
    existing_assistant = PUBLIC / "assistant.json"
    if existing_assistant.exists():
        try:
            current = json.loads(existing_assistant.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            current = {}
        preserved_research = {
            key: value
            for key, value in current.items()
            if isinstance(value, dict)
            and isinstance(value.get("response"), dict)
            and value["response"].get("research_preview") is True
        }
    merged = {**preserved_research, **staged}
    (PUBLIC / "assistant.json").write_text(
        json.dumps(merged, separators=(",", ":")), encoding="utf-8"
    )
    print(f"wrote {PUBLIC / 'responses.json'} ({len(responses)} responses)")
    print(f"wrote {PUBLIC / 'assistant.json'} ({len(staged)} staged answers)")
    print(
        f"wrote {TWINS_DIR} (engine={resolved_engine}, 2 base GLBs, {delta_files_written} delta .bin files)"
    )


if __name__ == "__main__":
    main()
