"""
System configuration management for OpenAVC.

Implements the layered config system per Implementation Design Section 10.4:
  defaults -> system.json -> environment variables

system.json is stored in the data directory and persists across application updates.
One that cannot be read is never taken for a missing one: settings_file.py.

THE rule for when a saved change takes effect: ``APPLIES`` says, for every
setting, whether it applies live, at the server's next start or at the
computer's, and ``SystemConfig`` keeps what this server started with, so
``waiting_for_restart()`` names the saved settings it does not run yet. The
config API reports that list, and Settings' restart banner reads it.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from openavc import settings_file
from openavc.cloud.address import DEFAULT_ENDPOINT
from openavc.settings_across_releases import read_former_defaults, written_form

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Path resolution — single source of truth for all deployment targets
# ---------------------------------------------------------------------------
# Three distinct concepts:
#   APP_DIR     — bundle/resource root (web assets, themes, built-in drivers).
#                 Dev: openavc/ repo root.  Frozen: _internal/ (sys._MEIPASS).
#                 NOT persistent on Docker (lives in the container image) and
#                 wiped by every Windows installer upgrade (_internal/).
#   INSTALL_DIR — installer artifact root (unins000.exe, nssm.exe)
#                 Dev: same as APP_DIR.  Frozen: exe's parent directory.
#   data_dir    — persistent user data root (projects, backups, plugin_repo,
#                 driver_repo, state). Always on writable persistent storage:
#                 a mounted volume on Docker, /var/lib/openavc on Linux,
#                 C:\ProgramData\OpenAVC on Windows. See get_data_dir().
# ---------------------------------------------------------------------------

def _resolve_app_dir() -> Path:
    """Resolve the application resource root."""
    if getattr(sys, "frozen", False):
        # PyInstaller bundles resources into _internal/ (sys._MEIPASS)
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent.parent


def _resolve_install_dir() -> Path:
    """Resolve the installation directory (where the installer placed files)."""
    if getattr(sys, "frozen", False):
        # The .exe lives in the install dir (parent of _internal/)
        return Path(sys.executable).resolve().parent
    return _resolve_app_dir()


def _resolve_package_dir() -> Path:
    """Resolve the `openavc` package directory itself.

    Distinct from APP_DIR on purpose. APP_DIR means "the tree the app was
    deployed into" — repo root in a checkout, the install dir when installed,
    _MEIPASS when frozen — which is right for `data/` and `pyproject.toml`.
    But `themes/`, `web/`, the built-in driver definitions and the starter
    templates all live *inside* the package, so they have to be anchored on
    the package or they resolve one level too high and come back empty.
    """
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "openavc"
    return Path(__file__).resolve().parent


APP_DIR = _resolve_app_dir()
INSTALL_DIR = _resolve_install_dir()
PACKAGE_DIR = _resolve_package_dir()


def _is_dev_environment() -> bool:
    """Detect if running from a source/development checkout."""
    if getattr(sys, "frozen", False):
        return False
    return (APP_DIR / "pyproject.toml").exists() and (APP_DIR / "openavc").is_dir()


def _is_docker() -> bool:
    """Detect if running inside a Docker container."""
    if Path("/.dockerenv").exists():
        return True
    try:
        cgroup = Path("/proc/1/cgroup")
        if cgroup.exists():
            text = cgroup.read_text(encoding="utf-8", errors="ignore")
            if "docker" in text or "containerd" in text:
                return True
    except OSError:
        pass
    return False


def get_data_dir() -> Path:
    """Determine the data directory.

    Priority:
    1. OPENAVC_DATA_DIR environment variable (explicit override)
    2. Docker: /data
    3. Development: ./data relative to repo root
    4. Platform default: Windows -> C:\\ProgramData\\OpenAVC,
       macOS -> /Library/Application Support/OpenAVC, Linux -> /var/lib/openavc
    """
    env_dir = os.environ.get("OPENAVC_DATA_DIR")
    if env_dir:
        return Path(env_dir)

    if _is_docker():
        return Path("/data")

    if _is_dev_environment():
        return APP_DIR / "data"

    if sys.platform == "win32":
        return Path(os.environ.get("PROGRAMDATA", "C:\\ProgramData")) / "OpenAVC"

    # macOS: the server runs as a system LaunchDaemon (boot, pre-login, as
    # root), so data lives in the system-wide Application Support, not a
    # per-user ~/Library that wouldn't exist before anyone logs in.
    if sys.platform == "darwin":
        return Path("/Library/Application Support/OpenAVC")

    return Path("/var/lib/openavc")


def get_log_dir() -> Path:
    """Determine the log directory.

    Priority:
    1. OPENAVC_LOG_DIR environment variable
    2. Docker: /data/logs
    3. Development: ./data/logs
    4. Platform default: Windows -> data_dir/logs, macOS -> /Library/Logs/OpenAVC,
       Linux -> /var/log/openavc
    """
    env_dir = os.environ.get("OPENAVC_LOG_DIR")
    if env_dir:
        return Path(env_dir)

    if _is_docker():
        return Path("/data/logs")

    if _is_dev_environment():
        return get_data_dir() / "logs"

    if sys.platform == "win32":
        return get_data_dir() / "logs"

    # macOS standard system-wide log location.
    if sys.platform == "darwin":
        return Path("/Library/Logs/OpenAVC")

    return Path("/var/log/openavc")


# User-installed driver and plugin repos. These hold content the user installs
# via the Programmer IDE (community drivers/plugins) and must survive upgrades.
# They live on persistent data storage, NOT in APP_DIR — APP_DIR is not
# persistent on Docker (container layer) and is rewritten by Windows installer
# upgrades. Releases may seed APP_DIR / "{driver,plugin}_repo" with built-in
# content; the first-start migration in `migrate_legacy_repos()` moves that
# seed (and any user content from an older install layout) into data_dir.
DRIVER_REPO_DIR = get_data_dir() / "driver_repo"
PLUGIN_REPO_DIR = get_data_dir() / "plugin_repo"

# Per-plugin persistent data directory. Sibling of PLUGIN_REPO_DIR (which
# holds plugin *code*). PLUGIN_DATA_DIR / <plugin_id> is the plugin's
# private space for sidecar binaries, downloaded models, cached state,
# certs, and anything else that should survive plugin updates and
# (optionally) plugin uninstall. Created on first access by PluginAPI.
PLUGIN_DATA_DIR = get_data_dir() / "plugin_data"

# Legacy locations from before the data_dir move — referenced by the
# migration shim only. Not used at runtime once migration has run.
_LEGACY_DRIVER_REPO_DIR = APP_DIR / "driver_repo"
_LEGACY_PLUGIN_REPO_DIR = APP_DIR / "plugin_repo"

# Bundle-relative resources (read-only). These six live INSIDE the package, so
# they anchor on PACKAGE_DIR; user_templates sits beside it in the deployed
# tree and stays on APP_DIR.
THEMES_DIR = PACKAGE_DIR / "themes"
DRIVER_DEFINITIONS_DIR = PACKAGE_DIR / "drivers" / "definitions"
WEB_PANEL_DIR = PACKAGE_DIR / "web" / "panel"
WEB_PROGRAMMER_DIR = PACKAGE_DIR / "web" / "programmer" / "dist"
WEB_SIMULATOR_DIR = PACKAGE_DIR / "web" / "simulator" / "dist"
SEED_TEMPLATES_DIR = PACKAGE_DIR / "templates"
USER_TEMPLATES_DIR = APP_DIR / "user_templates"
PYPROJECT_PATH = APP_DIR / "pyproject.toml"

# The canonical starter project a first run starts from, the one file every
# install type ships: inside the package, so a checkout, a pip-installed wheel,
# the Linux and Pi tarballs and the Docker image all carry it at the same place.
# The frozen PyInstaller bundle copies it to projects/default/ (openavc.spec).
# No installer copies it into the data folder: the start puts it in place when
# the configured project file is missing and no backup of the project opens
# (core/project_recovery), so a first start is the same however the data dir
# was provided (a bind-mounted Docker /data included).
SEED_PROJECT_PATH = PACKAGE_DIR / "seed" / "default" / "project.avc"
_SEED_PROJECT_CANDIDATES = (
    SEED_PROJECT_PATH,
    APP_DIR / "projects" / "default" / "project.avc",  # frozen PyInstaller bundle
)


def get_seed_project_path() -> Path | None:
    """Return the bundled default-project seed, or None if none is present.

    Returns the first candidate that exists so the caller can seed a missing
    project path from it. Both candidates live in the read-only bundle (the
    package, or APP_DIR when frozen), never the data dir, so this never
    returns a live user project.
    """
    for candidate in _SEED_PROJECT_CANDIDATES:
        if candidate.is_file():
            return candidate
    return None

# Default system.json schema
DEFAULTS: dict[str, Any] = {
    "network": {
        "http_port": 8080,
        # Settings > Network > Accept connections from: "any" (every network
        # this computer is on), "adapter" (the one in accept_connections_adapter,
        # plus this computer) or "this_computer". Empty until the server first
        # starts, which writes the install type's default: "any" on every
        # installed system, "this_computer" on a run from source. The rule,
        # and what each choice listens on, is openavc/listen.py.
        "accept_connections_from": "",
        # The adapter for "adapter", by identity: {"name": ..., "mac": ...},
        # matched MAC first, then name, at every start. Never an address: an
        # address changes with DHCP, the adapter does not.
        "accept_connections_adapter": {},
        # Written for a rollback only, never read: accept_connections_from as
        # a release that knew one listen address reads it, "127.0.0.1" for
        # this computer only and "0.0.0.0" for any other choice (never an
        # adapter's address). openavc/listen.py keeps it current.
        "bind_address": "127.0.0.1",
        # Settings > Network > Reach devices through: {} for every connected
        # adapter, or one adapter by identity ({"name": ..., "mac": ...}),
        # the same shape as accept_connections_adapter. None until the server
        # first starts, which converts control_interface. openavc/reach_devices.py.
        "reach_devices_through": None,
        # Written for a rollback only: the address reach_devices_through
        # resolved to, the form earlier releases read. openavc/reach_devices.py
        # keeps it current; nothing in this release reads it.
        "control_interface": "",
        # Trust the X-Forwarded-For header for the client IP only when behind a
        # known reverse proxy. Off by default so a client can't spoof its
        # source IP to dodge rate limits / the localhost exemption.
        "trust_forwarded_for": False,
        # The proxies on OTHER machines whose X-Forwarded-For is believed
        # while trust_forwarded_for is on: addresses or CIDR ranges. A proxy
        # on this machine (loopback) always is; any other peer's header is
        # ignored, so a client reaching the port directly cannot name itself.
        "trusted_proxies": [],
        # Settings > Access > Panel access: names this system answers to
        # besides its addresses, its computer name and its certificates' names,
        # such as a name the site's own DNS gives it. With Panel access set to
        # Anyone on the network, a panel opened at any other name waits for
        # approval. The rule is openavc/utils/system_names.py.
        "host_names": [],
        # Convenience redirect listener on port 80 so typed URLs can drop the
        # port (http://<ip>/panel just works). Pure redirect to the real
        # HTTP/HTTPS port — never serves content. Off by default: binding
        # port 80 needs CAP_NET_BIND_SERVICE on Linux services, and the port
        # is often owned by other software.
        "port80_redirect": False,
        # Optional deployment-provided host-network backend: an importable
        # module exposing create_backend() -> NetworkBackend | None. Empty =
        # use built-in detection (nmcli). Appliance images set this to point
        # at their own backend. See openavc/system/network.py.
        "backend_module": "",
    },
    "auth": {
        "programmer_username": "",
        "programmer_password": "",
        "api_key": "",
        # No-credential posture: "auto" = open only on a dev checkout, require
        # setup on shipped deployments; "true"/"false" force it. See
        # openavc/api/auth.py anonymous_access_allowed().
        "allow_anonymous": "auto",
    },
    # One gate over the project's own ISC settings, which are where the mesh is
    # actually configured (shared-state patterns, peers, the shared key). Off
    # here means no mesh whatever the project says -- a deployment-level switch
    # for a site that does not allow it -- and `/api/isc/status` names which of
    # the two gates is holding ISC down, because two switches for one feature
    # is otherwise an afternoon.
    "isc": {
        "enabled": True,
    },
    "logging": {
        "level": "info",
        "file_enabled": True,
        "max_size_mb": 50,
        "max_files": 5,
    },
    "updates": {
        "check_enabled": True,
        "channel": "stable",
        "auto_check_interval_hours": 24,
        # Notifications only: the maintenance-window loop the cloud can start
        # (updater/manager.apply_update_policy) will not install anything while
        # this is on. An update somebody presses -- here or from the cloud --
        # still installs; "automatically" is what this setting is about.
        "notify_only": False,
    },
    "cloud": {
        "enabled": False,
        "endpoint": DEFAULT_ENDPOINT,
        "system_key": "",
        "system_id": "",
        # Whether OpenAVC Cloud's backups of this system include its project
        # files (scripts, images, audio, custom controls, themes, the drivers
        # and plugins it uses) beside the project file: the Cloud page's
        # Include project files in cloud backups (cloud/whole_copy.py).
        "backup_files": True,
    },
    "kiosk": {
        "enabled": False,
        # The page the Pi's screen opens with kiosk mode on. Empty is this
        # system's own panel wherever the server serves it: the launcher
        # (installer/host-files/pi/panel-kiosk.sh) opens it at the address
        # the server recorded, so a changed port or HTTPS still reaches it.
        # An earlier release's default reads as empty, and an empty one is not
        # written (openavc/settings_across_releases.py).
        "target_url": "",
        "cursor_visible": False,
    },
    "discovery": {
        "advertise": True,
    },
    # Who may open the panel: "approved" (a new tablet or browser waits until
    # the programmer approves it once; the box's own screen, a cloud tunnel
    # and a credentialed client need no approval) or "open" (anyone who can
    # reach the port). The rule is openavc/api/panel_access.py and the records
    # are openavc/core/panel_devices.py. This default is what a FRESH install
    # gets: a system that was already running before Panel access existed is
    # settled to "open" on its first start with it, so its panels stay
    # connected through the update, and `upgrade_notice` is set so the
    # Programmer says so once (core/panel_devices.settle_access_default).
    "panels": {
        "access": "approved",
        "upgrade_notice": False,
    },
    # The plugins this system is built around, by id: written by whoever
    # installs the system, and by nothing else (the settings route refuses a
    # change). What follows from being on it is openavc/core/system_plugins.py.
    "plugins": {
        "part_of_system": [],
    },
    "devices": {
        # Seconds between reconnect attempts for a device that has gone
        # offline for a network reason. OpenAVC retries for as long as the
        # device is in the project, so this is the interval a returning device
        # waits at — and the rate of connection attempts an IT department
        # would see. The default suits a normal AV VLAN; raise it on a network
        # whose monitoring is strict about repeated connection attempts.
        # Clamped to 1..300 seconds.
        "reconnect_interval_seconds": 5.0,
    },
    "simulation": {
        # Ports the device simulator subprocess listens on. Two OpenAVC
        # instances on one machine cannot both simulate on the same numbers,
        # so both are settable — moving only the UI port is not enough,
        # because the per-device simulators would still collide on the
        # device port range.
        "ui_port": 19500,
        # First port of the per-device range. The simulator hands each
        # simulated device the next free port from here, stopping below
        # ui_port, so keep ui_port above this by at least the device count.
        "device_port_base": 19000,
    },
    "tls": {
        "enabled": False,
        "port": 8443,
        "auto_generate": True,
        "cert_file": "",
        "key_file": "",
        "redirect_http": True,
        # True once the cloud enrollment flow has installed a trusted
        # certificate (served via SNI next to the self-signed pair).
        "cloud_cert": False,
    },
}

# Fields that were once in DEFAULTS and are not any more, dropped from a
# system.json on load so a box provisioned with one loses it on the next save.
#
# Deleting the default alone is not enough: `load()` deep-merges the file over
# DEFAULTS, so a value somebody wrote survives, is handed back by
# `GET /api/system/config`, and — since the redaction went with the field —
# is handed back in cleartext. All three of these read exactly like live
# settings and are wired to nothing: `auth.panel_lock_code` was reserved for a
# panel lock screen that reads the PROJECT's `ui.settings.lock_code` instead,
# and the mesh's key and discovery switch live in the project too. Anyone who
# provisioned one through this door configured nothing, and the `***` beside
# the real password sold the illusion that they had.
REMOVED_KEYS: tuple[tuple[str, str], ...] = (
    ("auth", "panel_lock_code"),
    ("isc", "auth_key"),
    ("isc", "discovery_enabled"),
)

# When a saved change to each setting takes effect. THE table every reader
# asks whether a setting waits for a restart: the config API reports the
# saved ones not in force yet (``SystemConfig.waiting_for_restart``), and
# Settings' restart banner and its question after a save read that answer.
LIVE = "live"        # as soon as it is saved: nothing waits for a restart
RESTART = "restart"  # at this server's next start, which reads it once
REBOOT = "reboot"    # at the computer's next start: the kiosk reads it as it
                     # starts, so a server restart does not apply it either

APPLIES: dict[tuple[str, str], str] = {
    # The listeners bind these once, at start (openavc/main.py, listen.py).
    ("network", "http_port"): RESTART,
    ("network", "accept_connections_from"): RESTART,
    ("network", "accept_connections_adapter"): RESTART,
    ("network", "port80_redirect"): RESTART,
    # A rollback's mirrors: nothing in this release reads them.
    ("network", "bind_address"): LIVE,
    ("network", "control_interface"): LIVE,
    # The next connection or scan binds to it (openavc/reach_devices.py).
    ("network", "reach_devices_through"): LIVE,
    # utils/request_origin.py reads config.py's mirror, taken at start.
    ("network", "trust_forwarded_for"): RESTART,
    ("network", "trusted_proxies"): RESTART,
    # Read at every panel check-in and connection (openavc/utils/system_names.py).
    ("network", "host_names"): LIVE,
    # Loaded the first time the host network is asked about, then kept.
    ("network", "backend_module"): RESTART,
    # Read at every sign-in and request (openavc/api/auth.py).
    ("auth", "programmer_username"): LIVE,
    ("auth", "programmer_password"): LIVE,
    ("auth", "api_key"): LIVE,
    ("auth", "allow_anonymous"): LIVE,
    # A save reconciles the mesh and the mDNS advertiser.
    ("isc", "enabled"): LIVE,
    ("discovery", "advertise"): LIVE,
    # A save sets the level and rebuilds the file handler.
    ("logging", "level"): LIVE,
    ("logging", "file_enabled"): LIVE,
    ("logging", "max_size_mb"): LIVE,
    ("logging", "max_files"): LIVE,
    # A save starts the automatic checks again on what was saved; the
    # channel and notify_only are read at each check.
    ("updates", "check_enabled"): LIVE,
    ("updates", "auto_check_interval_hours"): LIVE,
    ("updates", "channel"): LIVE,
    ("updates", "notify_only"): LIVE,
    # The pairing a start reads (cloud/config.py); pairing and unpairing
    # never write here.
    ("cloud", "enabled"): RESTART,
    ("cloud", "endpoint"): RESTART,
    ("cloud", "system_key"): RESTART,
    ("cloud", "system_id"): RESTART,
    # Read at each backup the cloud asks for.
    ("cloud", "backup_files"): LIVE,
    ("kiosk", "enabled"): REBOOT,
    ("kiosk", "target_url"): REBOOT,
    ("kiosk", "cursor_visible"): REBOOT,
    ("panels", "access"): LIVE,
    ("panels", "upgrade_notice"): LIVE,
    ("plugins", "part_of_system"): LIVE,
    # Read at each reconnect attempt, and at each simulation start.
    ("devices", "reconnect_interval_seconds"): LIVE,
    ("simulation", "ui_port"): LIVE,
    ("simulation", "device_port_base"): LIVE,
    # The HTTPS listener and its certificate are built once, at start.
    ("tls", "enabled"): RESTART,
    ("tls", "port"): RESTART,
    ("tls", "auto_generate"): RESTART,
    ("tls", "cert_file"): RESTART,
    ("tls", "key_file"): RESTART,
    ("tls", "redirect_http"): RESTART,
    # The listener chooses the trusted certificate per connection, so one
    # installed or removed while it runs is served at once.
    ("tls", "cloud_cert"): LIVE,
}


def applies_at_restart() -> list[str]:
    """Every setting a saved change to which waits for a restart, as
    ``"section.key"``, in the table's order."""
    return [f"{s}.{k}" for (s, k), when in APPLIES.items() if when == RESTART]


