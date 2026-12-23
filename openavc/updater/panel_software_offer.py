"""The panel software OpenAVC Cloud offers this panel now, asked for by this system.

``offered`` is THE way this system looks for newer panel software by itself.
A system paired with OpenAVC Cloud signs the request with its pairing, as it
signs any other. One that is not paired shows the key its panel was set up
with: ``KEY_NAME`` in the data directory, a file of its own that no backup,
export or report carries. With neither there is nobody to ask, and nothing
leaves this system.

The answer is the one release on offer, or none. Its download link lasts an
hour, so an install asks again instead of keeping one. Whether the release
suits this panel is ``panel_software``'s and the device supervisor's to say.

A question that got no answer is ``OfferFailed``, whose text is what the
System Updates page shows.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from openavc.utils.outbound import internet_client

log = logging.getLogger(__name__)

OFFER_PATH = "/api/v1/panel-software/offered"

#: The key an appliance panel is set up with, in the data directory.
KEY_NAME = "panel-software.key"
_KEY = re.compile(r"oavcpanel_[0-9a-f]{12}_[A-Za-z0-9_-]{20,100}")

UNREACHABLE = (
    "OpenAVC Cloud could not be reached to check for panel software. Check this system's internet connection."
)
KEY_REFUSED = (
    "OpenAVC Cloud did not accept this panel's key, so it cannot look for panel software. "
    "Pair this system with OpenAVC Cloud, or contact OpenAVC support."
)
UNREADABLE = "OpenAVC Cloud's answer about panel software could not be read. Try again later."


class OfferFailed(Exception):
    """The cloud did not say what it offers; the text says why."""


@dataclass(frozen=True)
class Offer:
    """A panel software release the cloud offers, and where to download it for the next hour."""

    version: str
    version_code: int
    checksum_sha256: str
    signer_sha256: str
    update_url: str


@dataclass(frozen=True)
class _Asker:
    """Where to ask, and what shows who is asking."""

    url: str
    headers: dict[str, str]
    auth: httpx.Auth | None = None


def panel_key(data_dir: Path) -> str:
    """The key this panel was set up with, "" when it has none that can be used."""
    try:
        text = (data_dir / KEY_NAME).read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return ""
    except (OSError, UnicodeDecodeError) as e:
        log.warning("Panel software: %s could not be read: %s", KEY_NAME, e)
        return ""
    if not _KEY.fullmatch(text):
        log.warning("Panel software: %s does not hold a panel key", KEY_NAME)
        return ""
    return text


def _asker(data_dir: Path) -> _Asker | None:
    """This system as it asks: by its pairing when it holds one, else by its
    panel's key; None when it has neither."""
    from openavc.api.ai_proxy import SystemSignature
    from openavc.cloud.config import configured_cloud_url
    from openavc.cloud.whole_copy import held_signer

    signer = held_signer()
    if signer is not None:
        return _Asker(signer.url(OFFER_PATH), {}, SystemSignature(signer.system_id, signer.key))
    key = panel_key(data_dir)
    address = configured_cloud_url() if key else ""
    if not address:
        return None
    return _Asker(address + OFFER_PATH, {"Authorization": f"Bearer {key}"})


async def offered(data_dir: Path) -> Offer | None:
    """The release offered now, or None when there is none or nobody to ask."""
    asker = _asker(data_dir)
    if asker is None:
        return None
    try:
        async with internet_client(timeout=30.0) as client:
            response = await client.get(asker.url, headers=asker.headers, auth=asker.auth)
    except httpx.HTTPError as e:
        log.info("Panel software: no answer from the cloud: %r", e)
        raise OfferFailed(UNREACHABLE) from e
    if response.status_code != 200:
        log.info("Panel software: the cloud answered %d", response.status_code)
        raise OfferFailed(_refusal(response, paired=asker.auth is not None))
    return _offer_in(response)


def _refusal(response: httpx.Response, *, paired: bool) -> str:
    if response.status_code == 401 and not paired:
        return KEY_REFUSED
    detail = _detail(response)
    if detail:
        return f"OpenAVC Cloud could not check for panel software: {detail}"
    return f"OpenAVC Cloud could not check for panel software (error {response.status_code}). Try again later."


def _detail(response: httpx.Response) -> str:
    """The cloud's own sentence about a refusal, "" when it sent none."""
    answer = _json(response)
    detail = answer.get("detail") if isinstance(answer, dict) else None
    return detail[:300] if isinstance(detail, str) else ""


def _json(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return None


def _offer_in(response: httpx.Response) -> Offer | None:
    answer = _json(response)
    if not isinstance(answer, dict) or "release" not in answer:
        raise OfferFailed(UNREADABLE)
    release = answer["release"]
    if release is None:
        return None
    try:
        return Offer(
            version=str(release["version"])[:64],
            version_code=int(release["version_code"]),
            checksum_sha256=str(release["checksum_sha256"]),
            signer_sha256=str(release.get("signer_sha256") or ""),
            update_url=str(release["update_url"]),
        )
    except (AttributeError, KeyError, TypeError, ValueError) as e:
        raise OfferFailed(UNREADABLE) from e
