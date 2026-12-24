"""The Windows proactor connection-reset filter drops only that noise.

On Windows a browser dropping a kept-alive connection makes asyncio log a
full ConnectionResetError traceback from the proactor's connection-lost
callback, at ERROR level, repeatedly, during normal operation. The filter
suppresses exactly that record so real ERROR lines stay visible.

The symptom is Windows-only, but the filter is pure logic — these run
everywhere so a regression can't hide until someone opens a Windows log.
Only its being switched on is checked on Windows itself.
"""

import asyncio
import logging
import sys
from asyncio.proactor_events import _ProactorBasePipeTransport

import pytest

from openavc.utils.logger import _ProactorResetFilter, get_logger


def _record(msg: str, exc: BaseException | None) -> logging.LogRecord:
    return logging.LogRecord(
        name="asyncio", level=logging.ERROR, pathname=__file__, lineno=1,
        msg=msg, args=(), exc_info=(type(exc), exc, None) if exc else None,
    )


def test_drops_the_proactor_reset_traceback():
    rec = _record(
        "Exception in callback _ProactorBasePipeTransport._call_connection_lost(None)",
        ConnectionResetError(10054, "An existing connection was forcibly closed"),
    )
    assert _ProactorResetFilter().filter(rec) is False


def test_keeps_a_connection_reset_from_anywhere_else():
    """A device transport losing its peer is a real event worth logging."""
    rec = _record(
        "Device connection dropped while reading",
        ConnectionResetError(104, "Connection reset by peer"),
    )
    assert _ProactorResetFilter().filter(rec) is True


def test_keeps_other_errors_from_the_same_callback():
    """Only ConnectionResetError is benign here — anything else is a bug."""
    rec = _record(
        "Exception in callback _ProactorBasePipeTransport._call_connection_lost(None)",
        ValueError("something genuinely wrong"),
    )
    assert _ProactorResetFilter().filter(rec) is True


def test_keeps_records_with_no_exception():
    assert _ProactorResetFilter().filter(_record("plain message", None)) is True


class _GoneBrowser:
    """The server's end of a connection whose browser has gone, as Windows
    answers for it: closing it raises."""

    def __init__(self, error: OSError):
        self._error = error

    def fileno(self) -> int:
        return 1

    def shutdown(self, how: int) -> None:
        raise self._error

    def close(self) -> None:
        pass


def _logged_when_closing_raises(error: OSError) -> list[str]:
    """What the filter leaves in the log when Python's own Windows connection
    class closes a connection and the socket raises ``error``."""
    logged: list[str] = []

    class Log(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            logged.append(record.getMessage())

    async def close_it() -> None:
        connection = object.__new__(_ProactorBasePipeTransport)
        connection._called_connection_lost = False
        connection._protocol = asyncio.Protocol()
        connection._sock = _GoneBrowser(error)
        asyncio.get_running_loop().call_soon(connection._call_connection_lost, None)
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        connection._sock = None  # its __del__ warns about one still open

    log = Log(logging.ERROR)
    log.addFilter(_ProactorResetFilter())
    asyncio_log = logging.getLogger("asyncio")
    asyncio_log.addHandler(log)
    try:
        asyncio.run(close_it())
    finally:
        asyncio_log.removeHandler(log)
    return logged


def test_the_error_python_itself_logs_is_the_one_dropped():
    """The record is made by Python's code here, not written out by the test,
    so a release that words it differently fails."""
    reset = ConnectionResetError(10054, "An existing connection was forcibly closed")
    assert _logged_when_closing_raises(reset) == []


def test_another_error_while_closing_is_still_logged():
    [message] = _logged_when_closing_raises(OSError(10022, "An invalid argument was supplied"))
    assert "_call_connection_lost" in message


@pytest.mark.skipif(sys.platform != "win32", reason="switched on for Windows alone")
def test_windows_has_the_filter_switched_on():
    get_logger(__name__)  # sets logging up, as the server's first line does
    assert any(isinstance(f, _ProactorResetFilter) for f in logging.getLogger("asyncio").filters)
