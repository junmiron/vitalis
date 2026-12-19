"""Unit tests for frozen-bundle runtime paths and the desktop launcher."""

from __future__ import annotations

import socket
import sys
from pathlib import Path

import pytest

from vitalis import desktop, runtime_paths


def test_runtime_paths_dev_defaults() -> None:
    assert runtime_paths.is_frozen() is False
    assert (runtime_paths.bundle_root() / "data" / "metrics-catalog.csv").is_file()
    assert runtime_paths.default_data_dir() == Path("./var")


def test_runtime_paths_frozen_windows(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    meipass = tmp_path / "meipass"
    local_app = tmp_path / "LocalAppData"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(meipass), raising=False)
    monkeypatch.setattr(runtime_paths.os, "name", "nt")
    monkeypatch.setenv("LOCALAPPDATA", str(local_app))

    assert runtime_paths.is_frozen() is True
    assert runtime_paths.bundle_root() == meipass.resolve()
    assert runtime_paths.default_data_dir() == local_app / "Vitalis"


def test_select_available_port_falls_back_when_busy() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen(1)
        busy_port = occupied.getsockname()[1]
        picked = desktop._select_available_port("127.0.0.1", busy_port)
    assert picked != busy_port
    assert picked > 0


def test_desktop_check_only_initializes_temp_store(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("VITALIS_DATA_DIR", str(tmp_path))
    rc = desktop.main(["--check-only"])
    assert rc == 0
    assert (tmp_path / "vitalis.duckdb").is_file()
    assert capsys.readouterr().out.strip() == "OK"
