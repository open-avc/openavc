"""
OpenAVC Cloud: THE system's half of a whole cloud backup.

A backup the cloud asks for with ``include_files`` (get_project) holds the
whole project, exactly as an Export does (``core/whole_project.members``): the
project file, its scripts, images and audio, custom controls, themes, and the
drivers and plugins it uses. Its sealed logins go beside the list, as they
went beside the project before. The switch that leaves the files out is the
system's own setting (``files_included``: Include project files in cloud
backups, ``cloud.backup_files`` in the system config, on unless someone turns
it off), read at each backup; switched off, the backup is the project file
alone, as every backup was before.

A whole copy, in order:

1. ``take``: the project file, its scripts and its revision read together
   under the project lock (``read_saved_project(with_scripts=True)``), then
   each file's size and SHA-256, in a worker thread. ``_Hashes`` keeps each
   file's hash while its size and modification time stay the same, so a daily
   copy of an unchanged project reads none of its files again.
2. The list goes to the cloud's backup door (``POST <cloud>/api/v1/backups/
   system/copies``, signed as this system), which answers with the copy's id,
   whether the list matches a copy it already holds (then nothing is sent),
   and the files it lacks, each named by its SHA-256.
3. ``take`` returns what the answer to get_project says of the copy: its id
   and how many files and bytes go up now, which ``answer`` sends as
   project_data's ``copy``. ``asked`` reads what a get_project asks.
4. The files go up in the background, one at a time, at most ``PACE`` bytes a
   second (2 Mbit/s), so control traffic and Remote Access are not slowed:
   ``PUT .../copies/<id>/files/<sha256>``, each read from disk in blocks as it
   is sent and signed from its hash, so no file is ever held whole. A file
   that changed since the list was made does not match its hash, and the
   cloud refuses it (409): the copy goes without it and the next one takes
   it. Then ``POST .../copies/<id>/done``.

One copy uploads at a time: a new ``take`` stops the upload before it (what
that one sent counts for the new copy, which names the same files), and a stop
of the agent stops it too (``stop``). A failure that is not the file's own
(the cloud unreachable, a refusal) ends the upload; the cloud finishes the
copy on its next pass from the files it already holds.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, AsyncIterator, Awaitable, Callable

import httpx

from openavc.cloud.protocol import PROJECT_DATA, build_project_data_payload
from openavc.core import whole_project
from openavc.system_config import DRIVER_REPO_DIR, PLUGIN_REPO_DIR, get_system_config
from openavc.utils.logger import get_logger

log = get_logger(__name__)

#: The system config setting that leaves project files out of cloud backups.
SETTING = ("cloud", "backup_files")

#: The most bytes a second a whole copy's upload sends: 2 Mbit/s.
PACE = 250_000
#: Bytes read from disk and sent at a time.
BLOCK = 64 * 1024
#: Tries per file when the connection fails, and the wait before each again.
ATTEMPTS = 3
RETRY_WAIT = 10.0

#: Where the cloud's backup door is, below its address.
DOOR = "/api/v1/backups/system/copies"

#: The start of a failure's sentence, which the cloud reads to word it on the
#: Project Backups card.
DOOR_UNREACHABLE = "backup_door_unreachable"
DOOR_REFUSED = "backup_door_refused"
UNREADABLE = f"{DOOR_REFUSED}: the cloud's answer could not be read"


def files_included() -> bool:
    """Whether this system's cloud backups include its project files (its
    Include project files in cloud backups setting)."""
    return get_system_config().get(*SETTING, True) is not False


@dataclass(frozen=True)
class Asked:
    """What a get_project asks of the files: ``files``, whether the backup
    asked for them and this system can send them; ``whole``, whether it
    sends them now (its backups include them)."""

    files: bool
    whole: bool

    @property
    def read_options(self) -> dict[str, Any]:
        """What the project read takes: the scripts too, for a whole copy."""
        return {"with_scripts": True} if self.whole else {}

    @property
    def said(self) -> dict[str, Any]:
        """What a project-file answer adds: that this system leaves files out."""
        return {"files_switched_off": True} if self.files and not self.whole else {}


def asked(payload: dict[str, Any], copies: WholeCopies | None) -> Asked:
    """What get_project's ``payload`` asks of the files, on a system whose
    whole copies are ``copies`` (None: it answers the project file alone)."""
    files = bool(payload.get("include_files")) and copies is not None
    return Asked(files, files and files_included())


class CopyFailed(Exception):
    """The list of files did not reach the cloud, or the cloud refused it;
    the message is the answer's error, its reason first."""


