"""THE rule for the cloud address this system pairs with and connects to.

``endpoint_is_encrypted`` decides whether this system may connect to an
endpoint: ``wss://``, or plain ``ws://`` to this computer only (a loopback
development cloud), so the system-key-derived auth proof, signed traffic and a
tunnel's token never cross an unencrypted link. The agent asks it before every
connection (``cloud/agent.py``) and before a tunnel's data socket
(``cloud/tunnel.py``). The pair route asks it twice: of the endpoint the
pairing address implies, before the pairing token is sent
(``pairing_refusal``), and of the endpoint the cloud answers, after
``repaired_endpoint``, before it is saved.

The pairing address (``https://...``, what a person types) and the agent
endpoint (``wss://.../agent/v1``, what the cloud answers) map onto each other
here, both ways: ``agent_endpoint`` and ``api_url``. ``DEFAULT_CLOUD_API_URL``
is the one place the default cloud is written; the IDE reads it from
``/api/cloud/status``.
"""

from __future__ import annotations

from urllib.parse import SplitResult, urlsplit, urlunsplit

DEFAULT_CLOUD_API_URL = "https://cloud.openavc.com"
AGENT_PATH = "/agent/v1"

_LOOPBACK_NAMES = ("localhost", "127.0.0.1", "::1")
_SOCKET_SCHEME = {"https": "wss", "http": "ws"}
_HTTP_SCHEME = {socket: http for http, socket in _SOCKET_SCHEME.items()}


def _split(url: str) -> SplitResult | None:
    """The URL's parts, or None for one that does not parse (an unclosed
    IPv6 bracket, not a string)."""
    try:
        return urlsplit(url)
    except (ValueError, TypeError, AttributeError):
        return None


def endpoint_is_encrypted(endpoint: str) -> bool:
    """True if this system may send confidential payloads over this endpoint:
    ``wss://`` (TLS), or ``ws://`` to a loopback name, so a development cloud
    on this computer still works. Every other endpoint is refused."""
    parts = _split(endpoint)
    if parts is None:
        return False
    if parts.scheme == "wss":
        return True
    return parts.scheme == "ws" and (parts.hostname or "").lower() in _LOOPBACK_NAMES


def agent_endpoint(api_url: str) -> str:
    """The agent endpoint a cloud's pairing address implies: the socket form of
    its scheme, on the same host and port (``https://h`` gives
    ``wss://h/agent/v1``)."""
    parts = urlsplit(api_url)
    scheme = _SOCKET_SCHEME.get(parts.scheme, parts.scheme)
    return urlunsplit((scheme, parts.netloc, AGENT_PATH, "", ""))


DEFAULT_ENDPOINT = agent_endpoint(DEFAULT_CLOUD_API_URL)


def api_url(endpoint: str) -> str:
    """The cloud's HTTP address an agent endpoint names, "" for none
    (``wss://h/agent/v1`` gives ``https://h``). A path before ``/agent`` is
    kept, so a cloud served under a prefix keeps it."""
    if not endpoint:
        return ""
    parts = urlsplit(endpoint)
    scheme = _HTTP_SCHEME.get(parts.scheme, parts.scheme)
    path = parts.path
    cut = path.find("/agent")
    if cut >= 0:
        path = path[:cut]
    return urlunsplit((scheme, parts.netloc, path, "", ""))


def repaired_endpoint(pairing_address: str, endpoint: str) -> str:
    """The endpoint to store for a pairing: the cloud's answer, with one
    repair. A cloud behind a proxy that does not say the request came over
    https answers ``ws://`` for an ``https://`` pairing address; when the
    endpoint is ``ws://`` on the host and port the pairing address names (as
    written), its ``wss://`` form is stored. Anything else comes back as the
    cloud sent it, for ``endpoint_is_encrypted`` to judge."""
    sent = _split(pairing_address)
    got = _split(endpoint)
    if sent is None or got is None:
        return endpoint
    place = _place(got)
    same_place = place is not None and place == _place(sent)
    if sent.scheme == "https" and got.scheme == "ws" and same_place:
        return urlunsplit(got._replace(scheme="wss"))
    return endpoint


def _place(parts: SplitResult) -> tuple[str, int | None] | None:
    """The host and port a URL names, as written: an explicit 443 (https's
    own port, which a proxy's Host header may or may not carry) reads as none.
    None for a port that is not a number."""
    try:
        port = parts.port
    except ValueError:
        return None
    return (parts.hostname or "").lower(), None if port == 443 else port


def pairing_refusal(pairing_address: str) -> str:
    """Why this system will not pair with a cloud at this address, or "" when
    it may. Asked before the pairing token is sent, so an address this system
    would never connect to spends no token and creates no system in the
    cloud."""
    if endpoint_is_encrypted(agent_endpoint(pairing_address)):
        return ""
    https_form = urlunsplit(urlsplit(pairing_address)._replace(scheme="https"))
    return (
        f"{pairing_address} is not encrypted, so this system would not connect "
        f"to it. Pair with the cloud's https:// address ({https_form}). If the "
        "cloud has none, its operator must serve it over https first."
    )