# What a setting's file was replaced with while this server runs on the old
# one: never equal to any value, so the setting reads as waiting.
_REPLACED = object()


def _started_with(data: dict[str, Any]) -> dict[tuple[str, str], Any]:
    """Each setting that applies at a restart, with its value in ``data``."""
    return {
        (section, key): copy.deepcopy(data.get(section, {}).get(key))
        for section, key in (k for k, when in APPLIES.items() if when == RESTART)
    }

# Mapping: (section, key) -> (env_var, type)
ENV_OVERRIDES: dict[tuple[str, str], tuple[str, type]] = {
    ("network", "http_port"): ("OPENAVC_PORT", int),
    # Also holds accept_connections_from and accept_connections_adapter: see
    # parse_bind_variable, applied after this table in load().
    ("network", "bind_address"): ("OPENAVC_BIND", str),
    # Also holds reach_devices_through: see parse_control_interface_variable.
    ("network", "control_interface"): ("OPENAVC_CONTROL_INTERFACE", str),
    ("network", "trust_forwarded_for"): ("OPENAVC_TRUST_FORWARDED_FOR", bool),
    ("network", "trusted_proxies"): ("OPENAVC_TRUSTED_PROXIES", list),
    ("network", "host_names"): ("OPENAVC_HOST_NAMES", list),
    ("network", "port80_redirect"): ("OPENAVC_PORT80_REDIRECT", bool),
    ("auth", "programmer_username"): ("OPENAVC_PROGRAMMER_USERNAME", str),
    ("auth", "programmer_password"): ("OPENAVC_PROGRAMMER_PASSWORD", str),
    ("auth", "api_key"): ("OPENAVC_API_KEY", str),
    ("auth", "allow_anonymous"): ("OPENAVC_ALLOW_ANONYMOUS", str),
    ("logging", "level"): ("OPENAVC_LOG_LEVEL", str),
    ("updates", "check_enabled"): ("OPENAVC_UPDATE_CHECK", bool),
    ("updates", "channel"): ("OPENAVC_UPDATE_CHANNEL", str),
    ("cloud", "enabled"): ("OPENAVC_CLOUD_ENABLED", bool),
    ("cloud", "endpoint"): ("OPENAVC_CLOUD_ENDPOINT", str),
    ("cloud", "system_key"): ("OPENAVC_CLOUD_SYSTEM_KEY", str),
    ("cloud", "system_id"): ("OPENAVC_CLOUD_SYSTEM_ID", str),
    ("discovery", "advertise"): ("OPENAVC_MDNS_ADVERTISE", bool),
    ("panels", "access"): ("OPENAVC_PANEL_ACCESS", str),
    ("simulation", "ui_port"): ("OPENAVC_SIMULATOR_UI_PORT", int),
    ("simulation", "device_port_base"): ("OPENAVC_SIMULATOR_DEVICE_PORT_BASE", int),
    ("tls", "enabled"): ("OPENAVC_TLS_ENABLED", bool),
    ("tls", "port"): ("OPENAVC_TLS_PORT", int),
    ("tls", "auto_generate"): ("OPENAVC_TLS_AUTO_GENERATE", bool),
    ("tls", "cert_file"): ("OPENAVC_TLS_CERT_FILE", str),
    ("tls", "key_file"): ("OPENAVC_TLS_KEY_FILE", str),
    ("tls", "redirect_http"): ("OPENAVC_TLS_REDIRECT_HTTP", bool),
    ("tls", "cloud_cert"): ("OPENAVC_TLS_CLOUD_CERT", bool),
}


