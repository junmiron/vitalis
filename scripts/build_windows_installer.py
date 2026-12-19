"""Build the Vitalis Windows 11 Program Files `.exe` installer (PyInstaller + Inno Setup 6)."""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PACKAGING_DIR = REPO_ROOT / "packaging" / "windows"
SPEC_PATH = PACKAGING_DIR / "vitalis.spec"
ISS_PATH = PACKAGING_DIR / "vitalis.iss"
ICON_PATH = PACKAGING_DIR / "vitalis.ico"
DIST_APP_DIR = REPO_ROOT / "dist" / "Vitalis"
DIST_EXE = DIST_APP_DIR / "Vitalis.exe"
INSTALLER_DIR = REPO_ROOT / "dist" / "installer"


def read_version() -> str:
    data = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return str(data["project"]["version"])


def find_iscc() -> Path:
    found = shutil.which("iscc")
    if found:
        return Path(found)
    candidates = [
        Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
        Path(r"C:\Program Files\Inno Setup 6\ISCC.exe"),
    ]
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        candidates.append(Path(local_app) / "Programs" / "Inno Setup 6" / "ISCC.exe")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        "Inno Setup 6 (ISCC.exe) not found. Install via: "
        "winget install --id JRSoftware.InnoSetup --exact"
    )


def run_step(cmd: list[str], *, cwd: Path = REPO_ROOT, env: dict[str, str] | None = None) -> None:
    print("+", " ".join(cmd), flush=True)
    proc = subprocess.run(cmd, cwd=cwd, env=env, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"Command failed (exit {proc.returncode}): {' '.join(cmd)}")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--skip-web",
        action="store_true",
        help="Skip running `npm --prefix apps/web run build` before bundling.",
    )
    args = parser.parse_args()

    version = read_version()
    print(f"Building Vitalis v{version} Windows installer...")

    if not args.skip_web:
        npm = shutil.which("npm") or shutil.which("npm.cmd")
        if not npm:
            raise FileNotFoundError("npm executable not found on PATH")
        run_step([npm, "--prefix", "apps/web", "run", "build"])

    if not ICON_PATH.is_file():
        run_step([sys.executable, str(PACKAGING_DIR / "generate_icon.py")])

    pyinstaller_cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--clean",
        "--noconfirm",
        "--workpath",
        str(REPO_ROOT / "build" / "pyinstaller"),
        "--distpath",
        str(REPO_ROOT / "dist"),
        str(SPEC_PATH),
    ]
    run_step(pyinstaller_cmd)

    if not DIST_EXE.is_file():
        raise FileNotFoundError(f"Expected built executable missing: {DIST_EXE}")

    with tempfile.TemporaryDirectory(prefix="vitalis-smoke-") as tmp_dir:
        env = dict(os.environ)
        env["VITALIS_DATA_DIR"] = tmp_dir
        run_step([str(DIST_EXE), "--check-only"], env=env)

    iscc = find_iscc()
    INSTALLER_DIR.mkdir(parents=True, exist_ok=True)
    run_step([str(iscc), f"/DAppVersion={version}", str(ISS_PATH)])

    installer_path = INSTALLER_DIR / f"Vitalis-Setup-{version}-win64.exe"
    if not installer_path.is_file():
        raise FileNotFoundError(f"Expected installer missing: {installer_path}")

    digest = sha256_file(installer_path)
    sha_path = installer_path.with_suffix(".exe.sha256")
    sha_path.write_text(f"{digest}  {installer_path.name}\n", encoding="utf-8")

    size_mb = installer_path.stat().st_size / (1024 * 1024)
    print(f"Installer ready: {installer_path}")
    print(f"Size:            {size_mb:.2f} MB")
    print(f"SHA-256:         {digest}")
    print(f"Checksum file:   {sha_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
