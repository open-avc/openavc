"""Serving author-supplied static files, and the one set of guards that does it.

Two surfaces hand the browser files somebody else wrote: a plugin's ``panel/``
directory and a project's ``ui/`` tree (custom controls). Both are reachable
without a credential, because a wall panel has none to present, so both need
the same four guards -- resolve inside the base directory, refuse a symlink,
refuse anything that isn't a regular file, and hand back a content type this
module recognises or ``application/octet-stream`` when it doesn't.

The octet-stream default is the load-bearing one: a type we don't list is a
file the browser must download rather than run, which is why ``.py`` and
``.sh`` are deliberately absent from the table below.

One copy on purpose. The guards used to live inside the plugin route; a second
hand-written copy for ``ui/`` is exactly the drift that ends with one surface
quietly missing the symlink check.

**A refusal that lands in an iframe has to be readable.** Both callers are the
``src`` of a frame on a panel, so the error body is not an API response nobody
sees -- it is the rectangle in the middle of somebody's wall. A JSON
``{"detail": ...}`` gets rendered as the frame's document, complete with
Chrome's Pretty-print checkbox, at whoever is standing in the room. When the
request is for a page (a type this module serves as ``text/html``), a miss or a
refusal answers with a small plain document instead. The status code is
unchanged -- the panel checks it and draws its own message over the frame.

**A project's ``ui/`` file says itself that it is boxed.** A custom control
runs in a frame the panel sandboxes, which is what keeps it to its grant. That
holds only while the panel's frame is what opens the file. Opened any other
way at this server's own address (a tab, a pop-up, a frame somebody else's
page was allowed to keep its own address in and then sent here) it would run
as this server's own page, with the panel's reach and, inside the Programmer,
its sign-in. So every answer from the ``ui/`` tree carries ``BOXED``
(``serve_boxed_file``): the browser then gives the document no address of its
own wherever it is opened, as the panel's frame already did. A plugin's
``panel/`` files do not carry it: a plugin is code the installer trusted, and
one may declare that its page keeps this server's address.
"""

from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from starlette.staticfiles import NotModifiedResponse

from openavc.utils.paths import passes_through_link

#: Extension -> content type for files the panel fetches from a plugin or a
#: project's ``ui/`` tree. Anything absent is served as
#: ``application/octet-stream`` so a browser never executes something we did
#: not mean it to.
STATIC_CONTENT_TYPES = {
    ".html": "text/html",
    ".htm": "text/html",
    ".js": "application/javascript",
    ".mjs": "application/javascript",
    ".css": "text/css",
    ".json": "application/json",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".csv": "text/csv",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".ttf": "font/ttf",
    ".otf": "font/otf",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".m4a": "audio/mp4",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".m3u8": "application/vnd.apple.mpegurl",
    ".ts": "video/mp2t",
    ".m4s": "video/iso.segment",
    ".mpd": "application/dash+xml",
    ".vtt": "text/vtt",
}


def content_type_for(path: Path) -> str:
    """The content type this module will serve ``path`` as."""
    return STATIC_CONTENT_TYPES.get(path.suffix.lower(), "application/octet-stream")