def _deep_merge(base: dict, override: dict) -> dict:
    """Merge override into base, recursively for nested dicts.

    Keys in ``base`` (the DEFAULTS) win their default when absent from the
    file. Keys present only in ``override`` are preserved verbatim — so a
    setting written by a newer platform survives a rollback to an older one
    that doesn't know the key (mirrors the project loader's forward-compat
    intent). Without this, the next save() would silently strip it.
    """
    result = {}
    for key, default_value in base.items():
        if key in override:
            if isinstance(default_value, dict) and isinstance(override[key], dict):
                result[key] = _deep_merge(default_value, override[key])
            else:
                result[key] = override[key]
        else:
            result[key] = default_value
    # Carry through unknown keys (sections or, within a section, fields) that
    # aren't in DEFAULTS so a forward-compatible setting isn't dropped.
    for key, value in override.items():
        if key not in base:
            result[key] = value
    return result


def migrate_legacy_repos() -> None:
    """Move legacy APP_DIR/{driver,plugin}_repo content into data_dir.

    PLUGIN_REPO_DIR and DRIVER_REPO_DIR were anchored to APP_DIR for older
    releases. APP_DIR is not persistent on Docker (lives inside the container
    image) and is rebuilt by Windows-installer upgrades, so user-installed
    plugins and drivers were silently wiped. The constants now live under
    `get_data_dir()`; this function moves any content from the old location
    on first start.

    Idempotent: skips if destination already has content. Conservative: never
    deletes the source unless every move succeeded. Also acts as a "seed"
    step for fresh installs whose release bundle ships built-in content
    under APP_DIR / "{driver,plugin}_repo".
    """
    import shutil

    for legacy, target, label in (
        (_LEGACY_PLUGIN_REPO_DIR, PLUGIN_REPO_DIR, "plugin_repo"),
        (_LEGACY_DRIVER_REPO_DIR, DRIVER_REPO_DIR, "driver_repo"),
    ):
        try:
            # Same path resolves on both sides (someone set OPENAVC_DATA_DIR
            # to APP_DIR, or APP_DIR == data_dir for a non-standard layout).
            # Nothing to migrate.
            if legacy.resolve() == target.resolve():
                continue
        except OSError:
            # resolve() can fail if a parent doesn't exist yet; safe to
            # continue with the un-resolved comparison below.
            if legacy == target:
                continue

        if not legacy.exists() or not legacy.is_dir():
            continue

        try:
            legacy_entries = [p for p in legacy.iterdir() if not p.name.startswith(".")]
            legacy_dot_entries = [p for p in legacy.iterdir() if p.name.startswith(".")]
        except OSError as e:
            log.warning("Cannot read legacy %s at %s: %s", label, legacy, e)
            continue

        if not legacy_entries and not legacy_dot_entries:
            # Empty directory — nothing to migrate.
            continue

        # If the destination already has real content, do not overwrite.
        if target.exists():
            try:
                target_entries = [p for p in target.iterdir() if not p.name.startswith(".")]
            except OSError as e:
                log.warning("Cannot read %s at %s: %s", label, target, e)
                continue
            if target_entries:
                log.debug(
                    "Skipping %s migration: %s already populated",
                    label, target,
                )
                continue

        log.info("Migrating %s from %s to %s", label, legacy, target)
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            log.warning("Cannot create %s: %s", target, e)
            continue

        moved_all = True
        moved: list[Path] = []
        for entry in [*legacy_entries, *legacy_dot_entries]:
            dest = target / entry.name
            if dest.exists():
                # Conservative: leave both in place. The user-visible target
                # entry wins; the legacy entry remains for manual review.
                log.debug("Skipping %s (destination exists at %s)", entry, dest)
                moved_all = False
                continue
            try:
                shutil.move(str(entry), str(dest))
                moved.append(entry)
            except (OSError, shutil.Error) as e:
                log.warning("Failed to move %s -> %s: %s", entry, dest, e)
                moved_all = False

        if moved_all:
            # Only remove the legacy directory itself if we fully drained it.
            try:
                legacy.rmdir()
            except OSError:
                # Non-empty (race) or permission denied — leave it; future
                # runs will see the remaining entries and retry.
                pass


