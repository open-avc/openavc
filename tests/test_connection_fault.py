"""Unit tests for the shared connection-fault classifier.

Each test feeds a realistic ``last_error`` / exception (the strings OpenSSH,
the OS socket layer, and BaseDriver actually emit) and asserts the stable code
plus a sanity check on the human message. The classifier is transport-agnostic;
these cover every row of the taxonomy and the ordering rules that keep refused /
unreachable / no_response from shadowing each other.
"""

from __future__ import annotations

import asyncio
import errno
import sys

import pytest

from openavc.core.connection_fault import (
    AUTH_FAILED,
    CLIENT_MISSING,
    CONNECTION_REFUSED,
    HOST_KEY_REJECTED,
    INVALID_CONFIG,
    NO_RESPONSE,
    TLS_CERT_UNTRUSTED,
    TRANSPORT_DISCONNECTED,
    UNREACHABLE,
    ConnectionFaultError,
    classify_connection_fault,
    is_permanent_fault,
)



# Under an auth_failed fault the device page says what to do next (fix the
# credentials with Edit, then Reconnect), so the sentence says what the device
# refused and never where to fix it. The key fact stays: the page cannot say it.
AUTH_SENTENCE = (
    "The device refused the login. A device that signs in with a key needs "
    "the OpenAVC key installed on it."
)

def _wrap(outer_msg: str, cause: BaseException) -> BaseException:
    """Build a ConnectionError with a real ``__cause__`` chain, the way the
    transports wrap an OSError before it reaches the device manager."""
    try:
        try:
            raise cause
        except BaseException as c:
            raise ConnectionError(outer_msg) from c
    except ConnectionError as e:
        return e


# --- auth_failed -----------------------------------------------------------

def test_auth_failed_ssh_permission_denied():
    fault = classify_connection_fault(
        last_error="admin@169.254.100.100: Permission denied (publickey,password).",
        exc=ConnectionError(
            "[sw] No CLI prompt from 169.254.100.100 "
            "(admin@169.254.100.100: Permission denied (publickey,password).)"
        ),
        host="169.254.100.100", port=22, transport="ssh",
    )
    assert fault.code == AUTH_FAILED
    assert fault.message == AUTH_SENTENCE


def test_auth_failed_bare_permission_denied_tcp():
    # The device_manager scenario: a transport last_error of
    # "Permission denied" yields auth_failed.
    fault = classify_connection_fault(
        last_error="Permission denied", exc=None,
        host="10.0.0.5", port=23, transport="tcp",
    )
    assert fault.code == AUTH_FAILED


def test_auth_failed_password_authentication_failed():
    fault = classify_connection_fault(
        last_error="password authentication failed", exc=None,
        host="h", port=22, transport="ssh",
    )
    assert fault.code == AUTH_FAILED


def test_auth_failed_mqtt_connack_not_authorized():
    # MQTT CONNACK rc 5. The string also contains "connection refused", so this
    # guards that the auth check wins over the refused bucket (order matters).
    fault = classify_connection_fault(
        last_error="connection refused: not authorized", exc=None,
        host="10.0.0.5", port=36669, transport="mqtt",
    )
    assert fault.code == AUTH_FAILED


def test_auth_failed_mqtt_connack_bad_credentials():
    # MQTT CONNACK rc 4.
    fault = classify_connection_fault(
        last_error="connection refused: bad username or password", exc=None,
        host="10.0.0.5", port=36669, transport="mqtt",
    )
    assert fault.code == AUTH_FAILED


# --- connection_refused ----------------------------------------------------

def test_connection_refused_ssh_stderr():
    # Has both "connection refused" and the "connect to host" connect-phase
    # prefix; refused must win over unreachable.
    fault = classify_connection_fault(
        last_error="ssh: connect to host 169.254.100.100 port 2222: Connection refused",
        exc=ConnectionError("[sw] No CLI prompt from 169.254.100.100 (... Connection refused)"),
        host="169.254.100.100", port=2222, transport="ssh",
    )
    assert fault.code == CONNECTION_REFUSED
    assert "169.254.100.100:2222" in fault.message