@dataclass(frozen=True)
class Listed:
    """One file of a whole copy as its list names it, and where its bytes are."""

    member: whole_project.Member
    size: int
    sha256: str

    @property
    def path(self) -> str:
        return self.member.path

    def entry(self) -> dict[str, Any]:
        return {"path": self.path, "size": self.size, "sha256": self.sha256}


class _Hashes:
    """Each file's SHA-256, kept while its size and modification time stay."""

    def __init__(self) -> None:
        self._known: dict[Path, tuple[int, int, str]] = {}

    def listed(self, member: whole_project.Member) -> Listed:
        source = member.source
        if isinstance(source, bytes):
            return Listed(member, len(source), member.sha256())
        stat = source.stat()
        known = self._known.get(source)
        if known is not None and known[:2] == (stat.st_size, stat.st_mtime_ns):
            return Listed(member, stat.st_size, known[2])
        digest = member.sha256()
        self._known[source] = (stat.st_size, stat.st_mtime_ns, digest)
        return Listed(member, stat.st_size, digest)


@dataclass(frozen=True)
class Signer:
    """This system's pairing, as a whole copy's requests are signed with it:
    the cloud's HTTP address, the system id and its key."""

    api_url: str
    system_id: str
    key: bytes

    def url(self, path: str) -> str:
        """The address of ``path`` below the cloud's address."""
        return self.api_url + path

    def headers(self, method: str, url: str, body_sha256: str) -> dict[str, str]:
        """The four signature headers for a request to ``url`` whose body
        hashes to ``body_sha256`` (``crypto.sign_system_request_digest``),
        the path signed as the cloud reads it."""
        from datetime import datetime, timezone

        from openavc.cloud.crypto import sign_system_request_digest, sign_system_request_target_digest

        timestamp = datetime.now(timezone.utc).isoformat()
        return {
            "X-System-ID": self.system_id,
            "X-Timestamp": timestamp,
            "X-Signature": sign_system_request_digest(self.key, self.system_id, timestamp, body_sha256),
            "X-Request-Signature": sign_system_request_target_digest(
                self.key, self.system_id, timestamp, method, httpx.URL(url).path, "", body_sha256,
            ),
        }


def held_signer() -> Signer | None:
    """The pairing this system holds, or None (``cloud/config.held_pairing``)."""
    from openavc.cloud.address import api_url
    from openavc.cloud.config import held_pairing

    held = held_pairing()
    if held is None or not api_url(held.endpoint):
        return None
    return Signer(api_url(held.endpoint).rstrip("/"), held.system_id, held.key_bytes)


def _client_for(signer: Signer) -> httpx.AsyncClient:
    from openavc.utils.outbound import internet_client

    return internet_client(timeout=httpx.Timeout(60.0, connect=10.0))


@dataclass(frozen=True)
class Links:
    """How a whole copy reaches the cloud: the pairing it is signed with, the
    client it goes through, its pace and the wait before a file is tried again."""

    signer: Callable[[], Signer | None] = held_signer
    client: Callable[[Signer], httpx.AsyncClient] = _client_for
    pace: int = PACE
    retry_wait: float = RETRY_WAIT


@dataclass(frozen=True)
class Repos:
    """Where the drivers and plugins a project uses are installed."""

    drivers: Path = DRIVER_REPO_DIR
    plugins: Path = PLUGIN_REPO_DIR