def migrate_legacy_project_dir(
    legacy_dir: Path | None = None,
    target_dir: Path | None = None,
) -> None:
    """Move the legacy default project directory (APP_DIR/projects) into data_dir.

    The default project path used to resolve to APP_DIR/projects/default/
    project.avc; it now lives under get_data_dir()/projects like every other
    piece of persistent user data (and like every packaged deployment already
    configures via OPENAVC_PROJECT). The project directory carries much more
    than project.avc — state.json, cloud.json, .instance_id, scripts/,
    assets/, themes/, and backups/ all live beside it — so the whole tree is
    moved with a single os.rename: either everything moves atomically or
    nothing changes.

    Skipped entirely when OPENAVC_PROJECT or OPENAVC_DATA_DIR is set: an
    explicit path is the operator's choice, and files must never be moved out
    from under it.

    On any failure the directory is left untouched and a warning explains how
    to finish the move manually.
    """
    if os.environ.get("OPENAVC_PROJECT") or os.environ.get("OPENAVC_DATA_DIR"):
        return

    legacy = legacy_dir if legacy_dir is not None else APP_DIR / "projects"
    target = target_dir if target_dir is not None else get_data_dir() / "projects"

    try:
        if legacy.resolve() == target.resolve():
            return
    except OSError:
        if legacy == target:
            return

    if not legacy.is_dir():
        return

    try:
        if not any(legacy.iterdir()):
            return
    except OSError as e:
        log.warning("Cannot read legacy projects directory at %s: %s", legacy, e)
        return

    if target.exists():
        try:
            if any(target.iterdir()):
                log.warning(
                    "Legacy projects directory found at %s, but %s already has "
                    "content; leaving both in place. Merge them manually (with "
                    "the server stopped) or set OPENAVC_PROJECT to the "
                    "project.avc you want to load.",
                    legacy, target,
                )
                return
            # Empty directory at the target would make the rename fail.
            target.rmdir()
        except OSError as e:
            log.warning("Cannot inspect projects directory at %s: %s", target, e)
            return

    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        legacy.rename(target)
        log.info("Migrated projects directory from %s to %s", legacy, target)
    except OSError as e:
        log.warning(
            "Could not move projects directory from %s to %s: %s. Nothing was "
            "changed, and your data is still at %s. Move it to %s manually (with "
            "the server stopped), or set OPENAVC_PROJECT to its project.avc.",
            legacy, target, e, legacy, target,
        )