def test_connection_refused_tcp_errno():
    exc = _wrap(
        "Failed to connect to 10.0.0.5:80: [Errno 111] Connection refused",
        ConnectionRefusedError(errno.ECONNREFUSED, "Connection refused"),
    )
    fault = classify_connection_fault(
        last_error="", exc=exc, host="10.0.0.5", port=80, transport="tcp",
    )
    assert fault.code == CONNECTION_REFUSED


def test_connection_refused_windows_phrasing():
    fault = classify_connection_fault(
        last_error="No connection could be made because the target machine "
                   "actively refused it",
        exc=None, host="10.0.0.5", port=80, transport="tcp",
    )
    assert fault.code == CONNECTION_REFUSED


# --- unreachable -----------------------------------------------------------

def test_unreachable_no_route():
    fault = classify_connection_fault(
        last_error="ssh: connect to host 10.0.0.9 port 22: No route to host",
        exc=None, host="10.0.0.9", port=22, transport="ssh",
    )
    assert fault.code == UNREACHABLE
    assert "10.0.0.9:22" in fault.message


@pytest.mark.parametrize("said", [
    "[Errno 60] Operation timed out",  # macOS
    "[Errno 110] Connection timed out",  # Linux
    "[WinError 121] The semaphore timeout period has expired",  # Windows
    "[WinError 10060] A connection attempt failed because the connected party "
    "did not properly respond after a period of time",  # Windows
])
def test_a_live_connection_the_socket_gave_up_on_reads_unreachable(said):
    # The socket's own check of an idle connection: its network died (a
    # switch, a cable) and nothing closed the connection, so the reader
    # fails with a timeout and no connect wrapper. The card says to check
    # the network, not the driver.
    fault = classify_connection_fault(
        last_error=said, exc=None, host="10.0.0.9", port=23, transport="tcp",
    )
    assert fault.code == UNREACHABLE
    assert fault.message == "Can't reach 10.0.0.9:23. Check the IP address and network."


def test_unreachable_ssh_connect_timeout():
    fault = classify_connection_fault(
        last_error="ssh: connect to host 10.0.0.9 port 22: Connection timed out",
        exc=ConnectionError("[sw] No CLI prompt from 10.0.0.9 (... Connection timed out)"),
        host="10.0.0.9", port=22, transport="ssh",
    )
    assert fault.code == UNREACHABLE


def test_unreachable_tcp_connect_timeout_empty_message():
    # A TCP connect timeout wraps an empty-str asyncio.TimeoutError — only the
    # connect wrapper + the timeout-in-chain distinguish it.
    exc = _wrap("Failed to connect to 10.0.0.9:80: ", asyncio.TimeoutError())
    fault = classify_connection_fault(
        last_error="", exc=exc, host="10.0.0.9", port=80, transport="tcp",
    )
    assert fault.code == UNREACHABLE


def test_unreachable_dns_failure():
    fault = classify_connection_fault(
        last_error="ssh: Could not resolve hostname switch.local: Name or service not known",
        exc=None, host="switch.local", port=22, transport="ssh",
    )
    assert fault.code == UNREACHABLE


def test_unreachable_network_unreachable_errno():
    exc = _wrap(
        "Failed to connect to 192.168.9.9:80: [Errno 101] Network is unreachable",
        OSError(errno.ENETUNREACH, "Network is unreachable"),
    )
    fault = classify_connection_fault(
        last_error="", exc=exc, host="192.168.9.9", port=80, transport="tcp",
    )
    assert fault.code == UNREACHABLE


def test_unreachable_windows_network_location_cannot_be_reached():
    # Windows, connecting from an adapter with no route to the device (Reach
    # devices through set to another network): the overlapped connect raises
    # errno EINVAL with the meaning only in winerror 1231.
    cause = OSError(errno.EINVAL, "The network location cannot be reached.")
    cause.winerror = 1231
    exc = _wrap(
        "Failed to connect to 192.168.4.58:4998: [WinError 1231] The network "
        "location cannot be reached. For information about network "
        "troubleshooting, see Windows Help",
        cause,
    )
    fault = classify_connection_fault(
        last_error="", exc=exc, host="192.168.4.58", port=4998, transport="tcp",
    )
    assert fault.code == UNREACHABLE
    assert "192.168.4.58:4998" in fault.message


# --- host_key_rejected -----------------------------------------------------