#: The body a page-shaped request gets instead of JSON. No theme variables and
#: no colours of its own beyond a grey that reads on either background -- it
#: cannot see the panel's theme (the frame has an opaque origin) and a white
#: card in a dark room is worse than a quiet one.
_FAULT_DOCUMENT = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{title}</title><style>
html,body{{height:100%;margin:0;background:transparent}}
body{{display:flex;align-items:center;justify-content:center;padding:8px;
text-align:center;font:500 13px/1.4 system-ui,-apple-system,sans-serif;color:#8a8a8a}}
</style></head><body><p>{message}</p></body></html>
"""


def _is_page_request(path: Path) -> bool:
    """Would this request's answer be rendered as a document?

    Keyed off the same table that decides the content type, so a type served as
    HTML gets an HTML refusal and everything else keeps the JSON one.
    """
    return content_type_for(path) == "text/html"


#: What a boxed answer carries: the document runs its scripts and is from no
#: address at all, wherever a browser opens it. The same permissions the
#: panel's frame gives a custom control, so inside that frame nothing changes.
BOXED = {"Content-Security-Policy": "sandbox allow-scripts"}


def _fault_document(status_code: int, title: str, message: str) -> HTMLResponse:
    return HTMLResponse(
        _FAULT_DOCUMENT.format(title=title, message=message),
        status_code=status_code,
        # Never cached: the fix for this is putting the file back, and the
        # panel has to see that on the next render.
        headers={"Cache-Control": "no-store"},
    )


def _boxed(response: FileResponse) -> None:
    """Mark a file's answer boxed, and name it apart from the same file sent
    unboxed: a copy a browser kept from before the mark existed carries the
    file's plain ETag, so asking after it gets the file again, with the mark,
    never a 304 that would leave the unmarked copy in use."""
    response.headers.update(BOXED)
    etag = response.headers.get("etag")
    if etag:
        response.headers["etag"] = f'{etag.rstrip(chr(34))}-boxed"'


def _unchanged_since_last_fetch(response_headers, request_headers) -> bool:
    """Whether the caller already holds this exact file.

    ``FileResponse`` sends an ETag and a Last-Modified but never acts on the
    conditional request that comes back -- Starlette keeps that logic in
    ``StaticFiles``, which these routes do not use because the guards above are
    theirs. So the comparison is done here, matching what ``StaticFiles`` does
    so the two cannot disagree about what a weak tag means.

    A caller that sent an ETag gets an answer about that ETag and nothing else
    (RFC 7232 section 6: when both arrive, ignore the date). The date alone is
    too coarse to be a second opinion here: ``Last-Modified`` is whole seconds
    while the ETag is derived from a float mtime, so a control saved twice
    inside one second changes the tag and not the date -- and honouring the
    date anyway answered 304 to every later conditional request, leaving that
    viewer on the previous file for good. Which is the exact opposite of what
    the revalidate header above this exists to buy.
    """
    from email.utils import parsedate

    if_none_match = request_headers.get("if-none-match")
    if if_none_match:
        etag = response_headers.get("etag")
        return bool(etag) and etag in [
            tag.strip().removeprefix("W/") for tag in if_none_match.split(",")
        ]
    since = parsedate(request_headers.get("if-modified-since") or "")
    modified = parsedate(response_headers.get("last-modified") or "")
    return since is not None and modified is not None and since >= modified


def _refused(resolved: Path, status_code: int, title: str, message: str):
    """Refuse a request for ``resolved``: a small HTML document for a page,
    because that request is an iframe ``src`` and the body is what the room
    sees, and a JSON error for anything else."""
    if _is_page_request(resolved):
        return _fault_document(status_code, title, message)
    raise HTTPException(status_code=status_code, detail=title)


def _escapes(base_dir: Path, file_path: str, resolved: Path) -> bool:
    """Path traversal and symlink escape."""
    try:
        resolved.relative_to(base_dir.resolve())
    except ValueError:
        return True
    return passes_through_link(base_dir, file_path)


def _file_or_refusal(base_dir: Path, file_path: str):
    """``(path, None)`` for a file under ``base_dir`` that may be served, or
    ``(None, answer)`` with the refusal for one that may not."""
    resolved = (base_dir / file_path).resolve()
    if _escapes(base_dir, file_path, resolved):
        return None, _refused(resolved, 403, "Access denied", "This page cannot be opened.")
    if not resolved.is_file():
        return None, _refused(resolved, 404, "File not found", "This file is not in the project.")
    return resolved, None


def _file_response(resolved: Path, no_cache: bool) -> FileResponse:
    # The stat is handed in rather than left to the send phase, because that is
    # what puts the ETag on the response object while we can still read it --
    # without it the 304 comparison has nothing to compare.
    return FileResponse(
        resolved,
        media_type=content_type_for(resolved),
        headers={"Cache-Control": "no-cache"} if no_cache else None,
        stat_result=resolved.stat(),
    )


def _or_unchanged(response: FileResponse, request: Request | None, keep: dict | None = None):
    """``response``, or a 304 when the caller already holds this exact file.

    "Ask every time" is only affordable if the answer can be "you already have
    it". A panel's assets include a 385 KB media library, and a tunnelled
    viewer pays for every byte twice -- once across the internet and once
    through the relay -- so a re-download on each page load is not a rounding
    error. ``keep`` is what a 304 has to say again for itself: it carries only
    the caching headers of the answer it stands for.
    """
    if request is None or not _unchanged_since_last_fetch(response.headers, request.headers):
        return response
    unchanged = NotModifiedResponse(response.headers)
    unchanged.headers.update(keep or {})
    return unchanged


def serve_static_file(
    base_dir: Path,
    file_path: str,
    *,
    no_cache: bool = False,
    request: Request | None = None,
):
    """Serve ``file_path`` from under ``base_dir``, or refuse with 403/404.

    ``no_cache`` adds a revalidate header -- used for the project's ``ui/``
    tree, where somebody is editing the file and expects a save to show up on
    the panel rather than a cached copy from ten minutes ago, and for a
    plugin's ``panel/`` tree, where updating the plugin rewrites those files
    under panels that are already open. Both are code a panel runs, both are
    replaced in place under a stable URL, and neither carries a version in its
    name -- so without this a browser applies heuristic freshness (a fraction
    of the file's age, which for a file shipped months ago is a long time) and
    never asks again. The header costs a conditional request, not a download:
    ``FileResponse`` already sends an ETag, so an unchanged file answers 304.
    Only on the no_cache paths: everything else is still allowed to sit in the
    browser cache untouched.

    A refusal for a page comes back as a small HTML document rather than a JSON
    error, because this is an iframe ``src`` and the body is what the room sees.
    """
    resolved, refusal = _file_or_refusal(base_dir, file_path)
    if resolved is None:
        return refusal
    response = _file_response(resolved, no_cache)
    return _or_unchanged(response, request) if no_cache else response


def serve_boxed_file(base_dir: Path, file_path: str, request: Request | None = None):
    """Serve ``file_path`` as ``serve_static_file`` does with ``no_cache``, as
    a document from no address of its own (``BOXED``, the module docstring
    says why): the project's ``ui/`` tree."""
    resolved, refusal = _file_or_refusal(base_dir, file_path)
    if resolved is None:
        return refusal
    response = _file_response(resolved, no_cache=True)
    _boxed(response)
    return _or_unchanged(response, request, keep=BOXED)
