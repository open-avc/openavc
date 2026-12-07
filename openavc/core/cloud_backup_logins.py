"""Device logins in this system's cloud backups, when somebody chose to
include them, and a restored copy's logins waiting for their passphrase.

Logins stay on this system (``core.device_logins``) and every copy of the
project, the cloud's backups included, holds the marker in their place. A
replacement system restored from such a backup has none of them. Including
them in cloud backups is a choice made on this system with a passphrase
(``PUT /api/cloud/backup-logins``): each backup the cloud takes then carries
the project's logins sealed with a key derived from it (``core.login_bundle``,
the export's format), which the cloud stores and cannot open.

The setting
-----------
``cloud_backup_logins.json`` in the data folder, beside the login file, its
text sealed with this system's login key (``DeviceLogins.seal_text``), so a
copy of the file alone opens nothing. It holds when the passphrase was set,
the scrypt parameters and salt, the key they derived (never the passphrase:
a backup taken every day asks nobody to type it), and the last bundle sealed
with a digest of what it sealed. A Fernet token differs every time one is
made, so the same bundle is sent again until a login changes; otherwise every
daily copy of an unchanged project would be a new backup version. The file is
not in ``cloud.json`` because update backups carry that file, and no backup
holds a key. An earlier version ignores the file. One that cannot be read
reads as off: the backup still goes, without logins.

A restored copy's logins
------------------------
A backup restored from the cloud onto a system that lacks some of its logins
brings its sealed bundle with it (``sealed_logins`` on the config push). It is
kept as ``restored_logins.sealed.json`` (it is sealed, and says when) until
somebody enters its passphrase (``open_restored``), skips it, or another
project arrives, through restarts, since a restore from the portal can land
while nobody has the Programmer open. Nothing else holds the passphrase:
neither the cloud, which this system never sends it to and which keeps none
(typed in a Remote Programming session, it passes through the cloud's tunnel
like any request), nor this file.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from openavc.core import login_bundle, plugin_secrets
from openavc.core.device_logins import (
    DeviceLogins,
    FoundLogin,
    LoginFileUnreadable,
    StoreView,
    plugin_configs,
    plugin_logins_waiting,
    saved_logins_of,
)
from openavc.utils.fileio import atomic_write_text
from openavc.utils.logger import get_logger

log = get_logger(__name__)

SETTING_FILENAME = "cloud_backup_logins.json"
RESTORED_FILENAME = "restored_logins.sealed.json"

_VERSION = 1


def _digest(found: list[FoundLogin]) -> str:
    """What ``found`` holds, owners and values, as one hash: the bundle is
    sealed again only when it changes."""
    rows = sorted([list(f.owner), sorted(f.fields.items())] for f in found)
    return hashlib.sha256(json.dumps(rows).encode("utf-8")).hexdigest()


def _params_from(kdf: Any) -> login_bundle.KeyParams | None:
    try:
        return login_bundle.KeyParams(
            n=int(kdf["n"]), r=int(kdf["r"]), p=int(kdf["p"]),
            salt=base64.b64decode(kdf["salt"], validate=True),
        )
    except (KeyError, TypeError, ValueError, binascii.Error):
        return None


class BackupLogins:
    """Whether this system's cloud backups include its logins, the bundle a
    backup carries, and a restored copy's logins waiting for a passphrase."""

    def __init__(self, logins: DeviceLogins) -> None:
        self._logins = logins
        folder = Path(logins.path).parent
        self.path = folder / SETTING_FILENAME
        self.restored_path = folder / RESTORED_FILENAME
        self._lock = threading.RLock()

    # --- the setting ---------------------------------------------------------

    def _read(self) -> dict[str, Any] | None:
        """The setting, or None when it is off or cannot be read."""
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except OSError:
            log.warning("The cloud backup login setting could not be read; backups go without logins")
            return None
        try:
            setting = json.loads(self._logins.open_text(text))
        except (LoginFileUnreadable, ValueError):
            log.warning("The cloud backup login setting could not be opened; backups go without logins")
            return None
        if not isinstance(setting, dict) or setting.get("version") != _VERSION:
            return None
        if _params_from(setting.get("kdf")) is None or not isinstance(setting.get("key"), str):
            return None
        return setting

    def _write(self, setting: dict[str, Any]) -> None:
        text = self._logins.seal_text(json.dumps(setting, sort_keys=True))
        atomic_write_text(self.path, text + "\n", mode=0o600)

    def status(self) -> dict[str, Any]:
        """Whether backups include logins, and since when."""
        setting = self._read()
        return {"included": setting is not None, "set_at": setting.get("set_at") if setting else None}

    def turn_on(self, passphrase: str, *, now: datetime | None = None) -> None:
        """Include logins in cloud backups from now on, sealed with
        ``passphrase``. Raises PassphraseTooShort; LoginFileUnreadable when
        this system's login key cannot be read."""
        login_bundle.check_passphrase(passphrase)
        params = login_bundle.new_params()
        key = login_bundle.derive_key(passphrase, params)
        set_at = (now or datetime.now(timezone.utc)).replace(microsecond=0).isoformat()
        with self._lock:
            self._write({
                "version": _VERSION, "set_at": set_at, "kdf": params.as_json(),
                "key": key.decode("ascii"), "bundle": None, "digest": None,
            })

    def turn_off(self) -> None:
        """Stop including logins in cloud backups."""
        with self._lock:
            self.path.unlink(missing_ok=True)

    def bundle_for(self, project: Any) -> str | None:
        """The sealed logins a cloud backup of ``project`` carries: None when
        backups do not include them or the project holds none saved here.
        Sealed again only when what it seals has changed."""
        with self._lock:
            setting = self._read()
            if setting is None:
                return None
            found = saved_logins_of(project, StoreView(self._logins))
            if not found:
                return None
            digest = _digest(found)
            if setting.get("digest") == digest and isinstance(setting.get("bundle"), str):
                return setting["bundle"]
            params = _params_from(setting["kdf"])
            bundle = login_bundle.seal_with_key(found, setting["key"].encode("ascii"), params).decode("utf-8")
            setting.update(bundle=bundle, digest=digest)
            try:
                self._write(setting)
            except (OSError, LoginFileUnreadable):
                log.warning("The sealed logins for cloud backups could not be kept; they are sealed again next time")
            return bundle

    def holds_logins(self, project: Any) -> bool:
        """Whether ``project`` marks a login this system has saved."""
        return bool(saved_logins_of(project, StoreView(self._logins)))

    def lacks_logins(self, project: Any) -> bool:
        """Whether ``project`` marks a login this system has nothing saved
        for, read from the project alone, so a device whose driver or a
        plugin that is not installed here counts too (the lists of what
        waits leave those out: nothing of theirs is running). What a
        restored backup's sealed logins are kept for."""
        misses = _Misses(self._logins)
        saved_logins_of(project, misses)
        return misses.missed or any(
            self._plugin_lacks(plugin_id, config) for plugin_id, config in plugin_configs(project)
        )

    def _plugin_lacks(self, plugin_id: str, config: Any) -> bool:
        """Whether a plugin's config marks a login this system lacks: one the
        installed plugin names as waiting, or any while this system holds
        none of that plugin's logins (a plugin not installed here declares
        nothing to look up)."""
        if not plugin_secrets.holds_marker(config):
            return False
        return not self._logins.plugin_items(plugin_id) or bool(
            plugin_logins_waiting(plugin_id, config, self._logins)
        )

    # --- a restored copy's logins ----------------------------------------------

    def keep_restored(self, bundle: str) -> None:
        """Keep a restored backup's sealed logins until somebody enters their
        passphrase or skips them. Raises BundleUnreadable for anything that is
        not a bundle this version opens."""
        raw = bundle.encode("utf-8")
        login_bundle.read_info(raw)
        with self._lock:
            atomic_write_text(self.restored_path, bundle, mode=0o600)

    def drop_restored(self) -> None:
        """Forget a restored copy's sealed logins."""
        with self._lock:
            self.restored_path.unlink(missing_ok=True)

    def restored_sealed_at(self) -> str | None:
        """When the sealed logins waiting for a passphrase were sealed, or
        None when none wait."""
        raw = self._restored_raw()
        if raw is None:
            return None
        try:
            return login_bundle.read_info(raw).sealed_at
        except login_bundle.BundleUnreadable:
            return None

    def open_restored(self, passphrase: str) -> list[FoundLogin]:
        """The logins waiting, opened with ``passphrase``. Raises
        WrongPassphrase; BundleUnreadable when none wait or they cannot be
        read."""
        raw = self._restored_raw()
        if raw is None:
            raise login_bundle.BundleUnreadable("No restored logins are waiting.")
        return login_bundle.open_bundle(raw, passphrase)

    def _restored_raw(self) -> bytes | None:
        try:
            return self.restored_path.read_bytes()
        except FileNotFoundError:
            return None
        except OSError:
            log.warning("The restored backup's sealed logins could not be read")
            return None


class _Misses(StoreView):
    """This system's saved logins, noting each marked login it has nothing
    for as ``saved_logins_of`` walks a project: every device setting and
    connection field holding the marker, the mesh key, each saved command
    value, and each plugin login this system has an entry for."""

    def __init__(self, logins: DeviceLogins) -> None:
        super().__init__(logins)
        self.missed = False

    def secret(self, owner: Any, field: str) -> str | None:
        value = super().secret(owner, field)
        self.missed = self.missed or not value
        return value
