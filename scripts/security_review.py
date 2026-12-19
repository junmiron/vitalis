"""Public repository hygiene, secret, and non-medical module boundary scanner.

Run standalone (`python scripts/security_review.py`) or in CI to ensure:
- No databases, keys, or non-example env files sit in the publishable tree.
- No prohibited clinical/triage module names exist.
- No secrets, personal filesystem paths, or RFC1918 LAN IPs appear in tracked/repo text.
"""

from __future__ import annotations

import json
import re
import struct
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

EXCLUDED_DIRS = frozenset(
    {
        ".git",
        ".venv",
        "node_modules",
        "dist",
        "dist-demo",
        "build",
        "var",
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        "artifacts",
    }
)

BINARY_EXTENSIONS = frozenset(
    {
        ".zip",
        ".pdf",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".ico",
        ".woff",
        ".woff2",
        ".parquet",
        ".bin",
        ".pyc",
    }
)

FORBIDDEN_EXTENSIONS = frozenset({".duckdb", ".db", ".sqlite", ".sqlite3", ".key", ".pem"})

BANNED_FILENAME_FRAGMENTS = (
    "red-flags",
    "red_flags",
    "domain-weights",
    "domain_weights",
    "triage",
    "health_age",
    "health-age",
    "clinical_scores",
    "clinical-scores",
)

SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("AWS access key ID", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Private key header", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("API secret token (sk-)", re.compile(r"\bsk-[A-Za-z0-9]{20,}\b")),
    ("GitHub personal access token", re.compile(r"\bghp_[A-Za-z0-9]{20,}\b")),
)

PERSONAL_PATH_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "Windows/WSL user home path",
        re.compile(r"(?:[A-Za-z]:[\\/]|/mnt/[a-z]/)Users[\\/][A-Za-z0-9._-]+", re.IGNORECASE),
    ),
    (
        "macOS/Unix user home path",
        re.compile(r"(?<![A-Za-z0-9_.-])/(?:Users|home)/[A-Za-z0-9._-]+(?=[/\\]|$)"),
    ),
)

RFC1918_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "RFC1918 192.168.x.x address",
        re.compile(r"(?<![\d.])192\.168\.\d{1,3}\.\d{1,3}(?![\d.])"),
    ),
    (
        "RFC1918 10.x.x.x address",
        re.compile(r"(?<![\d.])10\.\d{1,3}\.\d{1,3}\.\d{1,3}(?![\d.])"),
    ),
    (
        "RFC1918 172.16-31.x.x address",
        re.compile(r"(?<![\d.])172\.(?:1[6-9]|2\d|3[0-1])\.\d{1,3}\.\d{1,3}(?![\d.])"),
    ),
)


