"""Load the build-time target dataclass without importing the runtime analytics package.

The canonical definition lives at ``src/vitalis/analytics/body_targets.py``. Loading it
directly keeps offline model fitting independent of the app's runtime dependency tree.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_PATH = Path(__file__).resolve().parents[2] / "src" / "vitalis" / "analytics" / "body_targets.py"
_SPEC = importlib.util.spec_from_file_location("vitalis_body_targets", _PATH)
if _SPEC is None or _SPEC.loader is None:
    raise RuntimeError(f"Cannot load build-time targets from {_PATH}")
_MODULE = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _MODULE
_SPEC.loader.exec_module(_MODULE)

BodyTargets = _MODULE.BodyTargets
BODY_DENSITY_KG_M3 = _MODULE.BODY_DENSITY_KG_M3