async def paced(
    source: Path | bytes,
    *,
    pace: int = PACE,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
) -> AsyncIterator[bytes]:
    """``source``'s bytes in blocks, never faster than ``pace`` bytes a
    second; a file is read from disk a block at a time."""
    started, sent = clock(), 0
    async for block in _blocks(source):
        yield block
        sent += len(block)
        ahead = sent / pace - (clock() - started)
        if ahead > 0:
            await sleep(ahead)


async def _blocks(source: Path | bytes) -> AsyncIterator[bytes]:
    if isinstance(source, bytes):
        for start in range(0, len(source), BLOCK):
            yield source[start:start + BLOCK]
        return
    f = await asyncio.to_thread(source.open, "rb")
    try:
        while block := await asyncio.to_thread(f.read, BLOCK):
            yield block
    finally:
        await asyncio.to_thread(f.close)


class WholeCopies:
    """Whole cloud backups of the running project: the list, the door, and
    one paced upload at a time."""

    def __init__(
        self, project_dir: Callable[[], Path], *, links: Links | None = None, repos: Repos | None = None,
    ) -> None:
        self._project_dir = project_dir
        self._links = links or Links()
        self._repos = repos or Repos()
        self._hashes = _Hashes()
        self._upload: asyncio.Task | None = None

    @property
    def uploading(self) -> bool:
        return self._upload is not None and not self._upload.done()

    async def answer(
        self, send: Callable[[str, dict[str, Any]], Awaitable[Any]], request_id: str, read: Any,
        logins: dict[str, Any],
    ) -> None:
        """Answer a backup (``send`` it project_data) with the whole copy the
        cloud's door named in the project's place; its files go up after the
        answer. A copy not taken answers with its reason as the error."""
        try:
            copy = await self.take(request_id, read, logins)
        except CopyFailed as e:
            log.warning(f"Cloud backup: the whole copy was not taken ({e})")
            await send(PROJECT_DATA, build_project_data_payload(request_id, False, error=str(e)))
            return
        payload = build_project_data_payload(request_id, True, revision=read.revision)
        del payload["project_json"]
        await send(PROJECT_DATA, {**payload, "copy": copy})

    async def take(self, request_id: str, read: Any, logins: dict[str, Any]) -> dict[str, Any]:
        """List the project ``read`` (a ``SavedRead`` with its scripts), send
        the list and ``logins`` (the sealed logins, when the backup asked) to
        the cloud's door, start uploading the files it lacks, and answer what
        project_data's ``copy`` says. Raises ``CopyFailed``."""
        signer = self._links.signer()
        if signer is None:
            raise CopyFailed(f"{DOOR_UNREACHABLE}: this system holds no pairing")
        listed = await asyncio.to_thread(self._list, read)
        sealed = {key: logins[key] for key in ("sealed_logins", "holds_logins") if key in logins}
        answer = await self._send_list(signer, listed, {"request_id": request_id, "revision": read.revision, **sealed})
        wanted = set(answer["send"])
        plan = list({item.sha256: item for item in listed if item.sha256 in wanted}.values())
        await self._stop_upload()
        if plan and not answer["unchanged"]:
            self._upload = asyncio.create_task(self._send_files(signer, answer["copy_id"], plan))
        return {
            "id": answer["copy_id"],
            "files": len(plan),
            "bytes": sum(item.size for item in plan),
            "unchanged": answer["unchanged"],
        }

    async def stop(self) -> None:
        """Stop an upload under way; the cloud finishes its copy on its next pass."""
        await self._stop_upload()

    async def held(self, read: Any) -> dict[str, Listed]:
        """Every file of the project ``read`` (a ``SavedRead`` with its
        scripts) by its SHA-256, each hash kept while its file stays the same:
        what a restore takes from this system rather than fetching
        (``cloud/whole_restore``)."""
        listed = await asyncio.to_thread(self._list, read)
        return {item.sha256: item for item in listed}

    def _list(self, read: Any) -> list[Listed]:
        members = whole_project.members(
            read.project_json, read.scripts or {}, self._project_dir(),
            driver_repo=self._repos.drivers, plugin_repo=self._repos.plugins,
        )
        return [self._hashes.listed(member) for member in members]

    async def _send_list(self, signer: Signer, listed: list[Listed], head: dict[str, Any]) -> dict[str, Any]:
        """The list, with ``head`` (the request id, the revision, the sealed
        logins) beside it, to the cloud's door; its answer read."""
        import json

        from openavc.api.ai_proxy import SystemSignature

        body = json.dumps({**head, "files": [item.entry() for item in listed]}).encode("utf-8")
        try:
            async with self._links.client(signer) as client:
                response = await client.post(
                    signer.url(DOOR), content=body,
                    headers={"Content-Type": "application/json"},
                    auth=SystemSignature(signer.system_id, signer.key),
                )
        except httpx.HTTPError as e:
            raise CopyFailed(f"{DOOR_UNREACHABLE}: {type(e).__name__}") from e
        if response.status_code != 200:
            raise CopyFailed(f"{DOOR_REFUSED}: the cloud answered {response.status_code}")
        return _read_answer(response)

    async def _stop_upload(self) -> None:
        task, self._upload = self._upload, None
        if task is None or task.done():
            return
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def _send_files(self, signer: Signer, copy_id: str, plan: list[Listed]) -> None:
        try:
            async with self._links.client(signer) as client:
                for item in plan:
                    if not await self._send_one(client, signer, copy_id, item):
                        return
                await self._post(client, signer, f"{DOOR}/{copy_id}/done", b"{}")
            log.info(f"Cloud backup: sent {len(plan)} file(s) for copy {copy_id}")
        except asyncio.CancelledError:
            raise
        except Exception:
            log.warning("Cloud backup: the upload stopped; the cloud finishes the copy on its next pass",
                        exc_info=True)

    async def _send_one(self, client: httpx.AsyncClient, signer: Signer, copy_id: str, item: Listed) -> bool:
        """One file up; whether the upload goes on. A file refused as not
        matching its hash (it changed) is skipped; the connection failing
        is tried again ``ATTEMPTS`` times, then the upload stops."""
        url = signer.url(f"{DOOR}/{copy_id}/files/{item.sha256}")
        for attempt in range(1, ATTEMPTS + 1):
            try:
                response = await client.put(
                    url,
                    content=paced(item.member.source, pace=self._links.pace),
                    headers={
                        **signer.headers("PUT", url, item.sha256),
                        "Content-Type": "application/octet-stream",
                        "Content-Length": str(item.size),
                    },
                )
            except (httpx.TransportError, OSError) as e:
                if attempt == ATTEMPTS:
                    log.warning(f"Cloud backup: {item.path} could not be sent ({type(e).__name__})")
                    return False
                await asyncio.sleep(self._links.retry_wait * attempt)
                continue
            if response.status_code in (200, 201, 204):
                return True
            if response.status_code == 409:
                log.info(f"Cloud backup: {item.path} changed while the copy was taken; the next copy takes it")
                return True
            log.warning(f"Cloud backup: the cloud refused {item.path} ({response.status_code})")
            return False
        return False

    async def _post(self, client: httpx.AsyncClient, signer: Signer, path: str, body: bytes) -> None:
        import hashlib

        url = signer.url(path)
        response = await client.post(
            url, content=body,
            headers={**signer.headers("POST", url, hashlib.sha256(body).hexdigest()),
                     "Content-Type": "application/json"},
        )
        response.raise_for_status()


def _read_answer(response: httpx.Response) -> dict[str, Any]:
    """The door's answer: the copy's id, whether nothing changed, the hashes
    to send. Raises ``CopyFailed`` for one that is not that."""
    try:
        answer = response.json()
        copy_id, send = answer["copy_id"], answer.get("send") or []
    except (ValueError, KeyError, TypeError) as e:
        raise CopyFailed(UNREADABLE) from e
    if not _all_text([copy_id], send):
        raise CopyFailed(UNREADABLE)
    return {"copy_id": copy_id, "send": send, "unchanged": answer.get("unchanged") is True}


def _all_text(*lists: Any) -> bool:
    """Whether each of ``lists`` is a list of strings."""
    return all(isinstance(values, list) and all(isinstance(v, str) for v in values) for values in lists)
