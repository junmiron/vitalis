"""Desktop launcher for the packaged Vitalis offline local workbench."""

from __future__ import annotations

import argparse
import contextlib
import logging
import socket
import threading
import time
import webbrowser
from collections.abc import Sequence

import uvicorn

from vitalis import __version__
from vitalis.api.config import Settings
from vitalis.api.main import create_app
from vitalis.api.state import build_state
from vitalis.runtime_paths import is_frozen

log = logging.getLogger(__name__)


def _select_available_port(host: str, preferred_port: int) -> int:
    """Return `preferred_port` if bindable, otherwise an available ephemeral loopback port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind((host, preferred_port))
            return preferred_port
        except OSError:
            pass
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as fallback:
        fallback.bind((host, 0))
        return int(fallback.getsockname()[1])


def _open_browser_when_ready(host: str, port: int, *, timeout_s: float = 30.0) -> None:
    """Poll the local TCP port until listening, then open the default system browser."""
    deadline = time.monotonic() + timeout_s
    url = f"http://{host}:{port}/"
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.25):
                webbrowser.open(url)
                return
        except OSError:
            time.sleep(0.15)


def _configure_logging(settings: Settings) -> None:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    log_file = settings.data_dir / "vitalis.log"
    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    with contextlib.suppress(OSError):
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vitalis-desktop",
        description="Launch the local offline Vitalis Data Explorer workbench.",
    )
    parser.add_argument("--host", default=None, help="Loopback bind host (default: 127.0.0.1).")
    parser.add_argument(
        "--port", type=int, default=None, help="Preferred loopback port (default: 8777)."
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Start the local server without opening a browser tab.",
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Verify bundled catalog, database initialization, and assets, then exit.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(list(argv) if argv is not None else None)
    base_settings = Settings()
    host = args.host if args.host is not None else base_settings.host
    preferred_port = args.port if args.port is not None else base_settings.port

    if args.check_only:
        settings = base_settings.model_copy(update={"host": host, "port": preferred_port})
        _configure_logging(settings)
        state = build_state(settings)
        try:
            if len(state.catalog) == 0:
                raise RuntimeError("metrics catalog loaded with zero entries")
            if is_frozen() and not (settings.web_dist_dir / "index.html").is_file():
                raise FileNotFoundError(
                    f"bundled web UI missing: {settings.web_dist_dir / 'index.html'}"
                )
        finally:
            state.store.close()
        print("OK")
        return 0

    port = _select_available_port(host, preferred_port)
    settings = base_settings.model_copy(update={"host": host, "port": port})
    _configure_logging(settings)

    url = f"http://{host}:{port}/"
    print("=" * 64)
    print(f"Vitalis Data Explorer v{__version__} (offline local workbench)")
    print(f"URL:       {url}")
    print(f"Data dir:  {settings.data_dir}")
    print("Close this window or press Ctrl+C to stop the local server.")
    print("=" * 64)

    if port != preferred_port:
        log.warning(
            "preferred port %s is already in use; switched to %s",
            preferred_port,
            port,
        )

    app = create_app(settings)
    if not args.no_browser:
        threading.Thread(
            target=_open_browser_when_ready,
            args=(host, port),
            daemon=True,
        ).start()

    config = uvicorn.Config(
        app,
        host=host,
        port=port,
        log_level=settings.log_level.lower(),
        access_log=False,
    )
    server = uvicorn.Server(config)
    server.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
