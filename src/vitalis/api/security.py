"""Localhost CSRF, DNS-rebinding Host allowlist, and optional Bearer token verification."""

from __future__ import annotations

import secrets
from urllib.parse import urlparse

from fastapi import HTTPException, Request

ALLOWED_LOCAL_HOSTS = frozenset(
    {"127.0.0.1", "localhost", "::1", "[::1]", "testserver", "testclient"}
)
CSRF_COOKIE_NAME = "vitalis_csrf"
CSRF_HEADER_NAME = "X-Vitalis-CSRF"

_PROTECTED_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def verify_host_header(request: Request) -> None:
    """Block DNS-rebinding attacks by validating the Host header."""
    raw_host = request.headers.get("host", "")
    hostname = (
        raw_host.split(":")[0].lower()
        if not raw_host.startswith("[")
        else raw_host.split("]")[0].lower() + "]"
    )
    settings = request.app.state.settings
    configured = {settings.host.lower()} | ALLOWED_LOCAL_HOSTS
    if hostname not in configured:
        raise HTTPException(
            status_code=403,
            detail={"code": "invalid_host", "message": f"disallowed Host header {raw_host!r}"},
        )


def verify_request_origin_and_auth(request: Request) -> None:
    """Enforce Host check, cross-site request guards, and CSRF or Bearer token auth."""
    verify_host_header(request)
    settings = request.app.state.settings
    expected_token: str | None = getattr(settings, "api_token", None)

    # Check explicit Bearer token if supplied or required on non-loopback binds
    scheme, _, presented = request.headers.get("authorization", "").partition(" ")
    bearer_ok = bool(
        expected_token
        and scheme.lower() == "bearer"
        and secrets.compare_digest(presented.strip(), expected_token)
    )

    client_host = request.client.host if request.client else ""
    is_proxied = bool(request.headers.get("x-forwarded-for") or request.headers.get("forwarded"))
    if expected_token and (is_proxied or client_host not in ALLOWED_LOCAL_HOSTS) and not bearer_ok:
        raise HTTPException(
            status_code=401,
            detail={"code": "unauthorized", "message": "missing or invalid bearer token"},
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Browser CSRF / cross-origin guard on all mutating endpoints and full data exports
    needs_csrf = (
        request.method in _PROTECTED_METHODS
        or request.url.path == "/v1/export"
        or request.url.path.startswith("/v1/export/")
    )
    if not needs_csrf or bearer_ok:
        return

    sec_fetch_site = (request.headers.get("sec-fetch-site") or "").lower()
    if sec_fetch_site == "cross-site":
        raise HTTPException(
            status_code=403,
            detail={"code": "csrf_rejected", "message": "cross-site browser request blocked"},
        )

    origin = request.headers.get("origin")
    if origin and origin not in set(settings.cors_origins):
        parsed_origin = urlparse(origin)
        scheme = parsed_origin.scheme
        same_origin = (
            scheme == request.url.scheme
            and (parsed_origin.hostname or "").lower() == (request.url.hostname or "").lower()
            and (parsed_origin.port or (443 if scheme == "https" else 80))
            == (request.url.port or (443 if scheme == "https" else 80))
        )
        if not same_origin:
            raise HTTPException(
                status_code=403,
                detail={"code": "origin_rejected", "message": f"disallowed Origin {origin!r}"},
            )

    expected_csrf: str = request.app.state.vitalis.csrf_token
    header_csrf = request.headers.get(CSRF_HEADER_NAME, "")
    cookie_csrf = request.cookies.get(CSRF_COOKIE_NAME, "")
    if not (
        secrets.compare_digest(header_csrf, expected_csrf)
        or (
            cookie_csrf
            and secrets.compare_digest(header_csrf, cookie_csrf)
            and secrets.compare_digest(cookie_csrf, expected_csrf)
        )
    ):
        raise HTTPException(
            status_code=403,
            detail={"code": "csrf_required", "message": "missing or invalid X-Vitalis-CSRF token"},
        )


__all__ = [
    "ALLOWED_LOCAL_HOSTS",
    "CSRF_COOKIE_NAME",
    "CSRF_HEADER_NAME",
    "verify_host_header",
    "verify_request_origin_and_auth",
]