def test_host_key_rejected():
    fault = classify_connection_fault(
        last_error=(
            "@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@\n"
            "WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED!\n"
            "Host key verification failed."
        ),
        exc=ConnectionError("[sw] No CLI prompt from h (... Host key verification failed.)"),
        host="169.254.100.100", port=22, transport="ssh",
    )
    assert fault.code == HOST_KEY_REJECTED
    assert "host key" in fault.message.lower()


def test_host_key_rejected_beats_auth():
    # Even if a "permission denied" sneaks into the same blob, the host-key
    # signal (a possible MITM) wins.
    fault = classify_connection_fault(
        last_error="Host key verification failed.\nPermission denied (publickey).",
        exc=None, host="h", port=22, transport="ssh",
    )
    assert fault.code == HOST_KEY_REJECTED


# --- tls_cert_untrusted ----------------------------------------------------

def test_tls_cert_untrusted_self_signed_httpx_string():
    # The exact string httpx surfaces for a self-signed cert (captured live
    # from httpx 0.28 + OpenSSL 3), which HTTPClientTransport stashes as
    # last_error and the device manager feeds here.
    fault = classify_connection_fault(
        last_error=(
            "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: "
            "self-signed certificate (_ssl.c:1010)"
        ),
        exc=None, host="10.0.0.9", port=443, transport="http",
    )
    assert fault.code == TLS_CERT_UNTRUSTED
    assert "Verify SSL Certificate" in fault.message
    assert "10.0.0.9:443" in fault.message


@pytest.mark.parametrize("err", [
    "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: "
    "unable to get local issuer certificate (_ssl.c:1010)",
    "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: "
    "certificate has expired (_ssl.c:1010)",
])
def test_tls_cert_untrusted_other_verification_failures(err):
    fault = classify_connection_fault(
        last_error=err, exc=None, host="h", port=443, transport="http",
    )
    assert fault.code == TLS_CERT_UNTRUSTED


def test_tls_cert_untrusted_beats_generic_timeout_noise():
    # A cert-verify failure is a specific identity problem — it must not be
    # swallowed by the weak timeout/unreachable bucket if the blob also
    # mentions a timeout.
    fault = classify_connection_fault(
        last_error="certificate verify failed: self-signed certificate; connection timeout",
        exc=None, host="h", port=443, transport="http",
    )
    assert fault.code == TLS_CERT_UNTRUSTED


# --- no_response -----------------------------------------------------------

def test_no_platform_sentence_opens_with_connected():
    """Each of these is shown under the device card's Offline heading, where a
    sentence opening "Connected, but" contradicts the heading above it."""
    from openavc.core.connection_fault import _DEFAULT_MESSAGES, held_connection_fault
    from openavc.drivers.base import BaseDriver

    classified = classify_connection_fault(
        last_error="", exc=ConnectionError("no banner"), host="h", port=1,
        transport="tcp",
    )
    sentences = [
        *_DEFAULT_MESSAGES.values(), BaseDriver.HEALTH_FAULT_MESSAGE, classified.message,
        held_connection_fault().message,
    ]
    assert [s for s in sentences if s.lower().startswith("connected")] == []


def test_no_response_tcp_at_non_cli_port():
    # TCP socket opens fine; the CLI banner never arrives. The driver's
    # post-connect timeout must classify as no_response, not unreachable.
    exc = _wrap("[sw] No CLI prompt from 169.254.100.100", asyncio.TimeoutError())
    fault = classify_connection_fault(
        last_error="", exc=exc, host="169.254.100.100", port=80, transport="tcp",
    )
    assert fault.code == NO_RESPONSE
    assert "didn't respond as expected" in fault.message


def test_no_response_verify_failure():
    fault = classify_connection_fault(
        last_error="", exc=ConnectionError("Device at 10.0.0.5:80 is not responding"),
        host="10.0.0.5", port=80, transport="http",
    )
    assert fault.code == NO_RESPONSE


def test_no_response_does_not_shadow_refused_from_last_error():
    # HTTP verify failure: BaseDriver raises "is not responding", but the
    # transport stashed the real cause. Refused wins over no_response.
    fault = classify_connection_fault(
        last_error="Failed to connect to http://10.0.0.5:80/: [Errno 111] Connection refused",
        exc=ConnectionError("Device at 10.0.0.5:80 is not responding"),
        host="10.0.0.5", port=80, transport="http",
    )
    assert fault.code == CONNECTION_REFUSED


