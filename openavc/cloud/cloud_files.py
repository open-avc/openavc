"""
OpenAVC Cloud: THE system's way of fetching a project's files from the cloud
into a bundle laid out as an Export lays it out (``core/whole_project``), for
the two doors that bring files down: a whole backup's restore
(``cloud/whole_restore``) and a template deployed with its files
(``cloud/template_deploy``).

Each request is a signed GET below the cloud's address (``Door.send``), tried
again when the cloud does not answer before any of it arrives; a list names
each file by its path, size and SHA-256 (``Entry``, ``entries_in``), and a
path no Export holds is left out by the caller (``may_hold``). The bundle
(``Bundle``) takes each file from this system when it already holds one with
that SHA-256 and fetches every other, checking each against its size and
hash as it is written, in blocks, never whole in memory.

What goes wrong is ``FetchFailed`` with its kind (``UNREACHABLE``,
``REFUSED``, ``CHANGED``, ``UNREADABLE``), logged here with its cause; each
door answers it in its own words.
"""

from __future__ import annotations

import asyncio
import hashlib
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from openavc.cloud.whole_copy import Signer
from openavc.core import project_unit, whole_project
from openavc.utils.logger import get_logger

log = get_logger(__name__)

#: The folders a project's files sit in beside its project file, as an Export holds them.
FOLDERS = (
    project_unit.SCRIPTS_DIR, *project_unit.FILE_TREES, whole_project.DRIVERS_DIR, whole_project.PLUGINS_DIR,
)

#: Bytes read and written at a time.
BLOCK = 1024 * 1024

#: Tries for a request the cloud did not answer, before any of a file arrives.
ATTEMPTS = 3

#: What went wrong (``FetchFailed.kind``).
UNREACHABLE = "unreachable"
REFUSED = "refused"
CHANGED = "changed"
UNREADABLE = "unreadable"


class FetchFailed(Exception):
    """Files that could not be fetched, and why (one of the kinds above)."""

    def __init__(self, kind: str) -> None:
        super().__init__(kind)
        self.kind = kind


@dataclass(frozen=True)
class Entry:
    """One file a list names."""

    path: str
    size: int
    sha256: str


def may_hold(path: str) -> bool:
    """Whether a project may hold a file at ``path``: its project file, or a
    file in one of the folders an Export carries, written plainly (no empty,
    ``.`` or ``..`` part, no backslash or drive)."""
    if path == whole_project.PROJECT_FILE:
        return True
    parts = path.split("/")
    return (
        len(parts) >= 2 and parts[0] in FOLDERS and "\\" not in path and ":" not in path
        and all(part not in ("", ".", "..") for part in parts)
    )


def entries_in(answer: Any) -> list[Entry]:
    """Every file a door's answer lists (its ``files``); ``FetchFailed``
    (UNREADABLE) for an answer that is not a list of files."""
    try:
        return [Entry(str(f["path"]), int(f["size"]), str(f["sha256"])) for f in answer["files"]]
    except (KeyError, TypeError, ValueError) as e:
        raise FetchFailed(UNREADABLE) from e


@dataclass(frozen=True)
class Door:
    """The cloud reached as this system (``client``, signed by ``signer``),
    and the words its fetches are logged under (``doing``)."""

    client: httpx.AsyncClient
    signer: Signer
    doing: str

    async def send(self, path: str, *, stream: bool = False) -> httpx.Response:
        """A signed GET of ``path`` below the cloud's address, tried again
        when the cloud does not answer; the response, open when ``stream``.
        ``FetchFailed`` for one that never comes (UNREACHABLE) or is not 200
        (REFUSED)."""
        from openavc.api.ai_proxy import SystemSignature

        request = self.client.build_request("GET", self.signer.url(path))
        auth = SystemSignature(self.signer.system_id, self.signer.key)
        for attempt in range(1, ATTEMPTS + 1):
            try:
                response = await self.client.send(request, auth=auth, stream=stream)
                break
            except httpx.TransportError as e:
                if attempt == ATTEMPTS:
                    log.warning(f"{self.doing}: no answer from the cloud for {path}: {e!r}")
                    raise FetchFailed(UNREACHABLE) from e
                await asyncio.sleep(attempt)
        if response.status_code != 200:
            await response.aclose()
            log.warning(f"{self.doing}: the cloud answered {response.status_code} for {path}")
            raise FetchFailed(REFUSED)
        return response

    async def json_at(self, path: str) -> Any:
        """The JSON the cloud answers at ``path``; ``FetchFailed`` as
        ``send``, and UNREADABLE for an answer that is not JSON."""
        response = await self.send(path)
        try:
            return response.json()
        except ValueError as e:
            raise FetchFailed(UNREADABLE) from e


class Bundle:
    """The bundle at ``path`` a door's files are written into, a file at a
    time: each fetched through ``door`` from ``files_path``/<sha256>."""

    def __init__(self, path: Path, door: Door, files_path: str) -> None:
        self._path = path
        self._door = door
        self._files_path = files_path

    async def write(self, entries: list[Entry], held: dict[str, Any], *, first: dict[str, bytes] | None = None) -> None:
        """Each of ``entries`` into the bundle: from ``held`` (this system's
        files by SHA-256) when it is there, fetched otherwise; ``first`` are
        members written before them, by path (a pushed project's file)."""
        zf = await asyncio.to_thread(zipfile.ZipFile, self._path, "w", zipfile.ZIP_STORED, True)
        try:
            for name, data in (first or {}).items():
                await asyncio.to_thread(zf.writestr, name, data)
            for entry in entries:
                mine = held.get(entry.sha256)
                if mine is not None:
                    await asyncio.to_thread(mine.member.write_into, zf, entry.path)
                else:
                    await self._fetch_into(zf, entry)
        finally:
            await asyncio.to_thread(zf.close)

    async def _fetch_into(self, zf: zipfile.ZipFile, entry: Entry) -> None:
        response = await self._door.send(f"{self._files_path}/{entry.sha256}", stream=True)
        digest, count = hashlib.sha256(), 0
        info = zipfile.ZipInfo(entry.path)
        try:
            out = await asyncio.to_thread(zf.open, info, "w", force_zip64=entry.size >= 2**31)
            try:
                async for block in response.aiter_bytes(BLOCK):
                    digest.update(block)
                    count += len(block)
                    if count > entry.size:
                        break
                    await asyncio.to_thread(out.write, block)
            finally:
                await asyncio.to_thread(out.close)
        except httpx.TransportError as e:
            log.warning(f"{self._door.doing}: {entry.path!r} stopped arriving before its end: {e!r}")
            raise FetchFailed(UNREACHABLE) from e
        finally:
            await response.aclose()
        if (count, digest.hexdigest()) != (entry.size, entry.sha256):
            log.warning(f"{self._door.doing}: {entry.path!r} arrived as {count} bytes that are not the file named")
            raise FetchFailed(CHANGED)
