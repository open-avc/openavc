"""THE way the panel's own files are served (``web/panel``, at /panel).

A panel page asks for its code on every load: ``panel.js``, two style sheets
and some fifty modules. Each one was revalidated (``no-cache``), so even a
load whose files were all cached made a round trip per file, and through
Remote Access a round trip is what a load costs.

So the page names its code under a path that carries the stamp of the files
this server serves (``core/panel_code``): ``v/<stamp>/panel.js``, and the
modules and style sheets beside it, which ask for each other by relative
paths. A path whose stamp is this server's is kept by the browser for good
(``immutable``): a change to any file changes the stamp, and with it every
path the page names. The page itself is still revalidated on every load
(``main.revalidate_header``), so it always names the code served now, and a
load whose files are cached asks for the page alone.

The paths stay relative, so a page reached through Remote Access
(``/tunnel/<id>/panel/``) asks for them under that prefix. The plain paths
(``/panel/panel.js``) are still served, revalidated, for anything that names
them. So is a stamped path whose stamp is not this server's (a page loaded
before an update, until it loads itself again): it gets the files this
server has, and is never kept for good, so a rollback to the code that stamp
named never finds a newer file stored under it.
"""

from __future__ import annotations

import hashlib
import os
import re

import anyio
from starlette.datastructures import Headers
from starlette.requests import Request
from starlette.responses import HTMLResponse, Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

from openavc.api.host_policy import EndpointPolicy, PolicyMount
from openavc.core.host_policy import HostCategory
from openavc.core.panel_code import panel_code

#: The folder segment a stamped path starts with: ``v/<stamp>/<file>``.
STAMPED = "v"

#: What a stamped file is sent with while its stamp is this server's.
KEPT_FOR_GOOD = "public, max-age=31536000, immutable"

#: What every other panel response is sent with: revalidated before reuse.
REVALIDATED = "no-cache"

# A reference the page makes to its own code: an href or src naming a .js or
# .css file by a relative path (never an address, an absolute path or one
# that climbs out of the folder).
_OWN_CODE = re.compile(r'(\b(?:href|src)=")([A-Za-z0-9_][A-Za-z0-9_./-]*\.(?:js|css))(")')


def page_naming(stamp: str, page: str) -> str:
    """``page`` with each reference to its own code under ``v/<stamp>/``; as
    it is when there is no stamp."""
    if not stamp:
        return page
    return _OWN_CODE.sub(lambda m: f"{m.group(1)}{STAMPED}/{stamp}/{m.group(2)}{m.group(3)}", page)


def stamped(path: str) -> tuple[str, str] | None:
    """``(stamp, file)`` for a path under ``v/<stamp>/``, else None. ``path``
    is as StaticFiles hands it, with this machine's separators."""
    parts = path.replace(os.sep, "/").split("/")
    if len(parts) < 3:
        return None
    head, stamp, *file = parts
    if head != STAMPED:
        return None
    return (stamp, os.path.join(*file)) if stamp else None


#: How long the stamp a stamped file is held to may have been worked out
#: before it: a page asks for all its code files at once.
STAMP_REUSE_SECONDS = 1.0


def cache_for(stamp: str, status_code: int) -> str:
    """The Cache-Control a stamped file goes out with: kept for good only
    when its stamp is this server's and the file is there."""
    if stamp != panel_code(reuse_for=STAMP_REUSE_SECONDS):
        return REVALIDATED
    return KEPT_FOR_GOOD if status_code in (200, 304) else REVALIDATED


def names_the_page(path: str, scope: Scope) -> bool:
    """Whether the request is for the page: /panel/ or /panel/index.html
    (/panel alone is sent on to /panel/ by StaticFiles)."""
    if path == "index.html":
        return True
    return path == "." and scope["path"].endswith("/")


class PanelFiles(StaticFiles):
    """The panel's folder, served with its page naming its code under the
    stamp (:func:`page_naming`) and a stamped file kept for good while its
    stamp is this server's."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        named = stamped(path)
        if named is not None:
            return await self._stamped_file(*named, scope)
        if names_the_page(path, scope):
            return await self._page(path, scope)
        return await super().get_response(path, scope)

    async def _stamped_file(self, stamp: str, file: str, scope: Scope) -> Response:
        response = await super().get_response(file, scope)
        response.headers["Cache-Control"] = cache_for(stamp, response.status_code)
        return response

    async def _page(self, path: str, scope: Scope) -> Response:
        full_path, stat_result = await anyio.to_thread.run_sync(self.lookup_path, "index.html")
        if stat_result is None:
            return await super().get_response(path, scope)
        text = await anyio.to_thread.run_sync(_read_text, full_path)
        body = page_naming(panel_code(), text)
        etag = '"' + hashlib.sha256(body.encode()).hexdigest()[:20] + '"'
        if_none_match = Headers(scope=scope).get("if-none-match", "")
        if etag in [tag.strip().removeprefix("W/") for tag in if_none_match.split(",")]:
            return Response(status_code=304, headers={"ETag": etag})
        return HTMLResponse(body, headers={"ETag": etag})


def panel_mount(directory) -> PolicyMount:
    """The /panel mount: the panel's files (:class:`PanelFiles`) behind the
    host rule for each request. The page is the panel's, or the Programmer's
    when it is opened to edit or preview (``?edit=1``, ``?preview=1``);
    every other file is one the page renders with."""
    files = PanelFiles(directory=str(directory), html=True)

    def category(scope: Scope) -> HostCategory:
        if files.get_path(scope) not in (".", "index.html"):
            return HostCategory.RENDER
        query = Request(scope).query_params
        if "1" in (query.get("edit"), query.get("preview")):
            return HostCategory.PROGRAMMER
        return HostCategory.PANEL

    return PolicyMount("/panel", files, EndpointPolicy(category), name="panel")


def _read_text(path: str) -> str:
    with open(path, encoding="utf-8") as page:
        return page.read()