def _tracked_files(repo_root: Path) -> set[str]:
    try:
        proc = subprocess.run(
            ["git", "ls-files"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return {
                line.strip().replace("\\", "/") for line in proc.stdout.splitlines() if line.strip()
            }
    except OSError:
        pass
    return set()


def _iter_repo_files(repo_root: Path) -> list[Path]:
    files: list[Path] = []
    for path in sorted(repo_root.rglob("*")):
        rel = path.relative_to(repo_root)
        parts = rel.parts
        if any(part in EXCLUDED_DIRS for part in parts):
            continue
        if not path.is_file():
            continue
        files.append(path)
    return files


def _scan_glb_asset(path: Path, rel_str: str) -> list[str]:
    """Validate a GLB container and scan its JSON chunk without decoding binary vertices."""
    violations: list[str] = []
    raw = path.read_bytes()
    if len(raw) < 20 or raw[:4] != b"glTF":
        return [f"{rel_str}:0: invalid GLB header"]
    version, total = struct.unpack_from("<II", raw, 4)
    if version != 2 or total != len(raw):
        return [f"{rel_str}:0: invalid GLB version or length"]
    if len(raw) > 64 * 1024 * 1024:
        return [f"{rel_str}:0: GLB exceeds size cap"]
    offset = 12
    json_text = ""
    while offset + 8 <= len(raw):
        length, chunk_type = struct.unpack_from("<I4s", raw, offset)
        offset += 8
        if offset + length > len(raw):
            return [f"{rel_str}:0: GLB chunk exceeds file"]
        if chunk_type == b"JSON":
            if json_text:
                return [f"{rel_str}:0: multiple GLB JSON chunks"]
            try:
                json_text = raw[offset : offset + length].decode("utf-8")
            except UnicodeDecodeError:
                return [f"{rel_str}:0: invalid GLB JSON chunk"]
        offset += length
    if not json_text:
        return [f"{rel_str}:0: missing GLB JSON chunk"]
    try:
        gltf = json.loads(json_text)
    except json.JSONDecodeError:
        return [f"{rel_str}:0: invalid GLB JSON"]
    for section in ("buffers", "images"):
        for item in gltf.get(section, []):
            uri = item.get("uri")
            if uri and not str(uri).startswith("data:"):
                violations.append(f"{rel_str}:0: external GLB {section} URI forbidden")
    is_test_file = rel_str.startswith("tests/")
    for lineno, line in enumerate(json_text.splitlines(), start=1):
        for label, pattern in SECRET_PATTERNS:
            if pattern.search(line):
                violations.append(f"{rel_str}:{lineno}: {label}")
        for label, pattern in PERSONAL_PATH_PATTERNS:
            if pattern.search(line):
                violations.append(f"{rel_str}:{lineno}: {label}")
        if not is_test_file:
            for label, pattern in RFC1918_PATTERNS:
                if pattern.search(line):
                    violations.append(f"{rel_str}:{lineno}: {label}")
    return violations


def scan_repository(repo_root: Path = REPO_ROOT) -> tuple[int, list[str]]:
    """Return `(files_scanned, violations)` for `repo_root`."""
    violations: list[str] = []
    tracked = _tracked_files(repo_root)
    files = _iter_repo_files(repo_root)
    scanned = 0

    for rel_tracked in sorted(tracked):
        name = Path(rel_tracked).name
        if name == ".env" or (name.startswith(".env.") and name != ".env.example"):
            violations.append(f"{rel_tracked}:0: forbidden tracked environment file")

    for path in files:
        rel_str = path.relative_to(repo_root).as_posix()
        name = path.name
        lower_name = name.lower()

        if name == ".env":
            # Gitignored root .env may exist locally for personal testing; flag only if tracked.
            continue

        scanned += 1

        if name.startswith(".env.") and name != ".env.example":
            violations.append(f"{rel_str}:0: forbidden environment file variant")
            continue

        if path.suffix.lower() in FORBIDDEN_EXTENSIONS:
            violations.append(f"{rel_str}:0: forbidden database/key artifact ({path.suffix})")
            continue

        for fragment in BANNED_FILENAME_FRAGMENTS:
            if fragment in lower_name:
                violations.append(f"{rel_str}:0: prohibited clinical module filename ({fragment})")
                break

        if path.suffix.lower() == ".glb":
            violations.extend(_scan_glb_asset(path, rel_str))
            continue

        if path.suffix.lower() in BINARY_EXTENSIONS:
            continue

        # Skip this scanner's own regex literal definitions.
        if rel_str == "scripts/security_review.py":
            continue

        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            try:
                text = path.read_text(encoding="latin-1")
            except OSError as exc:
                violations.append(f"{rel_str}:0: unreadable file ({exc})")
                continue

        is_test_file = rel_str.startswith("tests/")
        for lineno, line in enumerate(text.splitlines(), start=1):
            for label, pattern in SECRET_PATTERNS:
                if pattern.search(line):
                    violations.append(f"{rel_str}:{lineno}: {label}")
            for label, pattern in PERSONAL_PATH_PATTERNS:
                if pattern.search(line):
                    violations.append(f"{rel_str}:{lineno}: {label}")
            if not is_test_file:
                for label, pattern in RFC1918_PATTERNS:
                    if pattern.search(line):
                        violations.append(f"{rel_str}:{lineno}: {label}")

    return scanned, violations


def main() -> int:
    scanned, violations = scan_repository(REPO_ROOT)
    if violations:
        print(
            f"Security review FAILED ({len(violations)} violation(s) across {scanned} files):",
            file=sys.stderr,
        )
        for item in violations:
            print(f"  - {item}", file=sys.stderr)
        return 1
    print(f"Security review passed: {scanned} files scanned, 0 violations.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
