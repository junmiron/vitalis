"""Offline Digital Twin v2 service orchestrating estimation, solving, DuckDB & delta cache."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Literal

import numpy as np

from vitalis.analytics.twin_estimator import (
    DailyRawMetrics,
    build_physical_targets,
    estimate_body_states,
    select_calibration_anchor_index,
)
from vitalis.analytics.twin_state import BodyState
from vitalis.canonical import SOURCE_PRECEDENCE, DuckDBStore

from .adapter import BaseMeshManifest, ModelAdapter
from .anny_adapter import AnnyModelAdapter, anny_available
from .deltas import encode_int16_delta, read_glb_mesh
from .fallback_adapter import StudioMorphAdapter
from .solver import SOLVER_VERSION, CalibratedModelAdapter, InverseShapeSolver

_TWIN_V2_METRICS = (
    "weight.kg",
    "height.cm",
    "bmi",
    "body.fat.pct",
    "body.fat_mass.kg",
    "body.lean.kg",
    "body.muscle.kg",
    "body.total_muscle.kg",
    "body.skeletal_muscle.pct",
    "body.muscle.pct",
    "body.water.pct",
    "body.water_mass.kg",
    "bone.mass.kg",
    "body.visceral.fat",
    "body.subcutaneous_fat.pct",
    "waist.circumference",
    "vo2max.est",
    "mvpa.minutes",
)


def _downsample_indices(n: int, max_points: int, *, must_include: int | None = None) -> list[int]:
    if n <= max_points or max_points < 2:
        return list(range(n))
    keep = {0, n - 1}
    for i in range(max_points):
        keep.add(round(i * (n - 1) / (max_points - 1)))
    if must_include is not None and 0 <= must_include < n:
        keep.add(must_include)
        while len(keep) > max_points:
            removable = [idx for idx in keep if idx not in (0, n - 1, must_include)]
            if not removable:
                break
            nearest = min(removable, key=lambda idx: abs(idx - must_include))
            keep.remove(nearest)
    return sorted(keep)


class TwinEngineService:
    """High-level coordinator for Digital Twin v2 estimation, inverse fitting, and delta caching."""

    def __init__(
        self,
        store: DuckDBStore,
        *,
        cache_dir: Path,
        assets_dir: Path,
        anny_cache_dir: Path | None = None,
    ) -> None:
        self.store = store
        self.cache_dir = Path(cache_dir)
        self.assets_dir = Path(assets_dir)
        self.anny_cache_dir = anny_cache_dir
        self._adapters: dict[str, ModelAdapter] = {}

    def resolve_engine_name(
        self, requested: Literal["auto", "anny", "studio_morph"] = "auto"
    ) -> str:
        if requested == "anny":
            if not anny_available(self.anny_cache_dir):
                raise RuntimeError(
                    "Anny engine requested but `anny` / `ANNY_CACHE_DIR` is unavailable"
                )
            return "anny"
        if requested == "studio_morph":
            return "studio_morph"
        return "anny" if anny_available(self.anny_cache_dir) else "studio_morph"

    def get_adapter(self, engine: Literal["auto", "anny", "studio_morph"] = "auto") -> ModelAdapter:
        resolved = self.resolve_engine_name(engine)
        if resolved not in self._adapters:
            if resolved == "anny":
                self._adapters[resolved] = AnnyModelAdapter(anny_cache_dir=self.anny_cache_dir)
            else:
                self._adapters[resolved] = StudioMorphAdapter(self.assets_dir)
        return self._adapters[resolved]

    def ensure_base_mesh(
        self,
        presentation: Literal["masculine", "feminine"],
        *,
        engine: Literal["auto", "anny", "studio_morph"] = "auto",
    ) -> BaseMeshManifest:
        adapter = self.get_adapter(engine)
        base_path = self.cache_dir / adapter.name / f"base-{presentation}.glb"
        if base_path.is_file():
            verts, faces, _ = read_glb_mesh(base_path, mesh_name="body")
            return BaseMeshManifest(
                presentation=presentation,
                model_version=adapter.version,
                vertex_count=int(len(verts)),
                triangle_count=int(len(faces)),
                alignment_max_err_m=0.0,
                glb_path=base_path,
            )
        return adapter.export_base_glb(presentation, base_path)

    def read_delta_bytes(self, delta_key: str) -> bytes | None:
        for path in self.cache_dir.glob(f"*/*/deltas/{delta_key}.bin"):
            if path.is_file():
                return path.read_bytes()
        return None

    def _gather_daily_metrics(
        self,
        *,
        as_of: date | None,
        window_days: int,
    ) -> list[DailyRawMetrics]:
        end_day = as_of or self.store.max_observation_day() or date.today()
        frames = self.store.daily_frames(
            _TWIN_V2_METRICS, as_of_day=end_day, window_days=window_days, preferred_only=False
        )
        # Note: `metabolic.age.years` is intentionally NOT queried (display-only, never chronological age).
        by_day: dict[date, dict[str, tuple[float, str, str | None]]] = defaultdict(dict)
        for metric_id, frame in frames.items():
            for row in frame.itertuples(index=False):
                dev = getattr(row, "device_id", None)
                by_day[row.ts.date()][metric_id] = (
                    float(row.value),
                    str(row.source_system),
                    str(dev) if dev else None,
                )

        # Rolling 7-day MVPA helper
        mvpa_by_day: dict[date, float] = {
            day: vals["mvpa.minutes"][0] for day, vals in by_day.items() if "mvpa.minutes" in vals
        }

        raw_days: list[DailyRawMetrics] = []
        for day in sorted(by_day):
            row = by_day[day]
            counts: dict[str, int] = defaultdict(int)
            for _, src, _ in row.values():
                counts[src] += 1
            family = min(counts, key=lambda s: (-counts[s], SOURCE_PRECEDENCE.get(s, 99), s))
            mixed = any(src != family for _, src, _ in row.values())
            device_id = next((dev for _, src, dev in row.values() if src == family and dev), None)

            def val(mid: str, _row: dict[str, tuple[float, str, str | None]] = row) -> float | None:
                entry = _row.get(mid)
                return entry[0] if entry is not None else None

            circs: dict[str, float] = {}
            waist = val("waist.circumference")
            if waist is not None and waist > 0:
                circs["waist"] = waist

            weekly_act: float | None = None
            week_vals = [
                mvpa_by_day[day - timedelta(days=k)]
                for k in range(7)
                if (day - timedelta(days=k)) in mvpa_by_day
            ]
            if week_vals:
                weekly_act = float(sum(week_vals))

            raw_days.append(
                DailyRawMetrics(
                    day=day,
                    source_system=family,
                    device_id=device_id,
                    mixed_source=mixed,
                    weight_kg=val("weight.kg"),
                    height_cm=val("height.cm"),
                    bmi=val("bmi"),
                    body_fat_pct=val("body.fat.pct"),
                    fat_mass_kg=val("body.fat_mass.kg"),
                    ffm_kg=val("body.lean.kg"),
                    skeletal_muscle_kg=val("body.muscle.kg"),
                    total_muscle_kg=val("body.total_muscle.kg"),
                    skeletal_muscle_pct=val("body.skeletal_muscle.pct"),
                    muscle_pct=val("body.muscle.pct"),
                    water_pct=val("body.water.pct"),
                    water_kg=val("body.water_mass.kg"),
                    bone_kg=val("bone.mass.kg"),
                    visceral_rating=val("body.visceral.fat"),
                    subcutaneous_pct=val("body.subcutaneous_fat.pct"),
                    circumferences_cm=circs,
                    vo2max_est=val("vo2max.est"),
                    weekly_activity_minutes=weekly_act,
                )
            )
        return raw_days

    def solve_timeline(
        self,
        *,
        presentation: Literal["masculine", "feminine"] = "masculine",
        sex: Literal["masculine", "feminine"] | None = None,
        window_days: int = 3650,
        max_points: int = 200,
        as_of: date | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        engine: Literal["auto", "anny", "studio_morph"] = "auto",
        use_filtered: bool = True,
        height_cm: float | None = None,
        age_years: float | None = None,
        waist_cm: float | None = None,
        hip_cm: float | None = None,
        chest_cm: float | None = None,
        calibration_date: date | None = None,
    ) -> dict[str, Any]:
        raw_days = self._gather_daily_metrics(as_of=as_of, window_days=window_days)
        if date_from is not None:
            raw_days = [d for d in raw_days if d.day >= date_from]
        if date_to is not None:
            raw_days = [d for d in raw_days if d.day <= date_to]

        profile_circs: dict[str, float] = {}
        if waist_cm is not None:
            profile_circs["waist"] = float(waist_cm)
        if hip_cm is not None:
            profile_circs["hip"] = float(hip_cm)
        if chest_cm is not None:
            profile_circs["chest"] = float(chest_cm)

        states = estimate_body_states(
            raw_days,
            presentation=presentation,
            sex_physiology=sex,
            age_years=age_years,
            height_cm_override=height_cm,
            profile_circumferences_cm=profile_circs,
            calibration_date=calibration_date,
            use_filtered=use_filtered,
        )
        adapter = self.get_adapter(engine)
        base_manifest = self.ensure_base_mesh(presentation, engine=engine)
        base_verts, _, _ = read_glb_mesh(base_manifest.glb_path, mesh_name="body")

        if not states:
            return {
                "engine": adapter.name,
                "model_version": adapter.version,
                "solver_version": SOLVER_VERSION,
                "presentation": presentation,
                "vertex_count": base_manifest.vertex_count,
                "triangle_count": base_manifest.triangle_count,
                "etag": hashlib.sha256(
                    f"empty:{presentation}:{adapter.version}".encode()
                ).hexdigest()[:24],
                "points": [],
            }

        anchor_sel_idx: int | None = None
        cal_sig = ""
        if profile_circs:
            anchor_full_idx = select_calibration_anchor_index(
                [st.day for st in states], calibration_date
            )
            keep_indices = _downsample_indices(
                len(states), max_points, must_include=anchor_full_idx
            )
            anchor_sel_idx = keep_indices.index(anchor_full_idx)
        else:
            keep_indices = _downsample_indices(len(states), max_points)

        selected_states: list[BodyState] = [states[i] for i in keep_indices]
        if anchor_sel_idx is not None:
            anchor_day = selected_states[anchor_sel_idx].day
            cal_sig = hashlib.sha256(
                json.dumps(
                    {"cal_day": anchor_day.isoformat(), "circs": sorted(profile_circs.items())},
                    sort_keys=True,
                ).encode("utf-8")
            ).hexdigest()[:12]

        existing_solutions = self.store.get_twin_solutions(
            presentation,
            model_version=adapter.version,
            solver_version=SOLVER_VERSION,
        )
        base_solver = InverseShapeSolver(adapter)

        delta_dir = self.cache_dir / adapter.name / presentation / "deltas"
        delta_dir.mkdir(parents=True, exist_ok=True)

        state_rows: list[tuple[date, str, str, str, str, str]] = []
        solution_rows: list[tuple[Any, ...]] = []
        point_entries_by_idx: dict[int, dict[str, Any]] = {}
        cache_hashes: list[str] = []
        specs = adapter.param_specs(presentation)

        def _cache_hash(st: BodyState) -> str:
            raw_h = st.inputs_hash()
            if not cal_sig:
                return raw_h
            return hashlib.sha256(f"{raw_h}:{cal_sig}".encode()).hexdigest()[:24]

        def _solve_or_load_one(
            st: BodyState,
            active_solver: InverseShapeSolver,
            prev_theta: np.ndarray | None,
            dt_days: float,
        ) -> tuple[dict[str, Any], np.ndarray]:
            c_hash = _cache_hash(st)
            state_rows.append(
                (
                    st.day,
                    presentation,
                    st.inputs_hash(),
                    st.composition_tier,
                    st.geometry_tier,
                    json.dumps(st.to_dict(), separators=(",", ":")),
                )
            )
            cached = existing_solutions.get(st.day)
            delta_file_exists = (
                cached is not None and (delta_dir / f"{cached['delta_key']}.bin").is_file()
            )
            if cached is not None and cached["inputs_hash"] == c_hash and delta_file_exists:
                theta_dict = cached["theta"]
                theta_vec = np.asarray([float(theta_dict[s.name]) for s in specs], dtype=np.float64)
                achieved = cached["achieved"]
                circ_sd = cached["uncertainty"]
                delta_key = cached["delta_key"]
                delta_scale = cached["delta_scale"]
                delta_bytes = cached["delta_bytes"]
                out_of_env = cached["out_of_envelope"]
            else:
                targets = build_physical_targets(st)
                res, mesh = active_solver.solve(targets, prev_theta=prev_theta, dt_days=dt_days)
                if len(mesh.vertices) != len(base_verts):
                    raise RuntimeError(
                        f"vertex count mismatch between solved mesh ({len(mesh.vertices)}) "
                        f"and canonical base ({len(base_verts)})"
                    )
                raw_delta, delta_scale = encode_int16_delta(mesh.vertices, base_verts)
                delta_key = hashlib.sha256(
                    f"{presentation}:{adapter.version}:{SOLVER_VERSION}:{st.day.isoformat()}:{c_hash}".encode()
                ).hexdigest()[:24]
                (delta_dir / f"{delta_key}.bin").write_bytes(raw_delta)

                theta_dict = res.theta
                theta_vec = res.theta_vec
                achieved = res.achieved
                circ_sd = res.circumference_sd_cm
                delta_bytes = len(raw_delta)
                out_of_env = res.out_of_envelope
                solution_rows.append(
                    (
                        st.day,
                        presentation,
                        adapter.version,
                        SOLVER_VERSION,
                        c_hash,
                        json.dumps(theta_dict, separators=(",", ":")),
                        json.dumps(achieved, separators=(",", ":")),
                        json.dumps(circ_sd, separators=(",", ":")),
                        delta_key,
                        delta_scale,
                        delta_bytes,
                        base_manifest.vertex_count,
                        out_of_env,
                    )
                )
                if len(solution_rows) >= 4:
                    self.store.upsert_twin_body_states(state_rows)
                    self.store.upsert_twin_solutions(solution_rows)
                    state_rows.clear()
                    solution_rows.clear()

            entry = {
                "date": st.day,
                "inputs_hash": c_hash,
                "state": st.to_dict(),
                "theta": theta_dict,
                "achieved": achieved,
                "uncertainty_sd": circ_sd,
                "delta_key": delta_key,
                "delta_scale": delta_scale,
                "delta_bytes": delta_bytes,
                "out_of_envelope": out_of_env,
            }
            return entry, theta_vec

        try:
            if anchor_sel_idx is None:
                prev_theta: np.ndarray | None = None
                prev_day: date | None = None
                for idx, st in enumerate(selected_states):
                    dt_days = float((st.day - prev_day).days) if prev_day is not None else 1.0
                    entry, theta_vec = _solve_or_load_one(st, base_solver, prev_theta, dt_days)
                    point_entries_by_idx[idx] = entry
                    prev_theta = theta_vec
                    prev_day = st.day
            else:
                anchor_state = selected_states[anchor_sel_idx]
                anchor_entry, anchor_theta_vec = _solve_or_load_one(
                    anchor_state, base_solver, None, 1.0
                )
                point_entries_by_idx[anchor_sel_idx] = anchor_entry
                anchor_mu, _ = adapter.prior_mean_and_cov(build_physical_targets(anchor_state))
                cal_solver = InverseShapeSolver(
                    CalibratedModelAdapter(adapter, anchor_theta_vec, anchor_mu, presentation)
                )

                prev_fwd = anchor_theta_vec
                prev_day_fwd = anchor_state.day
                for idx in range(anchor_sel_idx + 1, len(selected_states)):
                    st = selected_states[idx]
                    dt_days = float(abs((st.day - prev_day_fwd).days))
                    entry, theta_vec = _solve_or_load_one(st, cal_solver, prev_fwd, dt_days)
                    point_entries_by_idx[idx] = entry
                    prev_fwd = theta_vec
                    prev_day_fwd = st.day

                prev_bwd = anchor_theta_vec
                prev_day_bwd = anchor_state.day
                for idx in range(anchor_sel_idx - 1, -1, -1):
                    st = selected_states[idx]
                    dt_days = float(abs((st.day - prev_day_bwd).days))
                    entry, theta_vec = _solve_or_load_one(st, cal_solver, prev_bwd, dt_days)
                    point_entries_by_idx[idx] = entry
                    prev_bwd = theta_vec
                    prev_day_bwd = st.day
        finally:
            if state_rows:
                self.store.upsert_twin_body_states(state_rows)
            if solution_rows:
                self.store.upsert_twin_solutions(solution_rows)

        point_entries = [point_entries_by_idx[i] for i in range(len(selected_states))]
        cache_hashes = [str(p["inputs_hash"]) for p in point_entries]
        etag_src = "|".join([adapter.version, SOLVER_VERSION, presentation, *cache_hashes])
        etag = hashlib.sha256(etag_src.encode("utf-8")).hexdigest()[:24]
        return {
            "engine": adapter.name,
            "model_version": adapter.version,
            "solver_version": SOLVER_VERSION,
            "presentation": presentation,
            "vertex_count": base_manifest.vertex_count,
            "triangle_count": base_manifest.triangle_count,
            "etag": etag,
            "points": point_entries,
        }


__all__ = ["TwinEngineService"]
