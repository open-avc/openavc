"""THE line an HTTP request reaches a simulated device's handlers as, and the
line a request the driver declares arrives as.

The generated simulator (``yaml_auto``) answers HTTP through the handler chain
a text device's lines meet, so each request is written as one line
(``dispatched_line``)::

    METHOD <target>            a request with no body
    METHOD <target>|<body>     a request with one, the body as it was sent

``<target>`` is the request's path and query decoded once (``arrived_target``,
which the generated simulator reads every request's target with): an escape in
the path is its character, and the query is split into its pairs and each key
and value decoded once, a ``+`` a space, so a value holding an encoded ``&``
arrives holding ``&`` and a capture reads it whole. A hand-written simulator's
``handle_request`` is handed the path its web server decodes, which keeps a
query's ``%26``, ``%3D`` and ``%2B`` as they came.

Every matcher built from a declared request (a command's, a device setting
write's, a poll or start-up line's, a Generic device's status poll, a push
registration) and the simulator validator's line for a raw HTTP query predict
the line with ``sent_line`` (``sent_text_line`` for a line of text), never by
writing the fields out themselves. The
request is built by the HTTP client the driver sends with, from the fields as
the driver reads them: GET (a setting write POST) and the root when the method
or the path is left out (``drivers/http_commands.request_target``), the
leading slash added, ``query_params`` in place of a query written in the path,
each value written as the client writes it (``true`` / ``false``, nothing for
a null), and a body that parses as JSON sent as JSON, written compactly, any
other as written (``transport/http_line.body_parts``). Its target is then
read back by ``arrived_target``.

A placeholder is carried through as itself. While the request is built each
one stands in as a run of digits, which a URL keeps as it is and a JSON body
reads as a number or text wherever a value can stand, so the body still
parses and is compacted around it; then the placeholder is put back, for the
builder to turn into its capture. A value that makes the filled body text the
driver cannot parse as JSON (a bare ``True``) goes out as written, and is
matched by nothing: the device would refuse that body too. A request the client
will not build at all (a control character in its path, a body JSON cannot
write, such as ``NaN``) has no line (None): the driver cannot send it either,
so no handler is built for it.

The client (httpx) is imported only when a line is predicted, so a simulator
of another transport never loads it.
"""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import unquote_plus

from openavc.drivers.http_commands import request_body, request_query
from openavc.drivers.spec import PLACEHOLDER
from openavc.transport.http_line import read_http_line, rooted

logger = logging.getLogger("openavc.simulator.yaml_auto")

#: What may follow a request line when its body is matched as anything: a
#: command's body, which no capture reads.
ANY_BODY = r"(?:\|.*)?"

#: The first stand-in's digits; each next placeholder takes the next number.
_FIRST_STAND_IN = 7_310_000_001


def dispatched_line(method: str, target: str, body: str) -> str:
    """A request as one line: ``METHOD target``, then ``|`` and the body when
    it has one."""
    head = f"{method} {target}"
    return f"{head}|{body}" if body else head


def arrived_target(url: Any) -> str:
    """A request's target decoded once: ``url`` (a parsed URL, as the server
    hands a request's) its path decoded, then its query after a ``?`` when it
    has one, each pair's key and value decoded apart."""
    query = url.raw_query_string
    if not query:
        return url.path
    return f"{url.path}?{'&'.join(_decoded_pair(pair) for pair in query.split('&'))}"


def _decoded_pair(pair: str) -> str:
    """One ``key=value`` of a query as written on the wire, each side decoded
    as a form decodes it (a ``+`` is a space)."""
    key, equals, value = pair.partition("=")
    return unquote_plus(key) + equals + unquote_plus(value)


def sent_line(method: str, path: str, query: Any = None, body: Any = None) -> str | None:
    """The line a declared request arrives as, each placeholder in place:
    ``method`` and ``path`` as ``request_target`` reads them, ``query`` the
    request's ``query_params`` and ``body`` its body as written (the module
    docstring has the rules); None for a request the client will not build."""
    import httpx

    stand_ins = _StandIns()
    try:
        request = _client().build_request(
            method.upper(),
            rooted(stand_ins.into(path)),
            params=request_query(query, stand_ins.into),
            **_body(body, stand_ins),
        )
    except (httpx.InvalidURL, ValueError, TypeError) as error:
        logger.debug("No line for %s %r: the request cannot be built (%s)", method, path, error)
        return None
    target = arrived_target(_parsed(request.url.raw_path.decode("ascii")))
    return stand_ins.back(dispatched_line(request.method, target, request.content.decode("utf-8")))


def sent_text_line(text: str) -> str | None:
    """The line an HTTP text line (a poll, start-up or follow-up line, a
    read-back query) arrives as: read as the driver reads one
    (``transport/http_line.read_http_line``), then predicted as a request
    with that method, path and body."""
    line = read_http_line(text)
    return sent_line(line.method, line.path, None, line.body)


class _StandIns:
    """Each placeholder of a request's text as digits, and back again."""

    def __init__(self) -> None:
        self._tokens: dict[str, str] = {}

    def into(self, text: str) -> str:
        """``text`` with each placeholder written as its stand-in."""
        return PLACEHOLDER.sub(lambda m: self._stand_in(m.group(0), text), text)

    def back(self, line: str) -> str:
        """``line`` with each stand-in written as its placeholder again."""
        for digits, token in self._tokens.items():
            line = line.replace(digits, token)
        return line

    def _stand_in(self, token: str, text: str) -> str:
        number = _FIRST_STAND_IN + len(self._tokens)
        while str(number) in text:
            number += 1_000
        self._tokens[str(number)] = token
        return str(number)


def _body(body: Any, stand_ins: _StandIns) -> dict[str, Any]:
    """The client's body arguments for ``body``, read as the driver reads a
    request's body (``request_body``): its JSON or its raw content, none for
    no body."""
    if not isinstance(body, str):
        return {}
    json_body, content = request_body(body, stand_ins.into)
    if content is not None:
        return {"content": content}
    return {} if json_body is None else {"json": json_body}


_CLIENT: Any = None


def _client() -> Any:
    """A client built as the driver's is (a base address, nothing sent): its
    ``build_request`` writes the target and the body the driver's would."""
    global _CLIENT
    if _CLIENT is None:
        import httpx

        _CLIENT = httpx.Client(
            base_url="http://device",
            transport=httpx.MockTransport(lambda request: httpx.Response(200)),
            trust_env=False,
        )
    return _CLIENT


def _parsed(raw_target: str) -> Any:
    """A target as it goes on the wire, parsed as the server parses one."""
    from yarl import URL

    return URL(raw_target, encoded=True)
