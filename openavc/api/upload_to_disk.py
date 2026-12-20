"""THE way a door receives a file too large to hold: the request's multipart
body streamed into a folder the door names, on the data disk.

Starlette's own form parser keeps a file in memory up to 1 MB and then in the
system's temporary folder, which some Linux systems hold in memory (Debian 13,
and so the Raspberry Pi image built on it, and the service's private
temporary folder with it). A door that takes a whole project's images and
sound uses :func:`receive` instead: the size the request declares is held to
what the door takes and to the disk's free space before the first byte is
read, the bytes are counted as they arrive, and the file is written straight
into the door's folder, off the event loop, a block at a time. What arrived is
the door's to remove (:meth:`Received.remove`) once it has read it; a file
left behind by a server that stopped mid-upload is removed by the next
upload into the same folder, a day later (:func:`remove_left_behind`, which a
door that sends a large file from a folder of its own asks too).

Its doors: the Project Library's import, and its exports' folder
(``api/routes/project.py``).
"""

from __future__ import annotations

import asyncio
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from python_multipart.exceptions import FormParserError
from python_multipart.multipart import create_form_parser
from starlette.requests import Request
from starlette.responses import FileResponse

from openavc.drivers.command_files import describe_size
from openavc.utils.logger import get_logger

log = get_logger(__name__)

#: Free space an upload leaves on the disk.
FREE_SPACE_MARGIN = 64 * 1024 * 1024

#: The most bytes gathered before they are written out.
_BLOCK = 1024 * 1024

#: The most a text field of the form may hold.
_FIELD_MAX = 64 * 1024

#: A file this old in an upload folder was left by a server that stopped.
_LEFT_BEHIND_SECONDS = 24 * 60 * 60


class UploadRefused(Exception):
    """An upload the door will not take, with the sentence for the person and
    the HTTP status it means."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


@dataclass
class Received:
    """What arrived: the file in ``file_field`` written to ``path``, the name
    it was sent with, and the form's text fields."""

    path: Path
    filename: str
    fields: dict[str, str] = field(default_factory=dict)

    def remove(self) -> None:
        """The file removed, and its folder with it when nothing else waits there."""
        remove_sent(self.path)


def remove_sent(path: Path) -> None:
    """A file that has passed through its folder (an upload read, a download
    sent) removed, and the folder with it when nothing else waits there. One
    that cannot be removed now (held open on Windows) is logged and left for
    the next start (``project_library.clear_passing_folders``): what it
    passed through has already worked."""
    try:
        path.unlink(missing_ok=True)
    except OSError as e:
        log.warning("Could not remove %s after it was used: %s", path.name, e)
        return
    _remove_if_empty(path.parent)


class SentFileResponse(FileResponse):
    """A file sent once and removed after, whether the download finished or
    the browser went away part way."""

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            remove_sent(Path(self.path))


@dataclass(frozen=True)
class UploadRules:
    """What a door takes: the form field its file arrives in, the most bytes
    it takes and the sentence for a larger one (of its size), and the
    sentence for a request with no file in that field."""

    file_field: str
    most_bytes: int
    too_large: Callable[[int], str]
    no_file: str


async def receive(request: Request, folder: Path, rules: UploadRules) -> Received:
    """The multipart upload of ``request``, the file in ``rules.file_field``
    written into ``folder``. Refused (:class:`UploadRefused`) before anything
    is read when it declares more than ``rules.most_bytes`` (413) or more
    than the disk has room for (507), and as soon as more than that arrives;
    422 when it holds no file in that field. A disk that fills part way
    raises its ``OSError``; nothing of a refused or failed upload is left in
    ``folder``."""
    remove_left_behind(folder)
    folder.mkdir(parents=True, exist_ok=True)
    files: list = []
    fields: dict[str, str] = {}
    try:
        _refuse_by_declared_size(request, folder, rules)
        parser = _form_parser(request, folder, files, fields, rules)
        await _feed(request, parser, rules)
        await asyncio.to_thread(_on_disk, files)
        return _the_file(files, fields, rules)
    except BaseException:
        _discard(files)
        _remove_if_empty(folder)
        raise


