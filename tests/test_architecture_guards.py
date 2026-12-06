"""AST architecture, layer boundary, static reference domain, and governance checks."""

from __future__ import annotations

import ast
from pathlib import Path

from vitalis.references import ALLOWED_EDUCATIONAL_DOMAINS, load_reference_catalog

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = REPO_ROOT / "src" / "vitalis"

BANNED_HTTP_LIBS = frozenset({"requests", "urllib.request", "aiohttp", "httpx"})
BANNED_CLINICAL_FRAGMENTS = (
    "red-flags",
    "red_flags",
    "domain-weights",
    "domain_weights",
    "triage",
    "health_age",
    "clinical_scores",
)


def _imports_in_file(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
    return found


def test_no_http_clients_outside_llm() -> None:
    """Offline-only invariant: only `vitalis.llm` may import HTTP client libraries."""
    violations: list[str] = []
    for py_file in sorted(SRC_ROOT.rglob("*.py")):
        rel = py_file.relative_to(SRC_ROOT).as_posix()
        if rel.startswith("llm/"):
            continue
        imports = _imports_in_file(py_file)
        for mod in imports:
            for banned in BANNED_HTTP_LIBS:
                if mod == banned or mod.startswith(f"{banned}."):
                    violations.append(f"{rel}: forbidden HTTP client import {mod!r}")
    assert not violations, "\n".join(violations)


def test_analytics_never_imports_api_or_llm() -> None:
    """Layering invariant: `vitalis.analytics` stays decoupled from `api` and `llm`."""
    violations: list[str] = []
    for py_file in sorted((SRC_ROOT / "analytics").rglob("*.py")):
        rel = py_file.relative_to(SRC_ROOT).as_posix()
        for mod in _imports_in_file(py_file):
            if mod.startswith("vitalis.api") or mod.startswith("vitalis.llm"):
                violations.append(f"{rel}: forbidden analytics import {mod!r}")
    assert not violations, "\n".join(violations)


def test_importers_and_canonical_never_import_llm() -> None:
    """Layering invariant: `importers` and `canonical` stay decoupled from `vitalis.llm`."""
    violations: list[str] = []
    for layer in ("importers", "canonical"):
        for py_file in sorted((SRC_ROOT / layer).rglob("*.py")):
            rel = py_file.relative_to(SRC_ROOT).as_posix()
            for mod in _imports_in_file(py_file):
                if mod == "vitalis.llm" or mod.startswith("vitalis.llm."):
                    violations.append(f"{rel}: forbidden llm import {mod!r}")
    assert not violations, "\n".join(violations)


def test_no_banned_clinical_modules_in_repo() -> None:
    excluded = {".git", ".venv", "node_modules", "var", "__pycache__"}
    hits: list[str] = []
    for path in REPO_ROOT.rglob("*"):
        if any(part in excluded for part in path.parts):
            continue
        low = path.name.lower()
        for frag in BANNED_CLINICAL_FRAGMENTS:
            if frag in low:
                hits.append(path.relative_to(REPO_ROOT).as_posix())
    assert not hits, f"Banned clinical filenames found: {hits}"


def test_no_committed_body_model_files() -> None:
    """Licensed model files and candidate meshes stay outside the repository."""
    excluded = {
        ".git",
        ".venv",
        "node_modules",
        "var",
        "__pycache__",
        "dist",
        "dist-demo",
        "build",
    }
    forbidden_suffixes = (".pkl", ".npz", ".pt", ".onnx", ".litertlm", ".task", ".gguf")
    forbidden_parts = {"model-cache", "model-candidates"}
    hits: list[str] = []
    for path in REPO_ROOT.rglob("*"):
        if any(part in excluded for part in path.parts):
            continue
        if path.suffix.lower() in forbidden_suffixes or any(
            part in forbidden_parts for part in path.parts
        ):
            hits.append(path.relative_to(REPO_ROOT).as_posix())
    assert not hits, f"Committed model files found: {hits}"


def test_body_targets_stays_build_time_only() -> None:
    """Runtime modules must not import the build-time target or adapter layers."""
    violations: list[str] = []
    for py_file in sorted(SRC_ROOT.rglob("*.py")):
        rel = py_file.relative_to(SRC_ROOT).as_posix()
        if rel == "analytics/body_targets.py":
            continue
        for mod in _imports_in_file(py_file):
            if mod.endswith("body_targets") or mod.startswith("twin_models"):
                violations.append(f"{rel}: forbidden build-time import {mod!r}")
    assert not violations, "\n".join(violations)


def test_reference_catalog_urls_match_allowlist() -> None:
    catalog = load_reference_catalog(REPO_ROOT / "data" / "educational-references.yaml")
    assert len(catalog.entries) >= 25
    for entry in catalog.entries.values():
        assert entry.sources, f"{entry.topic_id} missing sources"
        for link in entry.sources:
            assert link.url.startswith("https://")
            host = link.url.split("/")[2].lower()
            assert any(
                host == allowed or host.endswith(f".{allowed}")
                for allowed in ALLOWED_EDUCATIONAL_DOMAINS
            ), f"Disallowed domain for {entry.topic_id}: {link.url}"


def test_required_legal_and_agent_documents() -> None:
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert "# Intended Purpose" in readme
    assert "# Legal Notice and Disclaimer" in readme
    assert "not a certified medical device" in readme

    agents = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert "# AI Coding Agent System Instructions" in agents
    assert "The application is NOT a medical device" in agents
