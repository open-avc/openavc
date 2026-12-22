"""THE words a GPIO device's failures are said in, each typed with the code
the device card and automation read (``core/connection_fault.py``).

A refusal the device's settings cause (no such line, a pull setting GPIO does
not take, a server that is not Linux) is ``invalid_config``: retrying cannot
change it, so the device manager stops. One the computer may yet allow (the
chip is not there yet, the account may not use it, another program holds the
line) is ``unreachable`` and is retried, as a serial port is. A server without
the python-periphery package is ``client_missing``.
"""

from __future__ import annotations

import errno
import os

from openavc.core.connection_fault import (
    CLIENT_MISSING,
    INVALID_CONFIG,
    UNREACHABLE,
    ConnectionFaultError,
)

#: The pull settings an input takes, as python-periphery and the kernel name
#: them: the line's default, a pull-up, a pull-down, or none.
BIASES = ("default", "pull_up", "pull_down", "disable")

_MISSING = (errno.ENOENT, errno.ENODEV, errno.ENXIO)
_DENIED = (errno.EACCES, errno.EPERM)


def not_linux() -> ConnectionFaultError:
    return ConnectionFaultError(
        "This computer has no GPIO pins OpenAVC can use. GPIO devices work "
        "only when OpenAVC runs on Linux.",
        code=INVALID_CONFIG,
    )


def support_missing() -> ConnectionFaultError:
    return ConnectionFaultError(
        "This system can't use GPIO pins because the python-periphery package "
        "is not installed. Install it with pip install python-periphery, then "
        "restart OpenAVC.",
        code=CLIENT_MISSING,
    )


def chip_fault(err_no: int | None, chip: str) -> ConnectionFaultError:
    """Opening the chip failed with ``err_no``."""
    if err_no in _MISSING:
        return ConnectionFaultError(
            f"There's no GPIO chip at {chip} on this computer. Check the GPIO "
            f"chip in Edit Device.",
            code=UNREACHABLE,
        )
    if err_no in _DENIED:
        return _denied(chip)
    return ConnectionFaultError(
        f"Can't open the GPIO chip at {chip}: {_os_words(err_no)}.", code=UNREACHABLE,
    )


def line_fault(err_no: int | None, chip: str, line: int) -> ConnectionFaultError:
    """Claiming ``line`` failed with ``err_no``."""
    if err_no == errno.EBUSY:
        return _busy(chip, line)
    if err_no == errno.EINVAL:
        return _unusable_line(chip, line)
    if err_no in _DENIED:
        return _denied(chip)
    if err_no in _MISSING:
        return chip_fault(err_no, chip)
    return ConnectionFaultError(
        f"Can't use GPIO line {line} on {chip}: {_os_words(err_no)}.", code=UNREACHABLE,
    )


def lost_sentence(chip: str, err: OSError) -> str:
    """The device card's sentence for a chip that was open and is gone (a
    USB IO board unplugged)."""
    return f"The GPIO chip at {chip} is no longer available ({_os_words(err.errno)})."


def bad_line(value: object) -> ConnectionFaultError:
    return ConnectionFaultError(
        f"GPIO line {value!r} isn't a line number. Line numbers are whole "
        f"numbers from 0 up.",
        code=INVALID_CONFIG,
    )


def bad_bias(value: object) -> ConnectionFaultError:
    return ConnectionFaultError(
        f"{value!r} isn't a pull setting a GPIO input takes. Use one of: "
        f"{', '.join(BIASES)}.",
        code=INVALID_CONFIG,
    )


def bad_seconds(value: object, what: str) -> ConnectionFaultError:
    return ConnectionFaultError(
        f"{value!r} isn't a usable {what}. Give a number of seconds, 0 or more.",
        code=INVALID_CONFIG,
    )


def simulator_unreachable(host: str, port: int, err: OSError) -> ConnectionFaultError:
    return ConnectionFaultError(
        f"Can't reach the simulator's GPIO server at {host}:{port} "
        f"({_os_words(err.errno)}). Stop simulation and start it again.",
        code=UNREACHABLE,
    )


def simulator_gone(chip: str, reason: str | None = None) -> ConnectionFaultError:
    return ConnectionFaultError(
        reason or f"The simulated GPIO chip at {chip} is not connected.",
        code=UNREACHABLE,
    )


def simulator_refusal(error: str, chip: str, line: int) -> ConnectionFaultError:
    """The simulator's GPIO server refused an ask with ``error``
    (``gpio_wire.ERRORS``), said as the computer's own refusal would be."""
    if error == "busy":
        return _busy(chip, line)
    if error == "no_line":
        return _unusable_line(chip, line)
    return ConnectionFaultError(
        f"GPIO line {line} was refused by the simulator ({error}).", code=UNREACHABLE,
    )


def _busy(chip: str, line: int) -> ConnectionFaultError:
    return ConnectionFaultError(
        f"GPIO line {line} on {chip} is in use by another program or another "
        f"device.",
        code=UNREACHABLE,
    )


def _unusable_line(chip: str, line: int) -> ConnectionFaultError:
    # The kernel answers both causes with the same errno, so both are said.
    return ConnectionFaultError(
        f"GPIO line {line} on {chip} can't be used. Either the chip has no line "
        f"{line}, or this computer uses it for something else, such as a serial "
        f"port. Check the line number in the device's settings.",
        code=INVALID_CONFIG,
    )


def _denied(chip: str) -> ConnectionFaultError:
    return ConnectionFaultError(
        f"OpenAVC isn't allowed to use the GPIO chip at {chip}. Give the "
        f"account OpenAVC runs as access to it (on most Linux systems, add it "
        f"to the gpio group), then restart OpenAVC.",
        code=UNREACHABLE,
    )


def _os_words(err_no: int | None) -> str:
    if err_no is None:
        return "no reason given"
    try:
        return os.strerror(err_no)
    except ValueError:
        return f"error {err_no}"