# OPENAVC_BIND predates the listen choice and keeps its meaning: "0.0.0.0"
# accepts any network, a loopback spelling this computer only, and any other
# value is that one address (an adapter choice by address, which only the
# environment can make). It holds both keys of the choice, and bind_address.
BIND_VARIABLE = "OPENAVC_BIND"
_BIND_KEYS = ("accept_connections_from", "accept_connections_adapter")
_ANY_SPELLINGS = ("", "0.0.0.0", "::", "[::]", "*")
_LOOPBACK_SPELLINGS = ("127.0.0.1", "::1", "[::1]", "localhost")


def parse_bind_variable(raw: str) -> tuple[str, dict[str, str]]:
    """``OPENAVC_BIND`` as the listen choice: ``(mode, adapter identity)``."""
    value = raw.strip()
    if value in _ANY_SPELLINGS:
        return "any", {}
    if value.lower() in _LOOPBACK_SPELLINGS:
        return "this_computer", {}
    return "adapter", {"address": value.strip("[]")}


# OPENAVC_CONTROL_INTERFACE predates Reach devices through and keeps its
# meaning: one address, or empty for every adapter. It holds the choice
# (reach_devices_through) as well as control_interface.
CONTROL_INTERFACE_VARIABLE = "OPENAVC_CONTROL_INTERFACE"


def parse_control_interface_variable(raw: str) -> dict[str, str]:
    """``OPENAVC_CONTROL_INTERFACE`` as the choice: ``{}`` or ``{"address": ...}``."""
    value = raw.strip().strip("[]")
    return {"address": value} if value else {}


