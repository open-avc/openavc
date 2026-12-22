"""A plugin's proxied request (``PluginAPI.proxy_to``): what of it goes on to
the address the plugin names, and what of the answer comes back. What the
browser signed in to OpenAVC with goes neither way."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from openavc.utils.net_safety import assert_safe_outbound_url
from openavc.utils.outbound import internet_client, is_local_destination
from openavc.utils.request_origin import CLOUD_SESSION_HEADER, TUNNEL_HEADER

# Hop-by-hop headers that must not be forwarded across a proxy boundary
# (RFC 7230 §6.1). Stripped in both directions.
_HOP_BY_HOP = frozenset({
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade",
})

_NOT_SENT = _HOP_BY_HOP | {
    "host", "content-length",
    "authorization", "cookie", "x-api-key", CLOUD_SESSION_HEADER.lower(), TUNNEL_HEADER.lower(),
}
_NOT_RETURNED = _HOP_BY_HOP | {"content-length", "content-encoding", "set-cookie"}


def _without(headers: Any, left_out: frozenset[str]) -> dict[str, str]:
    return {name: value for name, value in headers.items() if name.lower() not in left_out}


async def proxied(url: str, request: Any, *, timeout: float, allow_internal: bool) -> Any:
    """``request`` sent on to ``url``, and the answer to give for it."""
    import httpx
    from starlette.responses import Response

    from openavc.api.plugin_ext import PLUGIN_TOKEN_HEADER, PLUGIN_TOKEN_QUERY

    await assert_safe_outbound_url(url, allow_internal=allow_internal)
    # An internet service: the OS certificate store and the environment's
    # proxy. A sidecar on this computer or the local network: directly.
    client_cm = (
        httpx.AsyncClient(timeout=timeout, trust_env=False)
        if is_local_destination(urlsplit(url).hostname)
        else internet_client(timeout=timeout)
    )
    async with client_cm as client:
        upstream = await client.request(
            request.method,
            url,
            content=await request.body(),
            headers=_without(request.headers, _NOT_SENT | {PLUGIN_TOKEN_HEADER}),
            params={k: v for k, v in request.query_params.items() if k != PLUGIN_TOKEN_QUERY},
        )
    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        headers=_without(upstream.headers, _NOT_RETURNED),
    )