def _refuse_by_declared_size(request: Request, folder: Path, rules: UploadRules) -> None:
    """The size the request declares, held to what the door takes and to
    the disk's free space before a byte is read."""
    value = request.headers.get("content-length", "")
    if not value.isdigit():
        return
    declared = int(value)
    if declared > rules.most_bytes:
        raise UploadRefused(413, rules.too_large(declared))
    _check_room(folder, declared)


def _form_parser(request: Request, folder: Path, files: list, fields: dict[str, str], rules: UploadRules):
    """A multipart parser that writes each file part into ``folder`` from
    its first byte (into ``files``) and keeps each text field (into
    ``fields``, each at most ``_FIELD_MAX``)."""

    def on_field(f) -> None:
        if f.field_name:
            fields[f.field_name.decode("utf-8", "replace")] = (f.value or b"").decode("utf-8", "replace")

    try:
        return create_form_parser(
            request.headers, on_field, files.append,
            config={
                "UPLOAD_DIR": str(folder),
                "UPLOAD_DELETE_TMP": False,
                "MAX_MEMORY_FILE_SIZE": 0,
                "MAX_FIELD_SIZE": _FIELD_MAX,
            },
        )
    except ValueError:
        raise UploadRefused(422, rules.no_file) from None


async def _feed(request: Request, parser, rules: UploadRules) -> None:
    """The body into ``parser`` a block at a time, the writes off the event
    loop, refused once more than ``rules.most_bytes`` has arrived."""
    received = 0
    block = bytearray()
    try:
        async for chunk in request.stream():
            received += len(chunk)
            if received > rules.most_bytes:
                raise UploadRefused(413, rules.too_large(received))
            block += chunk
            if len(block) >= _BLOCK:
                await asyncio.to_thread(parser.write, bytes(block))
                block.clear()
        if block:
            await asyncio.to_thread(parser.write, bytes(block))
        await asyncio.to_thread(parser.finalize)
    except FormParserError:
        raise UploadRefused(400, "The upload could not be read. Choose the file and send it again.") from None


def _on_disk(files: list) -> None:
    """Every file part flushed to its file on disk and closed (an empty one
    is still in memory until it is flushed)."""
    for f in files:
        if f.in_memory:
            f.flush_to_disk()
        f.close()


def _the_file(files: list, fields: dict[str, str], rules: UploadRules) -> Received:
    """The one file in ``rules.file_field``; every other file part removed."""
    wanted = None
    for f in files:
        if wanted is None and f.field_name == rules.file_field.encode():
            wanted = f
        else:
            _path_of(f).unlink(missing_ok=True)
    if wanted is None:
        raise UploadRefused(422, rules.no_file)
    name = (wanted.file_name or b"").decode("utf-8", "replace")
    return Received(_path_of(wanted), name, fields)


def _discard(files: list) -> None:
    for f in files:
        try:
            f.close()
        except Exception:  # noqa: BLE001 - removing it is what matters
            pass
        if f.actual_file_name:
            _path_of(f).unlink(missing_ok=True)


def _path_of(f) -> Path:
    name = f.actual_file_name
    return Path(name.decode() if isinstance(name, bytes) else name)


def _check_room(folder: Path, size: int) -> None:
    try:
        free = shutil.disk_usage(folder).free
    except OSError:
        return
    if size + FREE_SPACE_MARGIN > free:
        raise UploadRefused(
            507,
            f"The OpenAVC server doesn't have room for this file: it is {describe_size(size)} "
            f"and {describe_size(free)} is free. Free up disk space and try again.",
        )


def _remove_if_empty(folder: Path) -> None:
    try:
        folder.rmdir()
    except OSError:  # another upload waits there, or it is gone already
        pass


def remove_left_behind(folder: Path) -> None:
    """Each file in ``folder`` older than a day, left by a server that
    stopped while it passed through (an upload, a download), removed."""
    if not folder.is_dir():
        return
    cutoff = time.time() - _LEFT_BEHIND_SECONDS
    for leftover in folder.iterdir():
        try:
            if leftover.is_file() and leftover.stat().st_mtime < cutoff:
                leftover.unlink()
        except OSError:
            continue
