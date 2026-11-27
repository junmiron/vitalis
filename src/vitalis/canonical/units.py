"""Unit registry: canonicalisation, conversion, and explicit-unit safety.

Fixes over v1:
- `lab.hdl` molar-mass conversion corrected from 35.495 -> 38.67 (exact cholesterol MW 386.65 g/mol).
- `ng/ml` no longer collapses to `ug/L` before marker-scoped lookup, preserving `lab.vitd` &
  `lab.folate` (`ng/mL` <-> `nmol/L`), while supporting `ug/L` <-> `nmol/L` equivalently (1 ng/mL = 1 ug/L).
- `to_canonical_value()` NEVER overrides an explicitly declared incompatible unit via `guess_unit()`.
"""

from __future__ import annotations

import math
import unicodedata

ALIASES: dict[str, str] = {
    "count/min": "/min",
    "bpm": "/min",
    "beats/min": "/min",
    "beatsperminute": "/min",
    "1/min": "/min",
    "m/sec": "m/s",
    "meter/second": "m/s",
    "metres/second": "m/s",
    "km/hr": "km/h",
    "km/h": "km/h",
    "g/day": "g/d",
    "gram/day": "g/d",
    "grams/day": "g/d",
    "mmhg": "mm[Hg]",
    "kilopascal": "kPa",
    "kg/m2": "kg/m2",
    "kg/m^2": "kg/m2",
    "steps": "{steps}",
    "{step}": "{steps}",
    "count": "{steps}",
    "percent": "%",
    "pct": "%",
    "kcal/day": "kcal/d",
    "kcal/d": "kcal/d",
    "kj": "kJ",
    "ms": "ms",
    "millisecond": "ms",
    "h": "h",
    "hr": "h",
    "hours": "h",
    "min": "min",
    "ug/l": "ug/L",
    "ng/ml": "ng/mL",
    "pg/ml": "pg/mL",
    "ng/l": "ng/L",
    "miu/l": "mIU/L",
    "µiu/ml": "mIU/L",
    "uiu/ml": "mIU/L",
    "u/l": "U/L",
    "iu/l": "U/L",
    "g/dl": "g/dL",
    "mg/dl": "mg/dL",
    "mmol/l": "mmol/L",
    "meq/l": "mEq/L",
    "umol/l": "umol/L",
    "µmol/l": "umol/L",
    "nmol/l": "nmol/L",
    "pmol/l": "pmol/L",
    "10*9/l": "10*9/L",
    "10^9/l": "10*9/L",
    "10^12/l": "10*12/L",
    "x10^9/l": "10*9/L",
    "fl": "fL",
    "ml/min/kg": "mL/min/kg",
    "ml/min·kg": "mL/min/kg",
    "ml/min.kg": "mL/min/kg",
    "ml/min/1.73m2": "mL/min/1.73m2",
    "ml/min/1,73m2": "mL/min/1.73m2",
}

LINEAR: dict[tuple[str, str], float] = {
    ("kg", "lb"): 2.2046226218,
    ("lb", "kg"): 0.45359237,
    ("g", "kg"): 0.001,
    ("kg", "g"): 1000.0,
    ("cm", "in"): 0.3937007874,
    ("in", "cm"): 2.54,
    ("mm[Hg]", "kPa"): 0.1333223684,
    ("kPa", "mm[Hg]"): 7.500616827,
    ("mL", "L"): 0.001,
    ("L", "mL"): 1000.0,
    ("kcal", "kJ"): 4.184,
    ("kJ", "kcal"): 0.2390057361,
    ("g/dL", "g/L"): 10.0,
    ("g/L", "g/dL"): 0.1,
    ("mg/dL", "mg/L"): 10.0,
    ("mg/L", "mg/dL"): 0.1,
    ("ng/mL", "ug/L"): 1.0,
    ("ug/L", "ng/mL"): 1.0,
    ("km/h", "m/s"): 1000.0 / 3600.0,
    ("m/s", "km/h"): 3.6,
}