def _parse_env_value(raw: str, target_type: type) -> Any:
    """Parse an environment variable string to the target type."""
    if target_type is bool:
        return raw.lower() in ("true", "1", "yes")
    if target_type is int:
        try:
            return int(raw)
        except ValueError:
            log.warning("Invalid integer env var value: %r", raw)
            return None
    if target_type is list:
        # Comma-separated, the only way a variable can carry a list.
        return [item.strip() for item in raw.split(",") if item.strip()]
    return raw


class SystemConfig:
    """Manages system.json configuration with layered overrides.

    Access values with: config.get("network", "http_port")
    Or get entire sections: config.section("network")
    """

    def __init__(self):
        self._data: dict[str, Any] = {}
        # Persisted layer: defaults + system.json, WITHOUT env overrides. This
        # is what save() writes back. Kept separate from self._data (the
        # effective runtime view, which has env overrides layered on top) so an
        # env-provided value — including secrets like OPENAVC_API_KEY or
        # OPENAVC_PROGRAMMER_PASSWORD — never gets baked into system.json.
        self._file_data: dict[str, Any] = {}
        # (section, key) -> the variable that overrode it at load. Only the ones
        # that actually took effect: an unparseable value is ignored by load(),
        # so it holds nothing and is not reported as holding anything.
        self._env_held: dict[tuple[str, str], str] = {}
        # (section, key) -> the value this server started with, for every
        # setting that applies at a restart: what it runs with until the next
        # start, whatever is saved since (``waiting_for_restart``).
        self._in_force: dict[tuple[str, str], Any] = {}
        self._data_dir: Path = get_data_dir()
        self._log_dir: Path = get_log_dir()
        self._file_path: Path = self._data_dir / "system.json"
        self._file_problem: settings_file.FileProblem | None = None
        # An unreadable system.json is still in place: the next save keeps it
        # beside the one it writes.
        self._unreadable_in_place = False
        self._loaded = False

    @property
    def data_dir(self) -> Path:
        return self._data_dir

    @property
    def log_dir(self) -> Path:
        return self._log_dir

    @property
    def file_path(self) -> Path:
        return self._file_path

    @property
    def plugin_repo_path(self) -> Path:
        """Path to the plugin repository directory."""
        return PLUGIN_REPO_DIR

    @property
    def driver_repo_path(self) -> Path:
        """Path to the driver repository directory."""
        return DRIVER_REPO_DIR

    @property
    def themes_dir(self) -> Path:
        """Path to the themes directory."""
        return THEMES_DIR

    @property
    def file_problem(self) -> settings_file.FileProblem | None:
        """Why system.json could not be read when this server started, or None."""
        return self._file_problem

    @property
    def locked(self) -> bool:
        """system.json cannot be read and neither can its last good copy: the
        server runs on defaults, locked (settings_file.lock), and saves
        nothing over the file."""
        return self._file_problem is not None and not self._file_problem.recovered

    def _stored_settings(self) -> dict[str, Any]:
        """What system.json holds, its last good copy's settings when it cannot
        be read, or nothing. Reads only: the simulator and the driver checks
        load the settings too, and the server's start is what puts a file
        right (``put_file_right``)."""
        reading = settings_file.read(self._file_path, DEFAULTS)
        self._file_problem = None
        self._unreadable_in_place = bool(reading.problem)
        if not reading.problem:
            if reading.values is None:
                log.info("No system.json found at %s (using defaults, will create on first save)", self._file_path)
                return {}
            log.info("Loaded system config from %s", self._file_path)
            return reading.values
        saved = settings_file.read(settings_file.good_copy(self._file_path), DEFAULTS).values
        self._file_problem = settings_file.FileProblem(reading.problem, recovered=saved is not None)
        if saved is None:
            log.error(
                "Cannot read %s (%s), and there is no saved copy of it. Nobody can sign in and no "
                "settings are saved until the file is corrected and OpenAVC is restarted.",
                self._file_path, reading.problem,
            )
            return {}
        log.error("Cannot read %s (%s). Using the settings from the last save.", self._file_path, reading.problem)
        return saved

    def load(self) -> None:
        """Load configuration: defaults -> system.json -> env vars."""
        # Start with defaults
        self._data = copy.deepcopy(DEFAULTS)
        # What the file itself said, before the defaults were merged under it.
        # `persisted_has` reads this: the merged layers cannot tell a value the
        # operator set from a default that was never written.
        self._raw_file: dict[str, Any] = self._stored_settings()

        # Layer: system.json
        self._data = _deep_merge(self._data, copy.deepcopy(self._raw_file))

        # Drop anything a previous release defined and this one does not, so a
        # retired field cannot be read back out of an existing file. Before the
        # snapshot, so it leaves on the next save rather than being rewritten.
        for section, key in REMOVED_KEYS:
            values = self._data.get(section)
            if isinstance(values, dict) and key in values:
                del values[key]
                log.info(
                    "Dropping retired system.json field %s.%s (nothing reads it)",
                    section, key,
                )

        read_former_defaults(self._data, DEFAULTS)

        # Snapshot the persisted layer (defaults + file) BEFORE env overrides
        # are applied. save() serializes this, so env-injected values — secrets
        # included — stay out of system.json. set() keeps it in sync with
        # deliberate UI changes.
        self._file_data = copy.deepcopy(self._data)
        if self.locked:
            settings_file.lock(self._data)

        # Layer: environment variable overrides (runtime view only)
        self._env_held = {}
        for (section, key), (env_var, target_type) in ENV_OVERRIDES.items():
            raw = os.environ.get(env_var)
            if raw is not None:
                parsed = _parse_env_value(raw, target_type)
                if parsed is not None:
                    self._data[section][key] = parsed
                    self._env_held[(section, key)] = env_var
        raw_bind = os.environ.get(BIND_VARIABLE)
        if raw_bind is not None:
            mode, adapter = parse_bind_variable(raw_bind)
            self._data["network"]["accept_connections_from"] = mode
            self._data["network"]["accept_connections_adapter"] = adapter
            for key in _BIND_KEYS:
                self._env_held[("network", key)] = BIND_VARIABLE
        raw_control = os.environ.get(CONTROL_INTERFACE_VARIABLE)
        if raw_control is not None:
            self._data["network"]["reach_devices_through"] = (
                parse_control_interface_variable(raw_control)
            )
            self._env_held[("network", "reach_devices_through")] = CONTROL_INTERFACE_VARIABLE

        # What this server starts with: the values above, environment
        # included, read once by everything that applies them at start.
        self._in_force = _started_with(self._data)
        self._loaded = True

    def migrate_admin_password(self) -> bool:
        """Rewrite a cleartext ``auth.programmer_password`` in system.json as a
        digest, and save. Returns True when something was converted.

        Anything in the file that is not already a digest is a password someone
        typed: this is what an install predating the hashing carries, and it is
        also how an operator provisions a box by hand. Both convert on the next
        server start, and both keep working until then, because
        ``verify_password`` compares a non-digest literally.

        Touches the persisted layer only, so an ``OPENAVC_PROGRAMMER_PASSWORD``
        supplied by the environment is left alone — it is a plaintext by
        design and is deliberately never written to the file.

        Called from ``Engine.start`` rather than from ``load()``, even though
        load is the one place that reads the file. Two reasons, both about who
        else loads: the simulator subprocess and ``openavc.drivers.check``
        import this module and would silently rewrite an operator's config on a
        validation run, and the import closure they are held to
        (``tests/test_compiled_protocol_purity.py``) has no business containing
        a password hasher. The server is what runs plugins and scripts, so the
        server is where the conversion has to happen — and it happens before
        either is loaded.
        """
        from openavc.utils.password_hash import hash_password

        return self._convert_stored_secret(
            "programmer_password",
            hash_password,
            "OPENAVC_PROGRAMMER_PASSWORD",
            "admin password",
        )

    def migrate_api_key(self) -> bool:
        """Rewrite a cleartext ``auth.api_key`` in system.json as a digest, and
        save. Returns True when something was converted.

        Same conversion as the password one above and called from the same
        place, because the key sits in the same file and is the more direct way
        in: presented in ``X-API-Key`` it satisfies the admin check outright,
        with no password involved.

        **The key itself keeps working.** Whatever automation holds it goes on
        presenting the same string; only the stored side changes shape. That is
        the whole requirement here — a key that quietly stopped authenticating
        would be a lockout nobody gets an error for.
        """
        from openavc.utils.password_hash import hash_api_key

        return self._convert_stored_secret(
            "api_key", hash_api_key, "OPENAVC_API_KEY", "API key"
        )

    def _convert_stored_secret(
        self,
        key: str,
        hasher: Callable[[str], str],
        env_var: str,
        description: str,
    ) -> bool:
        """The shared body of the two conversions above: hash a plaintext in
        the ``auth`` section of the file, keep the runtime view in step, save.

        ``isc.auth_key`` and ``cloud.system_key`` deliberately do not come
        through here: this instance has to be able to PRESENT those, so they
        are stored as they are used and the file's 0600 mode is what protects
        them.
        """
        from openavc.utils.password_hash import looks_hashed

        auth = self._file_data.get("auth")
        if not isinstance(auth, dict):
            return False
        stored = auth.get(key, "")
        if not isinstance(stored, str) or not stored or looks_hashed(stored):
            return False
        hashed = hasher(stored)
        auth[key] = hashed
        # Keep the runtime view in step. An env override still wins where it is
        # set: load() layered it onto _data, and this only rewrites the key
        # when the FILE holds a plaintext.
        runtime_auth = self._data.get("auth")
        if isinstance(runtime_auth, dict) and not os.environ.get(env_var):
            runtime_auth[key] = hashed
        self.save(raise_errors=True)
        log.info("Converted the stored %s in %s to a hash", description, self._file_path)
        return True

    def save(self, *, raise_errors: bool = False) -> None:
        """Write the persisted config layer (defaults + file + UI changes,
        minus env overrides) to system.json.

        Env overrides are deliberately excluded. They're supplied fresh each
        boot and are the source of truth at runtime, but baking them into
        system.json would (1) leak env-provided secrets — OPENAVC_API_KEY,
        OPENAVC_PROGRAMMER_PASSWORD, OPENAVC_PANEL_LOCK_CODE — into a plaintext
        file the operator never chose to hold them, and (2) make a one-off env
        value silently persist after the env var is unset, overriding the
        "env is source of truth" model. ``self._file_data`` holds exactly the
        pre-env layer; set() keeps it in sync with deliberate changes.

        Written through ``utils/fileio.atomic_write_bytes``: a crash or a
        power cut at any moment leaves the old system.json or the new one,
        whole, never an empty or truncated one. The last good copy beside it
        is written after it, and a system.json that could not be read is kept
        (settings_file.py). A locked server saves nothing.

        The result is mode 0600, and that is intended rather than incidental:
        ``mkstemp`` creates at 0600 and ``os.replace`` carries the temp file's
        mode onto the destination, so a file left world-readable by an older
        release or a hand edit is tightened on the next save. The admin
        password is a digest now, but ``cloud.system_key`` is a shared secret
        this instance has to be able to present, so it is stored as it is used
        and the mode is what protects it.
        ``tests/test_system_config_secrets.py`` pins it.

        Callers acknowledging a completed save pass ``raise_errors=True``; an
        I/O failure then propagates instead of becoming a success response.
        """
        try:
            self._write_file()
        except OSError as e:
            log.error("Failed to save system.json to %s: %s", self._file_path, e)
            if raise_errors:
                raise
            return
        log.info("Saved system config to %s", self._file_path)
        self.keep_good_copy()

    def _write_file(self) -> None:
        if self.locked:
            raise settings_file.SettingsFileUnreadable(
                f"it cannot be read ({self._file_problem.reason}), so it is not saved over"
            )
        self._data_dir.mkdir(parents=True, exist_ok=True)
        if self._unreadable_in_place:
            settings_file.write_over_unreadable(self._file_path, self._file_content())
            log.warning(
                "Kept the unreadable system.json as %s", settings_file.set_aside_name(self._file_path).name,
            )
            self._unreadable_in_place = False
            return
        settings_file.write(self._file_path, self._file_content())

    def _file_content(self) -> bytes:
        return (json.dumps(written_form(self._file_data, DEFAULTS), indent=4) + "\n").encode("utf-8")

    def keep_good_copy(self) -> None:
        """The last good copy brought up to date with the settings system.json
        holds, when it is not already: with every save, and at the server's
        start for a file edited by hand. A copy that cannot be written is
        logged; the settings themselves are saved."""
        if self.locked:
            return
        path, content = settings_file.good_copy(self._file_path), self._file_content()
        try:
            if path.exists() and path.read_bytes() == content:
                return
            settings_file.write(path, content)
        except OSError as e:
            log.warning("Could not keep a copy of the settings in %s: %s", path, e)

    def put_file_right(self) -> None:
        """At the server's start: a system.json that could not be read written
        again from the settings in use, the unreadable one kept beside it, so
        everything else that reads the file (the host's helpers, an earlier
        release) finds one it can read. Raises OSError when it cannot be."""
        if self._unreadable_in_place and not self.locked:
            self.save(raise_errors=True)

    def start_over_from_defaults(self) -> None:
        """Let a locked server's next save replace the file it cannot read:
        somebody with the run of the data folder asked for the login to be
        reset (api/auth.apply_reset_request), which is the way out for one who
        cannot correct the file. The file is kept beside the new one."""
        if self.locked:
            self._file_problem = settings_file.FileProblem(self._file_problem.reason, recovered=True)

    def dismiss_file_problem(self) -> None:
        """Somebody has read the notice of a file that was put right."""
        if not self.locked:
            self._file_problem = None

    def layers(self) -> tuple[dict[str, Any], ...]:
        """Every layer as it is now, for ``put_layers_back``. The settings in
        force are copied shallowly: a value there is replaced, never changed,
        and one of them is a marker known by identity (``_REPLACED``)."""
        return (
            copy.deepcopy(self._data), copy.deepcopy(self._file_data),
            copy.deepcopy(self._raw_file), dict(self._in_force),
        )

    def put_layers_back(self, layers: tuple[dict[str, Any], ...]) -> None:
        self._data, self._file_data, self._raw_file, self._in_force = layers

    @contextmanager
    def saved_or_put_back(self) -> Iterator[None]:
        """THE way a door changes settings: what is set inside is saved when
        the block ends, and when it cannot be, or the block raises, every
        setting is as it was before and the error is raised. A change left in
        memory would run until the next restart and then be gone. Nothing is
        awaited inside, or another request's change would be put back too."""
        before = self.layers()
        try:
            yield
            self.save(raise_errors=True)
        except BaseException:
            self.put_layers_back(before)
            raise

    def ensure_file(self) -> None:
        """Create system.json with defaults if it doesn't exist."""
        if not self._file_path.exists():
            self.save()

    def get(self, section: str, key: str, default: Any = None) -> Any:
        """Get a config value by section and key."""
        return self._data.get(section, {}).get(key, default)

    def section(self, name: str) -> dict[str, Any]:
        """Get an entire config section as a dict."""
        return dict(self._data.get(name, {}))

    def set(self, section: str, key: str, value: Any) -> None:
        """Set a config value (in memory only, call save() to persist).

        Updates both the effective runtime view (self._data) and the persisted
        layer (self._file_data) so a deliberate change survives save() even
        though env overrides are otherwise stripped from what's written. See
        save() for why the two layers are kept apart.
        """
        if section not in self._data:
            self._data[section] = {}
        self._data[section][key] = value
        if section not in self._file_data:
            self._file_data[section] = {}
        self._file_data[section][key] = value

    def env_override(self, section: str, key: str) -> str | None:
        """The environment variable holding ``section.key``, or None.

        A held value is what the server runs with whatever system.json says,
        and it is read again at every start, so a change written to the file
        for it never takes effect. Settings shows such a field locked, and
        ``PATCH /api/system/config`` refuses to change it."""
        return self._env_held.get((section, key))

    def env_overrides(self) -> dict[str, str]:
        """Every held field, as ``{"section.key": "OPENAVC_..."}``."""
        return {f"{s}.{k}": var for (s, k), var in self._env_held.items()}

    def persisted_has(self, section: str, key: str) -> bool:
        """Whether system.json itself carried ``section.key`` when it was
        loaded. False for a value that only comes from DEFAULTS or the
        environment: the merged layers cannot tell those apart, and a rule
        that runs once per system needs to."""
        values = getattr(self, "_raw_file", {}).get(section)
        return isinstance(values, dict) and key in values

    def persisted_get(self, section: str, key: str, default: Any = None) -> Any:
        """The value system.json itself carried for ``section.key`` (or
        ``default``), ignoring DEFAULTS and the environment."""
        values = getattr(self, "_raw_file", {}).get(section)
        if isinstance(values, dict) and key in values:
            return values[key]
        return default

    def stored(self, section: str, key: str, default: Any = None) -> Any:
        """The value ``save()`` would write for ``section.key``: the file, the
        defaults under it and every change made since, never the
        environment's. ``persisted_get`` answers what the file held when it
        was loaded; this answers what it holds now."""
        values = self._file_data.get(section)
        if isinstance(values, dict) and key in values:
            return values[key]
        return default

    def persist_default(self, section: str, key: str, value: Any) -> None:
        """Write ``value`` to the persisted layer, and to the runtime view
        unless an environment override holds that key. For a decision the
        server makes once and writes down (``settle_access_default``), where
        an operator's env var must keep winning at runtime and must not be
        overwritten in the file either. Call save() afterwards.

        The value counts as one this server started with, as if it had been
        loaded: a start that writes the install's default (who can connect,
        ``listen.settle_choice``) runs with it, so no restart waits on it."""
        if section not in self._file_data:
            self._file_data[section] = {}
        self._file_data[section][key] = value
        if section not in self._raw_file:
            self._raw_file[section] = {}
        self._raw_file[section][key] = value
        if self.env_override(section, key):
            return
        if section not in self._data:
            self._data[section] = {}
        self._data[section][key] = value
        if (section, key) in self._in_force:
            self._in_force[(section, key)] = copy.deepcopy(value)

    def waiting_for_restart(self) -> list[str]:
        """The saved settings not in force yet, as ``"section.key"`` in
        ``APPLIES``' order: each one that applies at a restart and has a
        value other than the one this server started with. A setting the
        environment holds never waits: its value cannot change here."""
        return [
            f"{section}.{key}"
            for (section, key), started in self._in_force.items()
            if self._data.get(section, {}).get(key) != started
        ]

    def replaced_in_place(self, section: str, key: str, value: Any) -> None:
        """The file ``value`` names was replaced with new content. When this
        server started with that file for ``section.key``, it still runs with
        the old content, so that setting waits for a restart though its value
        is unchanged (a new certificate uploaded over the one being served)."""
        if self._in_force.get((section, key), _REPLACED) == value:
            self._in_force[(section, key)] = _REPLACED

    def to_dict(self) -> dict[str, Any]:
        """Return the full config as a dict."""
        import copy
        return copy.deepcopy(self._data)


# Singleton instance
_instance: SystemConfig | None = None


def get_system_config() -> SystemConfig:
    """Get the singleton SystemConfig instance, loading on first access."""
    global _instance
    if _instance is None:
        _instance = SystemConfig()
        _instance.load()
    return _instance


def reset_system_config() -> None:
    """Reset the singleton (for testing)."""
    global _instance
    _instance = None
