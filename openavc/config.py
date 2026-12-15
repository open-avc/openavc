"""Module-level settings constants, and the sole home of the env-only ones.

Not a compatibility shim. This module has two distinct jobs, and knowing
which one a given constant is doing tells you where to add the next
setting:

**1. It owns the settings that never appear in system.json.** ``PROJECT_PATH``,
``SAVED_PROJECTS_DIR``, every ``RATE_LIMIT_*`` knob and the two cloud
intervals are defined here and nowhere else — environment variables and
derived paths, with no entry in ``system_config.DEFAULTS`` and no Settings
UI. **A new setting of that shape belongs here.**

**2. For everything else it is a flat mirror** of a ``system_config`` value,
read once at import. ``system_config.DEFAULTS`` owns those defaults outright,
which is why the reads below pass no fallback argument: ``load()`` seeds its
data from ``DEFAULTS``, so a fallback here could never fire and would only
state a second, silently divergent default. **A new user-editable setting
belongs in ``DEFAULTS``**, and gets a line here only if callers want the
constant form.

The mirror is a snapshot — that is the sharp edge. Editing settings at
runtime updates the ``SystemConfig`` singleton, not these constants, so the
two views can disagree until restart. Code that must see a live value calls
``get_system_config()``; nothing writes back into these constants. Whether a
setting waits for a restart, and which saved ones do now, is
``system_config.APPLIES`` and ``SystemConfig.waiting_for_restart()``, never a
comparison with a constant here. Where this server can be reached (the ports,
the scheme, HTTPS) is ``listen.running()``, built from the constants below
that the listeners bound: a surface that offers an address asks it. The cloud
pairing has no constant here: it changes while the server runs, so
``cloud/config.held_pairing`` reads it where it is kept each time.

``tests/test_config_ownership.py`` enforces the split: env-only names stay
out of ``DEFAULTS``, and mirrored names stay in it with no local fallback.

    from openavc import config
    config.HTTP_PORT
"""

import os

from openavc.system_config import get_system_config, get_data_dir

# Paths
# The default project lives in the data directory with the rest of the
# persistent user data (driver_repo, plugin_repo, saved_projects). Packaged
# deployments set OPENAVC_PROJECT explicitly; this default covers development
# checkouts and bare runs. Engine startup migrates the pre-data_dir location
# (APP_DIR/projects) via migrate_legacy_project_dir().
PROJECT_PATH = os.environ.get(
    "OPENAVC_PROJECT", str(get_data_dir() / "projects" / "default" / "project.avc")
)

# Project Library (saved project files — lives in the data directory, not the app directory,
# because the app directory may be read-only in production deployments)
SAVED_PROJECTS_DIR = get_data_dir() / "saved_projects"


def _safe_int(env_key: str, default: int) -> int:
    """Parse an integer env var with fallback on invalid values."""
    raw = os.environ.get(env_key, str(default))
    try:
        return int(raw)
    except ValueError:
        import logging
        logging.getLogger(__name__).warning(f"Invalid value for {env_key}: {raw!r}, using default {default}")
        return default


# --- Mirrors of system_config values (DEFAULTS owns every default below) ---

def _load_config_values():
    """Load config values from SystemConfig. Called at module import time."""
    cfg = get_system_config()
    return cfg

_cfg = _load_config_values()

# Network
HTTP_PORT: int = _cfg.get("network", "http_port")
# Only honor X-Forwarded-For when explicitly fronted by a trusted reverse
# proxy. Default False: use the real TCP peer so the client IP can't be
# spoofed to bypass rate limiting or the localhost exemption.
TRUST_FORWARDED_FOR: bool = _cfg.get("network", "trust_forwarded_for")
# Proxies on other machines whose X-Forwarded-For is believed while
# TRUST_FORWARDED_FOR is on (addresses or CIDR ranges; loopback always is).
# Read by openavc/utils/request_origin.py, which owns the parsing.
TRUSTED_PROXIES: list = _cfg.get("network", "trusted_proxies")
# Port-80 convenience redirect (typed URLs drop the port). Best-effort bind.
PORT80_REDIRECT: bool = _cfg.get("network", "port80_redirect")
# Pages at other addresses the operator lets use the API (OPENAVC_CORS_ORIGINS,
# comma-separated, such as http://dashboard.example:3000): the CORS answer in
# openavc/main.py, and openavc/utils/request_origin.py, which takes their
# requests and sockets for this system's own pages'.
CORS_ORIGINS: tuple[str, ...] = tuple(
    origin.strip() for origin in os.environ.get("OPENAVC_CORS_ORIGINS", "").split(",")
    if origin.strip()
)