MARKER_FACTORS: dict[str, dict[tuple[str, str], float]] = {
    "glucose.blood": {("mg/dL", "mmol/L"): 1 / 18.0182, ("mmol/L", "mg/dL"): 18.0182},
    "lab.glucose_fasting": {("mg/dL", "mmol/L"): 1 / 18.0182, ("mmol/L", "mg/dL"): 18.0182},
    "lab.tc": {("mg/dL", "mmol/L"): 1 / 38.67, ("mmol/L", "mg/dL"): 38.67},
    "lab.ldl": {("mg/dL", "mmol/L"): 1 / 38.67, ("mmol/L", "mg/dL"): 38.67},
    "lab.hdl": {("mg/dL", "mmol/L"): 1 / 38.67, ("mmol/L", "mg/dL"): 38.67},
    "lab.tg": {("mg/dL", "mmol/L"): 1 / 88.57, ("mmol/L", "mg/dL"): 88.57},
    "lab.creatinine": {("mg/dL", "umol/L"): 88.4, ("umol/L", "mg/dL"): 1 / 88.4},
    "lab.bilirubin_total": {("mg/dL", "umol/L"): 17.104, ("umol/L", "mg/dL"): 1 / 17.104},
    "lab.uric_acid": {("mg/dL", "umol/L"): 59.48, ("umol/L", "mg/dL"): 1 / 59.48},
    "lab.vitd": {
        ("ng/mL", "nmol/L"): 2.496,
        ("ug/L", "nmol/L"): 2.496,
        ("nmol/L", "ng/mL"): 1 / 2.496,
        ("nmol/L", "ug/L"): 1 / 2.496,
    },
    "lab.b12": {("pg/mL", "pmol/L"): 0.7378, ("pmol/L", "pg/mL"): 1 / 0.7378},
    "lab.folate": {
        ("ng/mL", "nmol/L"): 2.266,
        ("ug/L", "nmol/L"): 2.266,
        ("nmol/L", "ng/mL"): 1 / 2.266,
        ("nmol/L", "ug/L"): 1 / 2.266,
    },
    "lab.apob": {("mg/dL", "g/L"): 0.01, ("g/L", "mg/dL"): 100.0},
    "lab.hemoglobin": {("g/L", "g/dL"): 0.1, ("g/dL", "g/L"): 10.0},
    "lab.sodium": {("mEq/L", "mmol/L"): 1.0, ("mmol/L", "mEq/L"): 1.0},
    "lab.potassium": {("mEq/L", "mmol/L"): 1.0, ("mmol/L", "mEq/L"): 1.0},
    "lab.ferritin": {("ng/mL", "ug/L"): 1.0, ("ug/L", "ng/mL"): 1.0},
}

KNOWN_CANONICAL = frozenset(
    {
        "%",
        "{steps}",
        "score",
        "index",
        "ratio",
        "score_1_10",
        "hh:mm",
        "ms",
        "s",
        "min",
        "h",
        "d",
        "a",
        "/min",
        "kg",
        "g",
        "lb",
        "cm",
        "in",
        "m/s",
        "mm[Hg]",
        "kPa",
        "mL",
        "L",
        "kcal",
        "kJ",
        "kcal/d",
        "kg/m2",
        "kilogram_force",
        "U/L",
        "mIU/L",
        "ug/L",
        "ng/mL",
        "pg/mL",
        "mg/dL",
        "mmol/L",
        "mEq/L",
        "umol/L",
        "nmol/L",
        "pmol/L",
        "g/dL",
        "g/L",
        "mg/L",
        "ng/L",
        "fL",
        "mL/min/kg",
        "mL/min/1.73m2",
        "10*9/L",
        "10*12/L",
        "g/d",
    }
)


class UnitError(ValueError):
    """Raised when a unit cannot be canonicalised or converted."""


def normalise_unit(raw: str) -> str:
    """Canonicalise a unit string (case/diacritic-insensitive). Raises on unknown units."""
    if raw is None:
        raise UnitError("unit is required")
    text = unicodedata.normalize("NFKC", str(raw)).strip()
    if not text:
        raise UnitError("empty unit")
    key = text.lower().replace(" ", "")
    if key in ALIASES:
        return ALIASES[key]
    cleaned = text.translate(str.maketrans({"\u00b5": "u", "\u03bc": "u"}))
    if cleaned in KNOWN_CANONICAL:
        return cleaned
    raise UnitError(f"unknown unit {raw!r} — add it to the registry instead of guessing")


def convert(value: float, src: str, dst: str, metric_id: str | None = None) -> float:
    """Convert `value` from unit `src` to `dst`. Marker-scoped factors take precedence."""
    if not math.isfinite(value):
        raise UnitError(f"non-finite value: {value!r}")
    if src == dst:
        return float(value)
    if metric_id and (factor := MARKER_FACTORS.get(metric_id, {}).get((src, dst))):
        return float(value) * factor
    if (factor := LINEAR.get((src, dst))) is not None:
        return float(value) * factor
    if (inv := LINEAR.get((dst, src))) is not None and inv != 0:
        return float(value) / inv
    raise UnitError(
        f"no conversion registered: {src} -> {dst}" + (f" for {metric_id}" if metric_id else "")
    )


def to_canonical_value(
    metric_id: str, value: float, raw_unit: str, canonical_unit: str
) -> tuple[float, str]:
    """Normalise + convert a reported value; never guesses over an explicit incompatible unit."""
    if not math.isfinite(value):
        raise UnitError(f"non-finite value for {metric_id}: {value!r}")
    unit = normalise_unit(raw_unit)
    canonical = normalise_unit(canonical_unit)
    if unit == canonical:
        return float(value), unit
    try:
        return convert(value, unit, canonical, metric_id=metric_id), unit
    except UnitError:
        raise UnitError(
            f"{metric_id}: cannot reconcile reported unit {raw_unit!r} with canonical "
            f"{canonical_unit!r} for value {value} — route to human review"
        ) from None


__all__ = [
    "ALIASES",
    "LINEAR",
    "MARKER_FACTORS",
    "UnitError",
    "convert",
    "normalise_unit",
    "to_canonical_value",
]
