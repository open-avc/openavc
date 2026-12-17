"""A local server's answer, as the tunnel's data socket sends it to the cloud.

An answer's headers travel as one map, which holds one ``Set-Cookie``: a page
that sets two cookies at once would reach the browser with one of them. Each
``Set-Cookie`` therefore also goes on its own in the message's ``set_cookies``,
which the cloud passes on in place of the map's.
"""

import base64

import httpx

from openavc.cloud.protocol import build_http_response, build_http_response_start


def whole(request_id: str, response: httpx.Response, headers: dict) -> dict:
    """A buffered answer, its body already read, with ``headers`` as sent."""
    body = base64.b64encode(response.content).decode()
    return _with_cookies(build_http_response(request_id, response.status_code, headers, body), response)


def start(request_id: str, response: httpx.Response, headers: dict) -> dict:
    """A streamed answer's status and headers, ``headers`` as sent."""
    return _with_cookies(build_http_response_start(request_id, response.status_code, headers), response)


def _with_cookies(msg: dict, response: httpx.Response) -> dict:
    cookies = httpx.Headers(response.headers).get_list("set-cookie")
    if cookies:
        msg["set_cookies"] = cookies
    return msg