# --- client_missing --------------------------------------------------------

def test_client_missing_ssh_not_on_path():
    fault = classify_connection_fault(
        last_error="",
        exc=ConnectionError(
            "OpenSSH client ('ssh') not found on PATH. Install OpenSSH "
            "(bundled with Windows 10+/Linux/macOS) to use the SSH transport."
        ),
        host="h", port=22, transport="ssh",
    )
    assert fault.code == CLIENT_MISSING
    from openavc.system.os_programs import missing_program_sentence

    assert fault.message == missing_program_sentence()


# --- serial ----------------------------------------------------------------

def test_serial_open_failure_is_not_auth():
    # A serial "Permission denied" is an OS port-permission problem, never a
    # login failure — it must not classify as auth_failed.
    fault = classify_connection_fault(
        last_error="Failed to open serial port /dev/ttyUSB0: [Errno 13] Permission denied",
        exc=None, host="", port="/dev/ttyUSB0", transport="serial",
    )
    assert fault.code == UNREACHABLE
    assert "serial port" in fault.message
    assert "/dev/ttyUSB0" in fault.message


PERMISSION_DENIED = (
    "[Errno 13] could not open port /dev/ttyUSB0: [Errno 13] Permission denied: '/dev/ttyUSB0'"
)


class _SerialOpenError(Exception):
    """pyserial's SerialException carries the open's errno."""

    def __init__(self, err_no: int, text: str):
        super().__init__(text)
        self.errno = err_no


@pytest.fixture
def on_linux(monkeypatch):
    from openavc.updater import platform as platform_mod

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(platform_mod, "detect_deployment_type", lambda *a: platform_mod.DeploymentType.LINUX_PACKAGE)
    return platform_mod


def test_a_port_the_account_may_not_open_says_so_and_how_to_give_it_the_group(on_linux):
    fault = classify_connection_fault(
        last_error="", exc=_SerialOpenError(13, PERMISSION_DENIED),
        host="", port="/dev/ttyUSB0", transport="serial",
    )
    assert fault.code == UNREACHABLE
    assert fault.message == (
        "OpenAVC isn't allowed to open serial port /dev/ttyUSB0. Add the account OpenAVC "
        "runs as to the port's group (on most Linux systems: sudo usermod -aG dialout "
        "openavc), then restart OpenAVC."
    )


def test_in_docker_the_compose_file_is_where_the_group_goes(on_linux, monkeypatch):
    monkeypatch.setattr(
        on_linux, "detect_deployment_type", lambda *a: on_linux.DeploymentType.DOCKER,
    )
    fault = classify_connection_fault(
        last_error=PERMISSION_DENIED, exc=None, host="", port="/dev/ttyUSB0", transport="serial",
    )
    assert fault.message.startswith("OpenAVC isn't allowed to open serial port /dev/ttyUSB0.")
    assert "group_add" in fault.message


