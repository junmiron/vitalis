"""Sleep session reconstruction from Apple Health `HKCategoryTypeIdentifierSleepAnalysis`.

Supports BOTH:
- iOS 16+ string category values (`HKCategoryValueSleepAnalysisAsleepCore`, etc.)
- Apple HealthKit numeric enum (`0=in_bed, 1=asleep_unspecified, 2=awake, 3=core, 4=deep, 5=rem`)
and correctly tracks `prev_end = max(prev_end, end)` across overlapping `in_bed` + stage intervals.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from .parser import RawAppleRecord

SLEEP_TYPE_ID = "HKCategoryTypeIdentifierSleepAnalysis"

_STRING_STAGE_MAP: dict[str, str] = {
    "hkcategoryvaluesleepanalysisinbed": "in_bed",
    "hkcategoryvaluesleepanalysisasleepunspecified": "core",
    "hkcategoryvaluesleepanalysisasleep": "core",
    "hkcategoryvaluesleepanalysisawake": "awake",
    "hkcategoryvaluesleepanalysisasleepcore": "core",
    "hkcategoryvaluesleepanalysisasleepdeep": "deep",
    "hkcategoryvaluesleepanalysisasleeprem": "rem",
}

# Apple HealthKit HKCategoryValueSleepAnalysis integer enum
_INT_STAGE_MAP: dict[int, str] = {
    0: "in_bed",
    1: "core",  # asleepUnspecified
    2: "awake",
    3: "core",  # asleepCore
    4: "deep",  # asleepDeep
    5: "rem",  # asleepREM
}

ASLEEP_STAGES = ("core", "deep", "rem")


@dataclass(slots=True)
class SleepSession:
    onset: datetime
    offset: datetime
    minutes: dict[str, float] = field(default_factory=dict)
    n_samples: int = 0

    @property
    def asleep_min(self) -> float:
        return sum(self.minutes.get(stage, 0.0) for stage in ASLEEP_STAGES)

    @property
    def in_bed_min(self) -> float:
        return self.minutes.get("in_bed", 0.0)

    @property
    def efficiency_pct(self) -> float | None:
        if self.in_bed_min <= 0:
            return None
        return min(100.0, self.asleep_min / self.in_bed_min * 100.0)


def _parse_stage(raw_val: str | None) -> str | None:
    if not raw_val:
        return None
    cleaned = raw_val.strip()
    mapped = _STRING_STAGE_MAP.get(cleaned.lower())
    if mapped is not None:
        return mapped
    try:
        num = float(cleaned)
    except ValueError:
        return None
    if num.is_integer():
        return _INT_STAGE_MAP.get(int(num))
    return None


def reconstruct_sessions(
    samples: list[RawAppleRecord], *, gap_minutes: float = 60.0
) -> tuple[list[SleepSession], int]:
    usable: list[tuple[datetime, datetime, str]] = []
    for sample in samples:
        if sample.start_dt is None or sample.end_dt is None:
            continue
        stage = _parse_stage(sample.value_raw)
        if stage is None:
            continue
        usable.append((sample.start_dt, sample.end_dt, stage))

    sessions: list[SleepSession] = []
    current: SleepSession | None = None
    prev_end: datetime | None = None
    for start, end, stage in sorted(usable, key=lambda item: (item[0], item[1], item[2])):
        if end < start:
            end = start
        gap = (start - prev_end).total_seconds() / 60.0 if prev_end is not None else float("inf")
        if current is None or gap > gap_minutes:
            current = SleepSession(onset=start, offset=end)
            sessions.append(current)
        else:
            current.offset = max(current.offset, end)
        minutes_in_stage = (end - start).total_seconds() / 60.0
        current.minutes[stage] = current.minutes.get(stage, 0.0) + minutes_in_stage
        current.n_samples += 1
        prev_end = end if prev_end is None else max(prev_end, end)

    return sessions, len(samples) - len(usable)


def daily_sleep_metrics(sessions: list[SleepSession]) -> dict[str, dict[str, float]]:
    by_day: dict[str, list[SleepSession]] = {}
    for session in sessions:
        local_end = session.offset.astimezone(session.offset.tzinfo)
        by_day.setdefault(local_end.date().isoformat(), []).append(session)

    out: dict[str, dict[str, float]] = {}
    for day, group in sorted(by_day.items()):
        asleep = sum(s.asleep_min for s in group)
        if asleep <= 0:
            continue
        row: dict[str, float] = {"sleep.duration_total": round(asleep / 60.0, 4)}
        longest = max(group, key=lambda s: (s.offset - s.onset).total_seconds())
        if longest.efficiency_pct is not None:
            row["sleep.efficiency"] = round(longest.efficiency_pct, 2)
        deep = sum(s.minutes.get("deep", 0.0) for s in group)
        rem = sum(s.minutes.get("rem", 0.0) for s in group)
        row["sleep.deep_pct"] = round(deep / asleep * 100.0, 2)
        row["sleep.rem_pct"] = round(rem / asleep * 100.0, 2)
        out[day] = row
    return out


__all__ = [
    "SLEEP_TYPE_ID",
    "SleepSession",
    "daily_sleep_metrics",
    "reconstruct_sessions",
]
