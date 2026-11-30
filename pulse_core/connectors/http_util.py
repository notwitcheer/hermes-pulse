"""Stdlib HTTP helpers with strict same-origin redirect enforcement.

Prevents credentialed requests (GitHub Bearer token, X API v2 Bearer token,
YouTube API key) from following redirects to another host, port, or scheme.
"""
from __future__ import annotations

import urllib.error
import urllib.parse
import urllib.request
from typing import Any

_DEFAULT_PORTS = {"http": 80, "https": 443}


def url_origin(url: str) -> tuple[str, str, int | None]:
    """Return normalized (scheme, hostname, effective_port) for *url*."""
    parsed = urllib.parse.urlparse(url)
    scheme = (parsed.scheme or "").lower()
    port = parsed.port
    host = (parsed.hostname or "").lower().rstrip(".")
    return scheme, host, port if port is not None else _DEFAULT_PORTS.get(scheme)


class SameOriginRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Allow redirects only within the original request's exact (scheme, host, port).

    Refuses cross-host redirects and scheme downgrades before urllib can forward
    Authorization headers or query-string credentials to another host.
    """

    def __init__(self, original_url: str) -> None:
        super().__init__()
        self._original_origin = url_origin(original_url)

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        resolved = urllib.parse.urljoin(req.full_url, newurl)
        dest_origin = url_origin(resolved)
        if dest_origin != self._original_origin:
            raise urllib.error.HTTPError(
                req.full_url,
                code,
                f"Refused cross-origin redirect from {self._original_origin[0]}://{self._original_origin[1]} "
                f"to {dest_origin[0]}://{dest_origin[1]}",
                headers,
                fp,
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def open_same_origin(request: urllib.request.Request, *, timeout: float = 30.0) -> Any:
    """Open *request* with a redirect handler that refuses any cross-origin redirect."""
    opener = urllib.request.build_opener(SameOriginRedirectHandler(request.full_url))
    return opener.open(request, timeout=timeout)
