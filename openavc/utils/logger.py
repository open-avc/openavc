"""
OpenAVC structured logging utility.

Provides consistent log formatting across all modules.
Usage:
    from openavc.utils.logger import get_logger
    log = get_logger(__name__)
    log.info("Something happened")

THE rule for where a line goes. Three places take what the server logs:

- **The log file** (``openavc.log``), which starts over at a size and keeps a
  few before it. Settings > Logging > Log level sets what it holds, and the web
  server's request log is in it (api/request_log.py names the requests left
  out). Two kinds of line do not follow the level. Below Info it takes the
  platform's and the scripts' own lines only, never a device's
  (``log_buffer.is_device_source``) or a library's, since those hold what a
  device sent and received. And a sign-in or an administrator's change
  (``SIGN_IN_RECORD``) is always in it.
- **The console.** Where something saves it (``_console_is_saved``: a service
  install, a restart's replacement) it carries warnings and errors only: that
  copy grows until someone deletes it on most installs, and the log file has
  the rest. Read by a person in a terminal, it follows the Log level.
- **The in-app log** (log_buffer.py), in memory: a device's traffic at any
  level, the rest at the Log level, and none of the web server's lines.
"""

import logging
import os
import sys
from logging.handlers import RotatingFileHandler

from openavc.utils.log_buffer import USER_SCRIPT_NAMESPACE, is_device_source
from openavc.utils.log_redaction import SecretRedactionFilter

# Format: [timestamp] [LEVEL] [module] message
LOG_FORMAT = "[%(asctime)s.%(msecs)03d] [%(levelname)-5s] [%(name)s] %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

_configured = False
# References to the mutable handlers so their settings can be re-applied at
# runtime (PATCH /system/config) without a restart.
_console_handler: logging.Handler | None = None
_file_handler: logging.Handler | None = None
# The Log level in force (Settings > Logging), which _FileLines reads.
_log_level: int = logging.INFO
# Whether something saves the console output, decided once (_console_is_saved).
_console_saved: bool | None = None
# Why the log file could not be opened, for say_log_file_problem.
_file_problem: Exception | None = None

#: The logger whose lines are always in the log file: the record of sign-ins
#: and administrator changes (api/security_log.py).
SIGN_IN_RECORD = "openavc.api.security_log"

# Credential masking for anything a driver, script or plugin logs itself.
# Transport TX/RX is already redacted at the formatter (transport/wire_log.py),
# so a credential on the wire never reaches a record at all; this is the
# backstop for every other line. It goes on the HANDLERS, not on a logger,
# because a filter attached to a logger never sees records propagating up from
# its children — and every module logs through its own child logger. One shared
# instance: a record passing through all three handlers is redacted on the
# first and left alone by the rest.
_secret_filter = SecretRedactionFilter()


class _FileLines(logging.Filter):
    """The lines the log file takes (this module's docstring has the rule)."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.name == SIGN_IN_RECORD:
            return True
        if record.levelno < _log_level:
            return False
        return record.levelno >= logging.INFO or _detail_may_be_saved(record.name)


def _detail_may_be_saved(name: str) -> bool:
    """Whether a logger's lines below Info may be written to disk: the
    platform's and the scripts', never a device's or a library's."""
    ours = name.partition(".")[0] in ("openavc", USER_SCRIPT_NAMESPACE)
    return ours and not is_device_source(name)


_file_lines = _FileLines()


def _build_file_handler(formatter: logging.Formatter) -> logging.Handler | None:
    """Build the rotating file handler from the current logging config.

    Honors ``logging.file_enabled`` / ``max_size_mb`` / ``max_files`` (defaults
    50 MB per file, 5 rotated files, never fewer than 1). Returns ``None`` when file logging is
    disabled or the log directory can't be prepared, so callers just skip the
    handler. Bad/non-numeric sizes fall back to the defaults rather than
    producing an unbounded or broken handler.
    """
    from openavc.system_config import get_log_dir, get_system_config

    cfg = get_system_config()
    if not cfg.get("logging", "file_enabled", True):
        return None

    try:
        max_mb = float(cfg.get("logging", "max_size_mb", 50))
        if max_mb <= 0:
            max_mb = 50.0
    except (TypeError, ValueError):
        max_mb = 50.0
    try:
        max_files = int(cfg.get("logging", "max_files", 5))
        if max_files < 0:
            max_files = 5
        # The handler never rotates with no old file allowed, so 0 would grow
        # the file without limit: one old file is the fewest kept.
        max_files = max(max_files, 1)
    except (TypeError, ValueError):
        max_files = 5

    log_dir = get_log_dir()
    log_dir.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        str(log_dir / "openavc.log"),
        maxBytes=int(max_mb * 1024 * 1024),
        backupCount=max_files,
        encoding="utf-8",
    )
    handler.setFormatter(formatter)
    # First, so a line the file does not take is not searched for logins.
    handler.addFilter(_file_lines)
    handler.addFilter(_secret_filter)
    return handler


def _open_log_file(formatter: logging.Formatter) -> None:
    """Add the log file as the settings have it now. One that cannot be opened
    never stops the start; ``say_log_file_problem`` says so."""
    global _file_handler, _file_problem
    _file_problem = None
    try:
        _file_handler = _build_file_handler(formatter)
    except Exception as exc:
        _file_handler, _file_problem = None, exc
    if _file_handler is not None:
        logging.getLogger().addHandler(_file_handler)


def say_log_file_problem() -> None:
    """Say why there is no log file, when it could not be opened: what a
    service's console carries is then all that is kept."""
    if _file_problem is not None:
        logging.getLogger(__name__).warning(
            "The log file could not be opened, so only warnings and errors are kept: %s",
            _file_problem,
        )