def listen_plan():
    """Who can connect, resolved to the addresses the web listeners bind:
    an ``openavc.listen.ListenPlan``. Not a mirrored constant: the choice names
    an adapter, its addresses are found at start, and a missing one leaves the
    server on this computer only (``openavc/listen.py``). Like the listeners
    themselves it changes with a restart."""
    from openavc import listen

    return listen.current()


def loopback_only() -> bool:
    """True when the listener answers nothing but the machine it runs on.

    The question every surface that prints a LAN URL asks first, through
    ``listen.running().plan.local_only``: the startup banner, the setup
    screen, and the Dashboard's Panel Access card (which asks its own copy of
    it, over ``/api/status``). On a server that
    accepts connections from this computer only, a
    ``http://<lan ip>:<port>/panel`` is refused by the kernel, so printing one
    is an instruction that cannot be followed. True as well for a chosen
    adapter that is missing, which listens on this computer only.
    """
    return listen_plan().local_only

# HTTPS / TLS
TLS_ENABLED: bool = _cfg.get("tls", "enabled")
TLS_PORT: int = _cfg.get("tls", "port")
TLS_AUTO_GENERATE: bool = _cfg.get("tls", "auto_generate")
TLS_CERT_FILE: str = _cfg.get("tls", "cert_file")
TLS_KEY_FILE: str = _cfg.get("tls", "key_file")
TLS_REDIRECT_HTTP: bool = _cfg.get("tls", "redirect_http")
TLS_CLOUD_CERT: bool = _cfg.get("tls", "cloud_cert")

# Logging
LOG_LEVEL: str = _cfg.get("logging", "level")

# Authentication (all empty = fully open)
PROGRAMMER_PASSWORD: str = _cfg.get("auth", "programmer_password")
API_KEY: str = _cfg.get("auth", "api_key")


# --- Owned here: env-only, no system.json entry, no Settings UI ---
# (PROJECT_PATH and SAVED_PROJECTS_DIR at the top of the file are these too —
# they sit up there because they need no SystemConfig.)

# Rate Limiting
RATE_LIMIT_ENABLED = os.environ.get("OPENAVC_RATE_LIMIT_ENABLED", "true").lower() == "true"
RATE_LIMIT_OPEN_PER_MINUTE = _safe_int("OPENAVC_RATE_LIMIT_OPEN", 120)
RATE_LIMIT_STANDARD_PER_MINUTE = _safe_int("OPENAVC_RATE_LIMIT_STANDARD", 60)
RATE_LIMIT_CONTROL_PER_MINUTE = _safe_int("OPENAVC_RATE_LIMIT_CONTROL", 120)
RATE_LIMIT_STRICT_PER_MINUTE = _safe_int("OPENAVC_RATE_LIMIT_STRICT", 10)
# A route a plugin declared as a media stream. Sized from a measurement, not
# a guess: one low-latency HLS tile spends about 390 requests a minute (the
# playlist is re-asked per part, and every part is a fetch), so the standard
# 60 stops the first tile within seconds. 3000 carries roughly seven tiles and
# is still a ceiling -- it is what stops a runaway player, not what decides
# who may watch. That is the entitlement check on the route itself.
RATE_LIMIT_MEDIA_PER_MINUTE = _safe_int("OPENAVC_RATE_LIMIT_MEDIA", 3000)

# Cloud agent timing
CLOUD_HEARTBEAT_INTERVAL = _safe_int("OPENAVC_CLOUD_HEARTBEAT_INTERVAL", 30)
CLOUD_STATE_BATCH_INTERVAL = _safe_int("OPENAVC_CLOUD_STATE_BATCH_INTERVAL", 2)

# Where Send to OpenAVC delivers a problem report or a device audit report
# (``support/report_upload.py``). Its own setting, never derived from the
# cloud endpoint: a system paired to another cloud still sends reports to
# OpenAVC. Empty turns sending off; Download still works.
REPORT_URL = os.environ.get("OPENAVC_REPORT_URL", "https://cloud.openavc.com/api/v1/reports").strip()


def get_config():
    """Get the SystemConfig singleton. Used by modules that need the full config object."""
    return get_system_config()