def test_on_windows_access_denied_is_a_port_another_program_holds(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    fault = classify_connection_fault(
        last_error="could not open port 'COM3': PermissionError(13, 'Access is denied.', None, 5)",
        exc=None, host="", port="COM3", transport="serial",
    )
    assert fault.code == UNREACHABLE
    assert fault.message == (
        "Can't open serial port COM3. Check the cable, the port path, and that no other "
        "program is using it."
    )


def test_serial_missing_port():
    fault = classify_connection_fault(
        last_error="could not open port 'COM7'", exc=None,
        host="", port="COM7", transport="serial",
    )
    assert fault.code == UNREACHABLE
    assert "COM7" in fault.message


def test_serial_unknown_drop_is_generic():
    fault = classify_connection_fault(
        last_error="", exc=None, host="", port="COM3", transport="serial",
    )
    assert fault.code == TRANSPORT_DISCONNECTED


# --- fallback --------------------------------------------------------------

def test_fallback_unexplained_drop():
    fault = classify_connection_fault(
        last_error="", exc=None, host="10.0.0.5", port=23, transport="tcp",
    )
    assert fault.code == TRANSPORT_DISCONNECTED
    assert fault.message


def test_fallback_unrecognized_error():
    fault = classify_connection_fault(
        last_error="something weird happened", exc=None,
        host="10.0.0.5", port=23, transport="tcp",
    )
    assert fault.code == TRANSPORT_DISCONNECTED


def test_an_ssh_session_the_device_stopped_answering_is_a_drop():
    # ssh's keep-alive giving up on a session that was up. Its "not
    # responding" must not read as a device that never spoke the protocol.
    fault = classify_connection_fault(
        last_error=(
            "Warning: Permanently added '[10.0.0.5]:22' (ED25519) to the list "
            "of known hosts.\nTimeout, server 10.0.0.5 not responding."
        ),
        exc=None, host="10.0.0.5", port=22, transport="ssh",
    )
    assert fault.code == TRANSPORT_DISCONNECTED


# --- ssh and the device share no algorithm ----------------------------------
# The lines are OpenSSH 10.2's own, captured against a listener offering only
# these algorithms. Each kind names the ssh option that adds to the client's
# list, and none heals by retrying.

@pytest.mark.parametrize("kind, offer, option, names", [
    ("key exchange method", "diffie-hellman-group-exchange-sha1",
     "KexAlgorithms=+diffie-hellman-group-exchange-sha1", "key exchange methods"),
    ("host key type", "ssh-dss", "HostKeyAlgorithms=+ssh-dss", "host key types"),
    ("cipher", "aes128-cbc,3des-cbc", "Ciphers=+aes128-cbc,3des-cbc", "ciphers"),
    ("MAC", "hmac-md5,hmac-sha1-96", "MACs=+hmac-md5,hmac-sha1-96", "MACs"),
])
def test_no_algorithm_in_common_names_the_option_that_allows_one(kind, offer, option, names):
    fault = classify_connection_fault(
        last_error=(
            f"Unable to negotiate with 10.0.0.5 port 22: no matching {kind} "
            f"found. Their offer: {offer}"
        ),
        exc=None, host="10.0.0.5", port=22, transport="ssh",
    )
    assert fault.code == INVALID_CONFIG
    assert is_permanent_fault(fault.code)
    assert f"add {option} to SSH options in Edit Device" in fault.message
    assert "only offers older SSH encryption settings" in fault.message
    assert f"({names}: " in fault.message
    assert ", ".join(offer.split(",")) in fault.message


def test_no_algorithm_in_common_wins_over_the_verify_steps_not_responding():
    fault = classify_connection_fault(
        last_error=(
            "Unable to negotiate with 10.0.0.5 port 22: no matching MAC found. "
            "Their offer: hmac-sha1"
        ),
        exc=ConnectionError("Device at 10.0.0.5:22 is not responding"),
        host="10.0.0.5", port=22, transport="ssh",
    )
    assert fault.code == INVALID_CONFIG


def test_a_negotiation_line_of_another_shape_still_stops_the_retries():
    fault = classify_connection_fault(
        last_error=(
            "Unable to negotiate with 10.0.0.5 port 22: no matching compression "
            "method found. Their offer: zlib"
        ),
        exc=None, host="10.0.0.5", port=22, transport="ssh",
    )
    assert fault.code == INVALID_CONFIG
    assert "have nothing in common" in fault.message


# The three shapes OpenSSH 10.2 printed for an option it would not take: an
# unknown keyword, an algorithm it does not know, and one it no longer has.
@pytest.mark.parametrize("line, quoted", [
    ("command-line: line 0: Bad configuration option: acmesetting",
     "Bad configuration option: acmesetting."),
    ("command-line line 0: Bad SSH2 MAC spec '+hmac-acme'.",
     "Bad SSH2 MAC spec '+hmac-acme'."),
    ("command-line line 0: Bad key types '+ssh-dss'.", "Bad key types '+ssh-dss'."),
])
def test_an_option_ssh_refuses_is_quoted_and_stops_the_retries(line, quoted):
    fault = classify_connection_fault(
        last_error=line, exc=ConnectionError("Device at 10.0.0.5:22 is not responding"),
        host="10.0.0.5", port=22, transport="ssh",
    )
    assert fault.code == INVALID_CONFIG
    assert f"can't use one of this device's SSH options: {quoted} Fix or remove it" in fault.message


# --- endpoint rendering ----------------------------------------------------

def test_endpoint_degrades_without_host():
    fault = classify_connection_fault(
        last_error="Connection refused", exc=None, host="", port=None, transport="tcp",
    )
    assert fault.code == CONNECTION_REFUSED
    assert "the device" in fault.message


# --- typed ConnectionFaultError (drivers declare the code explicitly) --------


def test_typed_fault_wins_over_contradicting_strings():
    """A typed code beats the string tables: the message here contains
    'operation timed out' (a strong-unreachable signature checked before
    no_response), but the driver said no_response — no_response it is."""
    exc = ConnectionFaultError(
        "Device went silent (The read operation timed out)", code=NO_RESPONSE
    )
    fault = classify_connection_fault(
        last_error="", exc=exc, host="10.0.0.9", port=80, transport="http",
    )
    assert fault.code == NO_RESPONSE
    assert "went silent" in fault.message


def test_typed_fault_honored_through_cause_chain():
    """Transports wrap driver errors — a typed fault buried in __cause__ is
    still honored, and its own message (not the wrapper's) is surfaced."""
    exc = _wrap(
        "Failed to connect to device",
        ConnectionFaultError("Login rejected by the device", code=AUTH_FAILED),
    )
    fault = classify_connection_fault(
        last_error="", exc=exc, host="pdu.local", port=23, transport="tcp",
    )
    assert fault.code == AUTH_FAILED
    assert fault.message == "Login rejected by the device"


def test_typed_fault_empty_message_uses_taxonomy_default():
    exc = ConnectionFaultError(code=AUTH_FAILED)
    fault = classify_connection_fault(
        last_error="", exc=exc, host="h", port=23, transport="tcp",
    )
    assert fault.code == AUTH_FAILED
    assert fault.message == AUTH_SENTENCE


def test_invalid_config_typed_fault_surfaces_verbatim():
    """A bad-serial-setting ValueError, typed as invalid_config, keeps its
    actionable message instead of being classified as a transient disconnect."""
    exc = _wrap(
        "reconnect wrapper",
        ConnectionFaultError(
            "Invalid serial settings for /dev/ttyUSB0: Not a valid parity: 'X'. "
            "Check the baud rate, parity, data bits, and stop bits.",
            code=INVALID_CONFIG,
        ),
    )
    fault = classify_connection_fault(
        last_error="not a valid parity", exc=exc,
        host="", port="/dev/ttyUSB0", transport="serial",
    )
    assert fault.code == INVALID_CONFIG
    assert "parity" in fault.message.lower()


def test_invalid_config_default_message():
    exc = ConnectionFaultError(code=INVALID_CONFIG)
    fault = classify_connection_fault(
        last_error="", exc=exc, host="", port="COM7", transport="serial",
    )
    assert fault.code == INVALID_CONFIG
    assert "connection settings are invalid" in fault.message.lower()


def test_typed_fault_unknown_code_fails_at_construction():
    """A typo'd code must fail loudly at the raise site, not silently
    misclassify forever."""
    with pytest.raises(ValueError, match="Unknown connection-fault code"):
        ConnectionFaultError("boom", code="auth_failure")


def test_typed_fault_bridge_offline_not_declarable():
    """bridge_offline is assigned by the DeviceManager, never by a driver."""
    with pytest.raises(ValueError):
        ConnectionFaultError("x", code="bridge_offline")


# ── A device a running simulation could not simulate ────────────────────────
#
# A selected device without a simulator stays offline. Its remedy must work
# for ordinary drivers and protected manufacturer-owned equipment alike.

def test_no_simulator_fault_names_an_available_remedy():
    from openavc.core.connection_fault import NO_SIMULATOR, no_simulator_fault

    fault = no_simulator_fault()
    assert fault.code == NO_SIMULATOR
    assert "Stop simulation" in fault.message
    assert "_sim.py" not in fault.message
    assert "port" not in fault.message.lower()


def test_no_simulator_fault_does_not_require_a_driver_id():
    from openavc.core.connection_fault import no_simulator_fault

    message = no_simulator_fault().message
    assert "''" not in message and "  " not in message


def test_the_simulation_gap_wins_over_a_refused_socket():
    """The device really was refused, so every other signal is accurate and
    misleading at once. The gap has to be checked before them."""
    from openavc.core.connection_fault import NO_SIMULATOR, SimulatorCause, SimulatorGap
    from openavc.core.device_manager import DeviceManager
    from openavc.core.event_bus import EventBus
    from openavc.core.state_store import StateStore

    state = StateStore()
    manager = DeviceManager(state, EventBus())
    exc = ConnectionRefusedError(errno.ECONNREFUSED, "Connection refused")

    # Without the hook: the honest, unhelpful answer.
    assert manager._set_offline_reason("dev1", None, exc=exc) == CONNECTION_REFUSED

    manager.simulation_gap = lambda device_id: SimulatorGap("acme_widget", SimulatorCause.MISSING)
    assert manager._set_offline_reason("dev1", None, exc=exc) == NO_SIMULATOR
    assert "stop simulation" in state.get("device.dev1.offline_detail").lower()


def test_a_simulated_device_is_left_to_the_normal_classifier():
    """The hook answers None for a device that did get a simulator, so a real
    fault inside a simulated bench still classifies normally."""
    from openavc.core.device_manager import DeviceManager
    from openavc.core.event_bus import EventBus
    from openavc.core.state_store import StateStore

    manager = DeviceManager(StateStore(), EventBus())
    manager.simulation_gap = lambda device_id: None
    exc = ConnectionRefusedError(errno.ECONNREFUSED, "Connection refused")
    assert manager._set_offline_reason("dev1", None, exc=exc) == CONNECTION_REFUSED


# --- transport/port disagreement ---------------------------------------------
#
# A driver offering both ssh and telnet declares Connection and Port as
# independent fields, so changing one leaves the other behind. The device then
# speaks the wrong protocol at a live port, times out, and the generic wording
# sends the reader off checking subnets and cabling. Found on real hardware
# (an MXnet switch left on port 22 after Connection was moved to tcp).

def test_telnet_on_the_ssh_port_names_both_fields():
    fault = classify_connection_fault(
        last_error="", exc=TimeoutError(), host="10.0.0.5", port=22,
        transport="tcp",
    )
    assert fault.code == INVALID_CONFIG
    assert "22" in fault.message
    assert "23" in fault.message
    # The point of the check: it must name the SETTINGS, not the network.
    assert "Connection" in fault.message
    assert "Port" in fault.message


def test_ssh_on_the_telnet_port_names_both_fields():
    fault = classify_connection_fault(
        last_error="", exc=TimeoutError(), host="10.0.0.5", port=23,
        transport="ssh",
    )
    assert fault.code == INVALID_CONFIG
    assert "23" in fault.message
    assert "22" in fault.message


def test_the_mismatch_is_permanent_so_the_retry_loop_stops():
    """Retrying cannot fix two fields that disagree; only a person can."""
    assert is_permanent_fault(INVALID_CONFIG)


@pytest.mark.parametrize("transport,port", [
    ("ssh", 22),
    ("tcp", 23),
    ("telnet", 23),
])
def test_matching_pairs_are_left_alone(transport, port):
    fault = classify_connection_fault(
        last_error="", exc=TimeoutError(), host="10.0.0.5", port=port,
        transport=transport,
    )
    assert fault.code != INVALID_CONFIG


@pytest.mark.parametrize("port", [80, 443, 4999, 24, None, "COM3"])
def test_ports_whose_protocol_is_not_universal_are_never_guessed_at(port):
    """Only 22 and 23 are safe to assume. A tcp driver may use any other port,
    and inventing a mismatch there would replace a true message with a wrong
    one."""
    fault = classify_connection_fault(
        last_error="", exc=TimeoutError(), host="10.0.0.5", port=port,
        transport="tcp",
    )
    assert fault.code != INVALID_CONFIG


def test_a_specific_failure_still_wins_over_the_mismatch_hint():
    """A refused port or a rejected login is its own story, even on port 22."""
    fault = classify_connection_fault(
        last_error="Connection refused", exc=ConnectionRefusedError(),
        host="10.0.0.5", port=22, transport="tcp",
    )
    assert fault.code == CONNECTION_REFUSED