def _take_web_server_lines() -> None:
    """Send the web server's lines (uvicorn's request log, connections and
    errors) to the console and the log file. Every listener is made with
    ``log_config=None``, so this is the only place they are sent anywhere.
    Done where the server sets its logging, never when this module loads: the
    simulator is a process with a web server of its own, whose ready line the
    server reads on its error output (core/simulation.py).
    Not to the in-app log, which a line per request would fill, and never
    below Info, where its WebSocket library logs every frame."""
    web_server = logging.getLogger("uvicorn")
    web_server.propagate = False
    web_server.setLevel(logging.INFO)
    web_server.handlers[:] = [h for h in (_console_handler, _file_handler) if h is not None]


class _ProactorResetFilter(logging.Filter):
    """Silence the benign Windows proactor connection-reset traceback.

    On Windows, a browser dropping a kept-alive HTTP connection makes
    asyncio's proactor loop log a full ``ConnectionResetError: [WinError
    10054]`` traceback from ``_ProactorBasePipeTransport._call_connection_lost``
    — at ERROR level, in recurring pairs, during entirely normal operation.
    No request fails and no device traffic is affected (that lives in its own
    transports), but the noise buries real ERROR lines in the server log.

    Deliberately narrow: it drops a record only when all three hold — the
    exception is a ConnectionResetError, it came from that specific proactor
    callback, and we're on Windows. A genuine connection-reset logged from
    anywhere else still gets through.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        exc = record.exc_info[1] if record.exc_info else None
        if not isinstance(exc, ConnectionResetError):
            return True
        return "_call_connection_lost" not in record.getMessage()


#: Libraries whose own logging is held above DEBUG (see _configure_root).
_THIRD_PARTY_LEVELS: dict[str, int] = {
    "httpx": logging.WARNING,
    "httpcore": logging.WARNING,
    "websockets": logging.INFO,
}


def _configure_root():
    """Configure the root logger once."""
    global _configured
    if _configured:
        return
    _configured = True

    root = logging.getLogger()
    root.setLevel(logging.DEBUG)

    formatter = logging.Formatter(LOG_FORMAT, datefmt=DATE_FORMAT)

    # At the configured level until the server settles where its console goes
    # (set_log_level, asked by openavc.main once its imports are done).
    global _console_handler, _log_level
    _log_level = _configured_level()
    handler = logging.StreamHandler(sys.stdout)
    handler.setLevel(_log_level)
    handler.setFormatter(formatter)
    handler.addFilter(_secret_filter)
    root.addHandler(handler)
    _console_handler = handler

    _open_log_file(formatter)

    # Feed all log output into the in-memory buffer for WebSocket streaming
    from openavc.utils.log_buffer import get_log_buffer, BufferHandler
    buffer_handler = BufferHandler(get_log_buffer())
    buffer_handler.setLevel(logging.DEBUG)
    buffer_handler.addFilter(_secret_filter)
    root.addHandler(buffer_handler)

    # Device protocol traffic (transport TX/RX) is logged at DEBUG. Pin the
    # transport loggers to DEBUG so that traffic is always captured for the
    # Programmer's per-device log, independent of the global log level (which
    # the console and the log file still respect). Without this, the default
    # INFO level drops every TX/RX before it reaches the buffer and the device
    # log stays empty.
    logging.getLogger("openavc.transport").setLevel(logging.DEBUG)
    # The same for the record of sign-ins, which are Info: the log file has
    # them at any level.
    logging.getLogger(SIGN_IN_RECORD).setLevel(logging.INFO)

    # The root sits at DEBUG for the in-app log, so every library's chatter
    # would land there too. httpx logs each request it makes at INFO (the
    # Simulator UI proxy alone is a line every few seconds, and a URL naming
    # a device put it in that device's log); httpcore and websockets log a
    # line per connection step or frame at DEBUG. The platform logs its own
    # HTTP and WebSocket traffic where it matters, so hold these back to what
    # a person needs to see.
    for name, level in _THIRD_PARTY_LEVELS.items():
        logging.getLogger(name).setLevel(level)

    # Drop the benign Windows proactor connection-reset tracebacks (see the
    # filter's docstring). Attached to the asyncio logger rather than a loop
    # exception handler because the server has three entry paths (TLS, HTTP
    # redirect, and a bare uvicorn.run that owns its own loop) — a logger
    # filter covers all three from one place.
    if sys.platform == "win32":
        logging.getLogger("asyncio").addFilter(_ProactorResetFilter())


def _level_named(level: str) -> int | None:
    named = logging.getLevelName(str(level).upper())
    return named if isinstance(named, int) else None


def _configured_level() -> int:
    try:
        from openavc.system_config import get_system_config
        level = _level_named(get_system_config().get("logging", "level", "info"))
    except Exception:
        level = None
    return logging.INFO if level is None else level


def _console_is_saved() -> bool:
    """Whether something saves what the console carries: a service manager
    (``restart.is_service_managed``), or, for the replacement a restart by
    hand starts, restart-child.log. A terminal is read, not saved, unless the
    install says it is a service: a desktop's terminal runs under systemd too.
    Decided once, since a start clears the variable that names a replacement."""
    global _console_saved
    if _console_saved is None:
        # Imported here: that module logs through this one.
        from openavc import restart

        if "OPENAVC_RESTARTING" in os.environ:
            _console_saved = True
        elif sys.stdout is not None and sys.stdout.isatty():
            _console_saved = os.environ.get("OPENAVC_SERVICE_MANAGED") == "1"
        else:
            _console_saved = restart.is_service_managed()
    return _console_saved


def set_log_level(level: str) -> bool:
    """Apply the Log level now, at the start and when Settings saves it: the
    log file, the console and the in-app log, as this module's docstring says.
    Returns True if the level string was recognized and applied, False
    otherwise.
    """
    global _log_level
    _configure_root()
    resolved = _level_named(level)
    if resolved is None:
        return False
    _log_level = resolved
    logging.getLogger().setLevel(resolved)
    if _console_handler is not None:
        _console_handler.setLevel(
            max(resolved, logging.WARNING) if _console_is_saved() else resolved
        )
    _take_web_server_lines()
    return True


def set_file_logging() -> None:
    """Re-apply the persistent file-logging settings at runtime (no restart).

    Rebuilds the rotating file handler from the current config so toggling
    ``file_enabled`` or changing ``max_size_mb`` / ``max_files`` takes effect
    immediately — the same live-apply contract ``set_log_level`` gives the
    console level.
    """
    _configure_root()
    global _file_handler
    root = logging.getLogger()

    if _file_handler is not None:
        root.removeHandler(_file_handler)
        try:
            _file_handler.close()
        except Exception:
            pass
        _file_handler = None

    _open_log_file(logging.Formatter(LOG_FORMAT, datefmt=DATE_FORMAT))
    _take_web_server_lines()
    say_log_file_problem()


def get_logger(name: str) -> logging.Logger:
    """
    Get a named logger with consistent formatting.

    Args:
        name: Module name, typically __name__ (e.g., "openavc.core.state_store")

    Returns:
        Configured Logger instance.
    """
    _configure_root()
    return logging.getLogger(name)
