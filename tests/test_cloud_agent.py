"""
Tests for the OpenAVC Cloud Agent module.

Tests cover: crypto, protocol, handshake, session, sequencer,
heartbeat, state relay, command handler, and agent integration.
"""

import asyncio
import json

import pytest

from openavc.cloud.crypto import (
    hkdf_sha256,
    derive_auth_key,
    derive_signing_key,
    compute_hmac,
    verify_hmac,
    compute_auth_proof,
    verify_auth_proof,
    canonical_json,
    sign_message,
    verify_message_signature,
    generate_nonce,
    generate_system_key,
    hash_system_key,
)
from openavc.cloud.tool_declarations import declarations
from openavc.cloud.protocol import (
    PROTOCOL_VERSION, MIN_PROTOCOL_VERSION, SUPPORTED_PROTOCOL_VERSIONS,
    HELLO, CHALLENGE, AUTHENTICATE, SESSION_START,
    AUTH_FAILED, VERSION_MISMATCH, RESUME, RESUME_FROM,
    HEARTBEAT, STATE_BATCH, ALERT, SESSION_ROTATE, SESSION_INVALID, COMMAND,
    COMMAND_RESULT,
    HANDSHAKE_TYPES, UPSTREAM_TYPES, DOWNSTREAM_TYPES,
    MESSAGE_PRIORITY,
    build_hello, build_authenticate, build_resume,
    build_signed_message,
    UPSTREAM_PAYLOAD_BUILDERS,
    build_heartbeat_payload, build_state_batch_payload,
    build_pong_payload, build_command_result_payload,
    build_project_data_payload, build_device_commands_data_payload,
    build_cert_request_payload,
    parse_message, is_handshake_message,
    verify_steady_state_message, extract_payload,
    ProtocolError,
)
from openavc.cloud.handshake import Handshake, HandshakeResult, HandshakeError
from openavc.cloud.session import Session, SessionInvalid
from openavc.cloud.sequencer import Sequencer


# ===========================================================================
# Crypto Tests
# ===========================================================================


class TestCrypto:
    """Tests for openavc.cloud.crypto."""

    def test_hkdf_deterministic(self):
        """HKDF produces the same output for the same inputs."""
        ikm = b"test-key-material"
        salt = b"test-salt"
        info = b"test-info"
        key1 = hkdf_sha256(ikm, salt, info, 32)
        key2 = hkdf_sha256(ikm, salt, info, 32)
        assert key1 == key2
        assert len(key1) == 32

    def test_hkdf_different_info_different_keys(self):
        """Different info strings produce different keys."""
        ikm = b"test-key-material"
        salt = b"test-salt"
        key1 = hkdf_sha256(ikm, salt, b"info-a", 32)
        key2 = hkdf_sha256(ikm, salt, b"info-b", 32)
        assert key1 != key2

    def test_hkdf_different_salt_different_keys(self):
        """Different salts produce different keys."""
        ikm = b"test-key-material"
        key1 = hkdf_sha256(ikm, b"salt-a", b"info", 32)
        key2 = hkdf_sha256(ikm, b"salt-b", b"info", 32)
        assert key1 != key2

    def test_hkdf_variable_length(self):
        """HKDF can produce keys of different lengths."""
        ikm = b"test-key-material"
        key16 = hkdf_sha256(ikm, b"salt", b"info", 16)
        key32 = hkdf_sha256(ikm, b"salt", b"info", 32)
        key64 = hkdf_sha256(ikm, b"salt", b"info", 64)
        assert len(key16) == 16
        assert len(key32) == 32
        assert len(key64) == 64

    def test_derive_auth_key(self):
        """derive_auth_key produces a 32-byte key deterministically."""
        system_key = generate_system_key()
        system_id = "test-system-123"
        key1 = derive_auth_key(system_key, system_id)
        key2 = derive_auth_key(system_key, system_id)
        assert key1 == key2
        assert len(key1) == 32

    def test_derive_auth_key_different_ids(self):
        """Different system IDs produce different auth keys."""
        system_key = generate_system_key()
        key1 = derive_auth_key(system_key, "system-a")
        key2 = derive_auth_key(system_key, "system-b")
        assert key1 != key2

    def test_derive_signing_key(self):
        """derive_signing_key uses salt and session_id for uniqueness."""
        system_key = generate_system_key()
        salt = b"random-salt-bytes"
        key1 = derive_signing_key(system_key, salt, "session-1")
        key2 = derive_signing_key(system_key, salt, "session-2")
        assert key1 != key2  # Different session IDs
        assert len(key1) == 32

    def test_hmac_sign_verify(self):
        """HMAC signing and verification round-trip."""
        key = b"test-signing-key-32-bytes-long!!"
        message = b"hello world"
        sig = compute_hmac(key, message)
        assert verify_hmac(key, message, sig)

    def test_hmac_wrong_key_fails(self):
        """HMAC verification with wrong key fails."""
        key = b"correct-key"
        wrong_key = b"wrong-key!!"
        message = b"hello world"
        sig = compute_hmac(key, message)
        assert not verify_hmac(wrong_key, message, sig)

    def test_hmac_tampered_message_fails(self):
        """HMAC verification with tampered message fails."""
        key = b"test-signing-key"
        sig = compute_hmac(key, b"original message")
        assert not verify_hmac(key, b"tampered message", sig)

    def test_auth_proof_round_trip(self):
        """Challenge-response proof can be computed and verified."""
        system_key = generate_system_key()
        system_id = "test-system-456"
        auth_key = derive_auth_key(system_key, system_id)
        nonce = generate_nonce()
        timestamp = "2026-03-16T14:30:00.000Z"

        proof = compute_auth_proof(auth_key, nonce, system_id, timestamp)
        assert verify_auth_proof(auth_key, nonce, system_id, timestamp, proof)

    def test_auth_proof_wrong_nonce_fails(self):
        """Auth proof verification fails with wrong nonce."""
        system_key = generate_system_key()
        system_id = "test-system"
        auth_key = derive_auth_key(system_key, system_id)
        nonce = generate_nonce()
        timestamp = "2026-03-16T14:30:00.000Z"

        proof = compute_auth_proof(auth_key, nonce, system_id, timestamp)
        assert not verify_auth_proof(auth_key, "wrong-nonce", system_id, timestamp, proof)

    def test_canonical_json_sorted_keys(self):
        """Canonical JSON sorts keys."""
        obj1 = {"b": 2, "a": 1, "c": 3}
        obj2 = {"c": 3, "a": 1, "b": 2}
        assert canonical_json(obj1) == canonical_json(obj2)

    def test_canonical_json_no_whitespace(self):
        """Canonical JSON has no extra whitespace."""
        obj = {"key": "value", "num": 42}
        result = canonical_json(obj)
        assert b" " not in result
        assert b"\n" not in result

    def test_canonical_json_deterministic(self):
        """Canonical JSON is deterministic across calls."""
        obj = {"nested": {"b": 2, "a": 1}, "list": [3, 1, 2], "str": "hello"}
        assert canonical_json(obj) == canonical_json(obj)

    def test_sign_verify_message(self):
        """Message signing and verification round-trip."""
        key = hkdf_sha256(b"test-key", b"salt", b"info", 32)
        msg = {"type": "heartbeat", "ts": "2026-01-01T00:00:00Z", "seq": 1, "session": "tok", "payload": {}}
        sig = sign_message(key, msg)
        assert verify_message_signature(key, msg, sig)

    def test_sign_verify_message_with_sig_field(self):
        """verify_message_signature ignores the sig field in the message."""
        key = hkdf_sha256(b"test-key", b"salt", b"info", 32)
        msg = {"type": "heartbeat", "ts": "2026-01-01T00:00:00Z", "seq": 1, "session": "tok", "payload": {}}
        sig = sign_message(key, msg)
        msg["sig"] = sig
        assert verify_message_signature(key, msg, sig)

    @pytest.mark.parametrize(
        "sig", ["\u00e9" * 64, "\ud800", 12345, None],
        ids=["accented", "lone_surrogate", "number", "null"],
    )
    def test_signature_of_any_other_shape_is_refused(self, sig):
        """A signature the network sent that is not ASCII text is a wrong
        signature: refused, not a TypeError out of the message loop."""
        key = hkdf_sha256(b"test-key", b"salt", b"info", 32)
        msg = {"type": "heartbeat", "ts": "2026-01-01T00:00:00Z", "seq": 1, "session": "tok", "payload": {}}
        assert verify_message_signature(key, msg, sig) is False

    def test_generate_system_key(self):
        """System key is 64 bytes."""
        key = generate_system_key()
        assert len(key) == 64
        assert isinstance(key, bytes)

    def test_generate_nonce_uniqueness(self):
        """Generated nonces are unique."""
        nonces = {generate_nonce() for _ in range(100)}
        assert len(nonces) == 100

    def test_hash_system_key(self):
        """System key hash is a hex string."""
        key = generate_system_key()
        h = hash_system_key(key)
        assert len(h) == 64  # SHA-256 hex = 64 chars
        assert all(c in "0123456789abcdef" for c in h)


# ===========================================================================
# Protocol Tests
# ===========================================================================


class TestProtocol:
    """Tests for openavc.cloud.protocol."""

    def test_protocol_version(self):
        assert PROTOCOL_VERSION == 1

    def test_message_type_sets_no_overlap(self):
        """Upstream, downstream, and handshake types don't overlap."""
        assert not (UPSTREAM_TYPES & DOWNSTREAM_TYPES)
        assert not (UPSTREAM_TYPES & HANDSHAKE_TYPES)
        assert not (DOWNSTREAM_TYPES & HANDSHAKE_TYPES)

    def test_build_hello(self):
        msg = build_hello(
            system_id="sys-1", version="1.0", capabilities=["monitoring"],
            os_info="Linux", hardware="Pi", install={
                "deployment_mode": "appliance", "updates_itself": True, "artifact_kind": "package",
            },
        )
        assert msg["type"] == HELLO
        assert "ts" in msg
        assert msg["payload"]["protocol_version"] == PROTOCOL_VERSION
        assert msg["payload"]["system_id"] == "sys-1"
        assert msg["payload"]["capabilities"] == ["monitoring"]
        # The payload carries exactly what the cloud persists — no
        # speculative fields (hostname/project_name/python_version were
        # sent for years and never read).
        assert set(msg["payload"]) == {
            "protocol_version", "supported_versions", "system_id", "version",
            "capabilities", "os", "hardware", "deployment_mode",
            "updates_itself", "artifact_kind", "ai_tools",
        }
        assert msg["payload"]["ai_tools"] == declarations()
        # Handshake messages should NOT have seq/session/sig
        assert "seq" not in msg
        assert "session" not in msg
        assert "sig" not in msg

    def test_build_hello_advertises_supported_versions(self):
        """hello carries the full version range, not just the preferred one.

        The cloud needs the list to settle on a shared version; without it, it
        can only guess that the agent speaks exactly one.
        """
        msg = build_hello(
            system_id="sys-1", version="1.0", capabilities=[],
            os_info="Linux", hardware="Pi", install={
                "deployment_mode": "appliance", "updates_itself": True, "artifact_kind": "package",
            },
        )
        assert msg["payload"]["supported_versions"] == SUPPORTED_PROTOCOL_VERSIONS
        assert msg["payload"]["protocol_version"] in SUPPORTED_PROTOCOL_VERSIONS

    def test_supported_versions_span_min_to_preferred(self):
        """The advertised range is MIN..PROTOCOL inclusive, oldest first."""
        assert SUPPORTED_PROTOCOL_VERSIONS[0] == MIN_PROTOCOL_VERSION
        assert SUPPORTED_PROTOCOL_VERSIONS[-1] == PROTOCOL_VERSION
        assert MIN_PROTOCOL_VERSION <= PROTOCOL_VERSION
        assert SUPPORTED_PROTOCOL_VERSIONS == sorted(SUPPORTED_PROTOCOL_VERSIONS)

    def test_version_constants_match_the_cloud(self):
        """Mirrors openavc-cloud api/ws/protocol.py — a paired pin lives there.

        Diverge these and one side rejects a hello the other considers current.
        Bumping either is deliberate, with a written procedure; this is the
        tripwire that keeps it from happening by accident.
        """
        assert PROTOCOL_VERSION == 1
        assert MIN_PROTOCOL_VERSION == 1

    def test_build_authenticate(self):
        msg = build_authenticate("sys-1", "2026-01-01T00:00:00Z", "proof-hex")
        assert msg["type"] == AUTHENTICATE
        assert msg["payload"]["proof"] == "proof-hex"
        assert "sig" not in msg

    def test_build_resume(self):
        msg = build_resume(100, 5, "2026-01-01T00:00:00Z")
        assert msg["type"] == RESUME
        assert msg["payload"]["last_ack_seq"] == 100
        assert msg["payload"]["buffered_count"] == 5

    def test_build_signed_message(self):
        key = hkdf_sha256(b"key", b"salt", b"info", 32)
        msg = build_signed_message(HEARTBEAT, {"cpu": 10}, 1, "session-tok", key)
        assert msg["type"] == HEARTBEAT
        assert msg["seq"] == 1
        assert msg["session"] == "session-tok"
        assert "sig" in msg
        # Verify the signature
        assert verify_message_signature(key, msg, msg["sig"])

    def test_payload_builders_cover_every_upstream_type(self):
        """protocol.py is the payload contract: every steady-state upstream
        type has exactly one payload builder."""
        assert set(UPSTREAM_PAYLOAD_BUILDERS) == UPSTREAM_TYPES

    def test_result_shaped_builders_accept_nack_keywords(self):
        """Refusal NACKs are built generically from the request's typed
        result — every result-shaped builder must accept these keywords."""
        for result_type in (
            "command_result", "diagnostic_result", "ai_tool_result",
            "project_data", "device_commands_data",
        ):
            payload = UPSTREAM_PAYLOAD_BUILDERS[result_type](
                request_id="req-1", success=False, error="capability_disabled: x"
            )
            assert payload["request_id"] == "req-1"
            assert payload["success"] is False
            assert payload["error"] == "capability_disabled: x"

    def test_build_heartbeat_payload(self):
        payload = build_heartbeat_payload(
            uptime_seconds=3600, cpu_percent=12.3, memory_percent=34.1,
            disk_percent=22.7, device_count=5, devices_connected=4,
            devices_error=1, active_ws_clients=2, temperature_celsius=52.3,
        )
        assert payload["cpu_percent"] == 12.3
        assert payload["temperature_celsius"] == 52.3
        # No sensor → the key is omitted entirely
        no_temp = build_heartbeat_payload(
            uptime_seconds=0, cpu_percent=0, memory_percent=0,
            disk_percent=0, device_count=0, devices_connected=0,
            devices_error=0, active_ws_clients=0,
        )
        assert "temperature_celsius" not in no_temp

    def test_build_state_batch_payload(self):
        changes = [{"key": "device.proj.power", "value": "on", "ts": "..."}]
        assert build_state_batch_payload(changes) == {"changes": changes}
        # snapshot flag present only when set (first chunk of a session)
        assert build_state_batch_payload([], snapshot=True) == {
            "changes": [], "snapshot": True,
        }

    def test_build_pong_payload(self):
        assert build_pong_payload("nonce-123") == {"nonce": "nonce-123"}

    def test_build_command_result_payload(self):
        payload = build_command_result_payload("req-1", True, result="OK")
        assert payload == {
            "request_id": "req-1", "success": True, "result": "OK", "error": None,
        }

    def test_build_project_data_payload_shapes(self):
        """Success carries project_json and the revision it was read at;
        failure carries error — never both."""
        ok = build_project_data_payload("r1", True, project_json={"version": "0.7.0"})
        assert ok == {
            "request_id": "r1", "success": True,
            "project_json": {"version": "0.7.0"},
        }
        read = build_project_data_payload(
            "r1", True, project_json={"version": "0.7.0"}, revision="ab12cd34-3",
        )
        assert read == {
            "request_id": "r1", "success": True,
            "project_json": {"version": "0.7.0"}, "revision": "ab12cd34-3",
        }
        fail = build_project_data_payload("r1", False, error="not found")
        assert fail == {"request_id": "r1", "success": False, "error": "not found"}

    def test_build_device_commands_data_payload_shapes(self):
        ok = build_device_commands_data_payload("r1", True, devices=[{"id": "d1"}])
        assert ok == {
            "request_id": "r1", "success": True, "devices": [{"id": "d1"}],
        }
        fail = build_device_commands_data_payload("r1", False, error="boom")
        assert fail == {"request_id": "r1", "success": False, "error": "boom"}

    def test_build_cert_request_payload_shapes(self):
        """Empty payload asks for enrollment; csr_pem asks for issuance."""
        assert build_cert_request_payload() == {}
        assert build_cert_request_payload("PEM") == {"csr_pem": "PEM"}

    def test_parse_message_valid(self):
        raw = json.dumps({"type": "heartbeat", "ts": "...", "payload": {}})
        msg = parse_message(raw)
        assert msg["type"] == "heartbeat"

    def test_parse_message_bytes(self):
        raw = json.dumps({"type": "test"}).encode("utf-8")
        msg = parse_message(raw)
        assert msg["type"] == "test"

    def test_parse_message_invalid_json(self):
        with pytest.raises(ProtocolError, match="Invalid JSON"):
            parse_message("not json")

    def test_parse_message_missing_type(self):
        with pytest.raises(ProtocolError, match="missing 'type'"):
            parse_message(json.dumps({"payload": {}}))

    def test_parse_message_not_object(self):
        with pytest.raises(ProtocolError, match="JSON object"):
            parse_message(json.dumps([1, 2, 3]))

    def test_is_handshake_message(self):
        assert is_handshake_message({"type": HELLO})
        assert is_handshake_message({"type": CHALLENGE})
        assert is_handshake_message({"type": SESSION_START})
        assert not is_handshake_message({"type": HEARTBEAT})
        assert not is_handshake_message({"type": COMMAND})

    def test_verify_steady_state_missing_fields(self):
        key = b"x" * 32
        with pytest.raises(ProtocolError, match="missing 'seq'"):
            verify_steady_state_message({"type": "heartbeat", "session": "t", "sig": "s"}, key)

    def test_verify_steady_state_valid(self):
        key = hkdf_sha256(b"key", b"salt", b"info", 32)
        msg = build_signed_message(HEARTBEAT, {}, 1, "tok", key)
        assert verify_steady_state_message(msg, key)

    def test_verify_steady_state_bad_sig(self):
        key = hkdf_sha256(b"key", b"salt", b"info", 32)
        msg = build_signed_message(HEARTBEAT, {}, 1, "tok", key)
        msg["sig"] = "bad-signature"
        assert not verify_steady_state_message(msg, key)

    def test_extract_payload(self):
        assert extract_payload({"payload": {"x": 1}}) == {"x": 1}
        assert extract_payload({"type": "test"}) == {}

    def test_message_priority_ordering(self):
        """State batches should have lower priority than alerts."""
        assert MESSAGE_PRIORITY[STATE_BATCH] < MESSAGE_PRIORITY[ALERT]
        assert MESSAGE_PRIORITY[ALERT] < MESSAGE_PRIORITY[COMMAND_RESULT]


# ===========================================================================
# Handshake Tests
# ===========================================================================


class TestHandshake:
    """Tests for openavc.cloud.handshake."""

    def _make_handshake(self):
        system_key = generate_system_key()
        system_id = "test-system-id"
        return Handshake(
            system_id=system_id,
            system_key=system_key,
            version="1.0.0",
            capabilities=["monitoring"],
        ), system_key, system_id

    @pytest.mark.asyncio
    async def test_full_handshake(self):
        """Test the complete handshake flow with a mock server."""
        hs, system_key, system_id = self._make_handshake()
        auth_key = derive_auth_key(system_key, system_id)
        signing_salt = generate_nonce(32).encode("utf-8")  # raw bytes
        signing_salt_hex = signing_salt.hex()

        sent_messages = []
        recv_queue = asyncio.Queue()

        async def send(msg):
            sent_messages.append(msg)

        async def recv():
            return await recv_queue.get()

        # Mock server responses
        nonce = generate_nonce()
        challenge_msg = json.dumps({
            "type": CHALLENGE,
            "ts": "2026-01-01T00:00:00Z",
            "payload": {"nonce": nonce, "server_version": "1.0", "challenge_expires": "2026-12-31T00:00:00Z"},
        })

        session_start_msg = json.dumps({
            "type": SESSION_START,
            "ts": "2026-01-01T00:00:00Z",
            "payload": {
                "session_id": "session-123",
                "session_token": "token-abc",
                "signing_key_salt": signing_salt_hex,
                "session_expires": "2026-01-01T01:00:00Z",
                "enabled_capabilities": ["monitoring"],
                "config": {"heartbeat_interval": 60},
            },
        })

        await recv_queue.put(challenge_msg)
        await recv_queue.put(session_start_msg)

        result = await hs.perform(send, recv)

        # Verify hello was sent
        assert sent_messages[0]["type"] == HELLO
        assert sent_messages[0]["payload"]["system_id"] == system_id

        # Verify authenticate was sent
        assert sent_messages[1]["type"] == AUTHENTICATE
        auth_payload = sent_messages[1]["payload"]
        assert auth_payload["system_id"] == system_id
        # Verify the proof is valid
        assert verify_auth_proof(
            auth_key, nonce, system_id, auth_payload["timestamp"], auth_payload["proof"]
        )

        # Verify result
        assert isinstance(result, HandshakeResult)
        assert result.session_id == "session-123"
        assert result.session_token == "token-abc"
        assert result.enabled_capabilities == ["monitoring"]
        assert result.config["heartbeat_interval"] == 60
        assert len(result.signing_key) == 32

    async def _run_to_session_start(self, hs, session_payload):
        """Drive perform() through challenge -> session_start with the given payload."""
        recv_queue = asyncio.Queue()

        async def send(msg):
            pass

        await recv_queue.put(json.dumps({
            "type": CHALLENGE, "ts": "t", "payload": {"nonce": generate_nonce()},
        }))
        await recv_queue.put(json.dumps({
            "type": SESSION_START, "ts": "t", "payload": session_payload,
        }))
        return await hs.perform(send, recv_queue.get)

    @pytest.mark.asyncio
    async def test_handshake_rejects_incompatible_cloud_version(self):
        """A session_start advertising an unsupported cloud version fails closed."""
        hs, system_key, system_id = self._make_handshake()
        salt_hex = generate_nonce(32).encode("utf-8").hex()
        with pytest.raises(HandshakeError) as exc_info:
            await self._run_to_session_start(hs, {
                "protocol_version": PROTOCOL_VERSION + 1,
                "session_id": "s", "session_token": "tok",
                "signing_key_salt": salt_hex,
                "enabled_capabilities": [], "config": {},
            })
        assert exc_info.value.reason == "version_mismatch"

    @pytest.mark.asyncio
    async def test_handshake_accepts_matching_cloud_version(self):
        """A session_start advertising our version completes the handshake."""
        hs, system_key, system_id = self._make_handshake()
        salt_hex = generate_nonce(32).encode("utf-8").hex()
        result = await self._run_to_session_start(hs, {
            "protocol_version": PROTOCOL_VERSION,
            "session_id": "s", "session_token": "tok",
            "signing_key_salt": salt_hex,
            "enabled_capabilities": [], "config": {},
        })
        assert result.session_id == "s"

    @pytest.mark.asyncio
    async def test_handshake_accepts_older_agreed_cloud_version(self, monkeypatch):
        """A cloud that settles on an older version we speak is accepted.

        This is the whole point of negotiating: the cloud updates before the
        fleet does, so it has to be able to drop back to a version a fielded
        agent still speaks instead of rejecting it.

        Stands an agent up as if it preferred version 2 while still speaking 1,
        then hands it a session_start that settled on 1. Under the old
        exact-match rule that was a refused handshake.
        """
        import openavc.cloud.handshake as handshake_mod
        monkeypatch.setattr(
            handshake_mod, "SUPPORTED_PROTOCOL_VERSIONS", [1, 2], raising=False
        )
        monkeypatch.setattr(handshake_mod, "PROTOCOL_VERSION", 2, raising=False)
        hs, system_key, system_id = self._make_handshake()
        salt_hex = generate_nonce(32).encode("utf-8").hex()
        result = await self._run_to_session_start(hs, {
            "protocol_version": 1,
            "session_id": "s", "session_token": "tok",
            "signing_key_salt": salt_hex,
            "enabled_capabilities": [], "config": {},
        })
        assert result.session_id == "s"

    @pytest.mark.asyncio
    async def test_handshake_version_mismatch_carries_cloud_versions(self):
        """The cloud's supported list rides on the error, for the operator."""
        hs, _, _ = self._make_handshake()

        recv_queue = asyncio.Queue()
        await recv_queue.put(json.dumps({
            "type": VERSION_MISMATCH,
            "ts": "...",
            "payload": {"supported_versions": [4, 5], "message": "Update required"},
        }))

        with pytest.raises(HandshakeError) as exc_info:
            await hs.perform(lambda m: asyncio.sleep(0), recv_queue.get)

        assert exc_info.value.detail_versions == [4, 5]

    @pytest.mark.asyncio
    async def test_handshake_auth_failed(self):
        """Handshake raises HandshakeError on auth_failed."""
        hs, _, _ = self._make_handshake()

        recv_queue = asyncio.Queue()

        await recv_queue.put(json.dumps({
            "type": AUTH_FAILED,
            "ts": "...",
            "payload": {"reason": "unknown_system", "message": "System not found"},
        }))

        with pytest.raises(HandshakeError) as exc_info:
            await hs.perform(lambda m: asyncio.sleep(0), recv_queue.get)

        assert exc_info.value.reason == "unknown_system"

    @pytest.mark.asyncio
    async def test_handshake_version_mismatch(self):
        """Handshake raises HandshakeError on version_mismatch."""
        hs, _, _ = self._make_handshake()

        recv_queue = asyncio.Queue()
        await recv_queue.put(json.dumps({
            "type": VERSION_MISMATCH,
            "ts": "...",
            "payload": {"supported_versions": [2, 3], "message": "Update required"},
        }))

        with pytest.raises(HandshakeError) as exc_info:
            await hs.perform(lambda m: asyncio.sleep(0), recv_queue.get)

        assert exc_info.value.reason == "version_mismatch"

    @pytest.mark.asyncio
    async def test_handshake_timeout(self):
        """Handshake times out if server doesn't respond."""
        hs, _, _ = self._make_handshake()

        # recv that never returns
        async def slow_recv():
            await asyncio.sleep(999)
            return ""

        # Override timeout for test speed
        from openavc.cloud import handshake as hs_module
        orig_timeout = hs_module.HANDSHAKE_TIMEOUT
        hs_module.HANDSHAKE_TIMEOUT = 0.1

        try:
            with pytest.raises(HandshakeError) as exc_info:
                await hs.perform(lambda m: asyncio.sleep(0), slow_recv)
            assert exc_info.value.reason == "timeout"
        finally:
            hs_module.HANDSHAKE_TIMEOUT = orig_timeout

    @pytest.mark.asyncio
    async def test_resume_flow(self):
        """Test resume negotiation after reconnection."""
        hs, _, _ = self._make_handshake()

        sent = []
        recv_queue = asyncio.Queue()

        await recv_queue.put(json.dumps({
            "type": RESUME_FROM,
            "ts": "...",
            "payload": {"replay_from_seq": 50, "server_last_seen_seq": 100},
        }))

        replay_from = await hs.send_resume(
            send=lambda m: sent.append(m) or asyncio.sleep(0),
            recv=recv_queue.get,
            last_ack_seq=100,
            buffered_count=5,
            disconnected_at="2026-01-01T00:00:00Z",
        )

        assert replay_from == 50
        assert sent[0]["type"] == RESUME
        assert sent[0]["payload"]["last_ack_seq"] == 100


# ===========================================================================
# Session Tests
# ===========================================================================


class TestSession:
    """Tests for openavc.cloud.session."""

    def _make_session(self):
        system_key = generate_system_key()
        signing_key = derive_signing_key(system_key, b"salt", "session-1")
        return Session(
            session_id="session-1",
            session_token="token-abc",
            signing_key=signing_key,
            session_expires="2099-01-01T00:00:00Z",
            system_key=system_key,
        ), signing_key

    def test_sign_and_verify(self):
        """Session can sign and verify messages."""
        session, key = self._make_session()
        msg = {"type": "heartbeat", "ts": "...", "seq": 1, "payload": {}}
        signed = session.sign_outgoing(msg)
        assert "sig" in signed
        assert "session" in signed
        assert session.verify_incoming(signed)

    def test_verify_bad_sig_fails(self):
        """Verification fails with tampered signature."""
        session, _ = self._make_session()
        msg = {"type": "heartbeat", "ts": "...", "seq": 1, "payload": {}}
        signed = session.sign_outgoing(msg)
        signed["sig"] = "tampered"
        assert not session.verify_incoming(signed)

    def test_is_valid(self):
        session, _ = self._make_session()
        assert session.is_valid

    def test_is_valid_expired(self):
        """Expired session reports not valid."""
        system_key = generate_system_key()
        signing_key = derive_signing_key(system_key, b"salt", "s1")
        session = Session("s1", "tok", signing_key, "2020-01-01T00:00:00Z", system_key)
        assert not session.is_valid

    def test_invalidate(self):
        session, _ = self._make_session()
        assert session.is_valid
        session.invalidate()
        assert not session.is_valid

    def test_sign_after_invalidate_raises(self):
        session, _ = self._make_session()
        session.invalidate()
        with pytest.raises(SessionInvalid):
            session.sign_outgoing({"type": "test", "ts": "...", "seq": 1, "payload": {}})

    def test_session_rotate(self):
        """Session rotation updates token and signing key."""
        session, old_key = self._make_session()
        old_token = session.session_token

        new_salt = generate_nonce(32)
        rotate_msg = {
            "type": SESSION_ROTATE,
            "payload": {
                "new_session_token": "new-token-xyz",
                "new_signing_key_salt": new_salt,
                "new_session_expires": "2099-06-01T00:00:00Z",
                "switch_at_seq": 10,
            },
        }
        session.handle_session_rotate(rotate_msg)

        # Not rotated yet — switch_at_seq not reached
        assert session.session_token == old_token

        # Simulate reaching the rotation seq
        session.check_rotation(10)
        assert session.session_token == "new-token-xyz"
        assert session.signing_key != old_key

    def test_session_rotate_ignores_malformed_salt(self):
        """A malformed (non-hex) rotation salt is ignored — no uncaught
        exception, and no rotation is armed, so the agent stays on the working
        current key instead of diverging from the cloud."""
        session, _ = self._make_session()
        rotate_msg = {
            "type": SESSION_ROTATE,
            "payload": {
                "new_session_token": "new-token",
                "new_signing_key_salt": "not-hex-zz",
                "switch_at_seq": 5,
            },
        }
        session.handle_session_rotate(rotate_msg)  # must not raise
        assert session._pending_token is None  # nothing armed
        session.check_rotation(999)
        assert session.session_token == "token-abc"  # unchanged

    def test_session_rotate_ignores_missing_switch_at_seq(self):
        """A rotate without switch_at_seq is ignored, not silently armed as a
        rotation check_rotation can never apply (which would leave the agent on
        the old signing key while the cloud switches)."""
        session, _ = self._make_session()
        rotate_msg = {
            "type": SESSION_ROTATE,
            "payload": {
                "new_session_token": "new-token",
                "new_signing_key_salt": generate_nonce(32),
                # switch_at_seq intentionally omitted
            },
        }
        session.handle_session_rotate(rotate_msg)
        assert session._pending_token is None  # rotation not armed
        session.check_rotation(999)
        assert session.session_token == "token-abc"

    def test_is_valid_naive_expiry_fails_closed(self):
        """A timezone-naive expiry can't be compared to an aware now; treat the
        session as invalid rather than crashing the caller with a TypeError."""
        system_key = generate_system_key()
        signing_key = derive_signing_key(system_key, b"salt", "s1")
        session = Session("s1", "tok", signing_key, "2099-01-01T00:00:00", system_key)
        assert session.is_valid is False

    def test_is_valid_unparseable_expiry_fails_closed(self):
        """An unparseable expiry fails closed (was swallowed and treated valid)."""
        system_key = generate_system_key()
        signing_key = derive_signing_key(system_key, b"salt", "s1")
        session = Session("s1", "tok", signing_key, "not-a-timestamp", system_key)
        assert session.is_valid is False

    def test_handle_session_invalid(self):
        """session_invalid raises SessionInvalid."""
        session, _ = self._make_session()
        msg = {
            "type": SESSION_INVALID,
            "payload": {"reason": "duplicate_connection"},
        }
        with pytest.raises(SessionInvalid):
            session.handle_session_invalid(msg)
        assert not session.is_valid


# ===========================================================================
# Sequencer Tests
# ===========================================================================


class TestSequencer:
    """Tests for openavc.cloud.sequencer."""

    def test_assign_seq_increments(self):
        seq = Sequencer()
        msg1 = {"type": "heartbeat"}
        msg2 = {"type": "heartbeat"}
        s1 = seq.assign_seq(msg1)
        s2 = seq.assign_seq(msg2)
        assert s1 == 1
        assert s2 == 2
        assert msg1["seq"] == 1
        assert msg2["seq"] == 2

    def test_ack_removes_from_buffer(self):
        seq = Sequencer()
        seq.assign_seq({"type": "heartbeat"})
        seq.assign_seq({"type": "heartbeat"})
        seq.assign_seq({"type": "heartbeat"})
        assert seq.buffer_count == 3

        seq.handle_ack({"payload": {"last_seq": 2}})
        assert seq.buffer_count == 1
        assert seq.last_ack_seq == 2

    def test_ack_idempotent(self):
        """Acking the same seq twice is a no-op."""
        seq = Sequencer()
        seq.assign_seq({"type": "heartbeat"})
        seq.handle_ack({"payload": {"last_seq": 1}})
        seq.handle_ack({"payload": {"last_seq": 1}})
        assert seq.buffer_count == 0

    def test_validate_downstream_seq(self):
        seq = Sequencer()
        assert seq.validate_downstream_seq(1)
        assert seq.validate_downstream_seq(2)
        assert not seq.validate_downstream_seq(2)  # Duplicate
        assert not seq.validate_downstream_seq(1)  # Old

    def test_validate_downstream_seq_gap(self):
        """Gaps are accepted with a warning (server may skip)."""
        seq = Sequencer()
        assert seq.validate_downstream_seq(1)
        assert seq.validate_downstream_seq(5)  # Gap, but accepted
        assert seq.last_downstream_seq == 5

    def test_buffer_overflow_evicts_low_priority(self):
        """Buffer overflow evicts lowest-priority messages first."""
        seq = Sequencer(max_buffer_size=3)
        seq.assign_seq({"type": "alert"})         # priority 4
        seq.assign_seq({"type": "state_batch"})    # priority 0 (lowest)
        seq.assign_seq({"type": "command_result"})  # priority 5
        assert seq.buffer_count == 3

        # This should evict state_batch (priority 0)
        seq.assign_seq({"type": "heartbeat"})  # priority 2
        assert seq.buffer_count == 3  # Still 3 (overflow evicted one)

        # The state_batch (seq 2) should have been evicted
        remaining = seq.get_unacked_messages()
        types = [m["type"] for m in remaining]
        assert "state_batch" not in types

    def test_get_unacked_messages(self):
        seq = Sequencer()
        seq.assign_seq({"type": "heartbeat"})
        seq.assign_seq({"type": "alert"})
        msgs = seq.get_unacked_messages()
        assert len(msgs) == 2
        assert msgs[0]["type"] == "heartbeat"
        assert msgs[1]["type"] == "alert"

    def test_get_replay_messages(self):
        seq = Sequencer()
        seq.assign_seq({"type": "heartbeat"})  # seq 1
        seq.assign_seq({"type": "alert"})       # seq 2
        seq.assign_seq({"type": "heartbeat"})  # seq 3

        msgs = seq.get_replay_messages(2)
        assert len(msgs) == 2
        assert msgs[0]["seq"] == 2
        assert msgs[1]["seq"] == 3

    def test_reset_for_new_session(self):
        seq = Sequencer()
        seq.assign_seq({"type": "heartbeat"})
        seq.assign_seq({"type": "heartbeat"})
        assert seq.next_seq == 3

        seq.reset_for_new_session()
        # Buffer preserved for replay after reconnect, renumbered from 1
        assert [m["seq"] for m in seq.get_unacked_messages()] == [1, 2]
        assert seq.next_seq == 3
        assert seq.last_downstream_seq == 0
        assert seq.buffer_count == 2

    def test_clear_buffer(self):
        seq = Sequencer()
        seq.assign_seq({"type": "heartbeat"})
        assert seq.buffer_count == 1
        seq.clear_buffer()
        assert seq.buffer_count == 0


# ===========================================================================
# Heartbeat Tests
# ===========================================================================


class TestHeartbeat:
    """Tests for openavc.cloud.heartbeat."""

    @pytest.mark.asyncio
    async def test_collect_basic_metrics(self):
        """HeartbeatCollector returns expected fields even without psutil."""
        from openavc.core.state_store import StateStore
        from openavc.core.device_manager import DeviceManager
        from openavc.core.event_bus import EventBus
        from openavc.cloud.heartbeat import HeartbeatCollector

        state = StateStore()
        events = EventBus()
        devices = DeviceManager(state, events)
        collector = HeartbeatCollector(state, devices, ws_client_count_fn=lambda: 3)

        metrics = await collector.collect()
        assert "uptime_seconds" in metrics
        assert "cpu_percent" in metrics
        assert "memory_percent" in metrics
        assert "disk_percent" in metrics
        assert "device_count" in metrics
        assert "devices_connected" in metrics
        assert "devices_error" in metrics
        assert metrics["active_ws_clients"] == 3
        assert metrics["uptime_seconds"] >= 0

    @pytest.mark.asyncio
    async def test_uptime_is_the_system_uptime_not_the_agent_s(self):
        """The portal and the instance must not disagree about how long a room
        has been up.

        The collector is built when the CLOUD subsystem starts, so measuring
        from its own construction reported the agent's lifetime: 2h 4m at
        `/api/status` against 9m in the portal for the same box, minutes after
        pairing -- and the cloud figure reset on any agent restart while the
        room had not gone anywhere. It takes the engine's start time now.
        """
        import time

        from openavc.cloud.heartbeat import HeartbeatCollector
        from openavc.core.state_store import StateStore

        class FakeDevices:
            def list_devices(self):
                return []

        booted = time.monotonic() - 7440  # 2h 4m ago, the observed case
        collector = HeartbeatCollector(StateStore(), FakeDevices(), start_time=booted)

        metrics = await collector.collect()
        assert 7430 <= metrics["uptime_seconds"] <= 7450

    @pytest.mark.asyncio
    async def test_uptime_falls_back_to_now_without_a_start_time(self):
        """A caller with nothing better to offer still reports a sane figure
        rather than 1970. The engine always passes one."""
        from openavc.cloud.heartbeat import HeartbeatCollector
        from openavc.core.state_store import StateStore

        class FakeDevices:
            def list_devices(self):
                return []

        metrics = await HeartbeatCollector(StateStore(), FakeDevices()).collect()
        assert 0 <= metrics["uptime_seconds"] < 5

    def test_the_engine_hands_the_collector_its_own_clock(self):
        """The wiring is the whole fix, and it is one keyword argument that a
        later edit could drop without any test noticing -- the collector would
        go on reporting a plausible, wrong number.

        Pinned against the source rather than by starting an engine, because
        reaching this line needs a paired cloud config.
        """
        from pathlib import Path

        source = (
            Path(__file__).resolve().parents[1] / "openavc" / "core" / "runtime_services.py"
        ).read_text(encoding="utf-8")
        construction = source[source.index("heartbeat = HeartbeatCollector("):]
        construction = construction[: construction.index(")")]
        assert "start_time=self._start_time" in construction

    @pytest.mark.asyncio
    async def test_devices_error_counts_devices_kept_away_by_a_fault(self):
        """devices_error counts the devices whose presence word is offline:
        a fault is published (the device manager writes the word with it).
        A pause counts once it outlasts the hour it stays away on purpose.

        The metric used to read ``device.<id>.error``, a state key nothing
        writes (device errors are events), so it always reported 0 to the
        cloud even with faulting hardware.
        """
        import time

        from openavc.core.device_pause import HeldPause
        from openavc.core.device_presence import PAUSE_ON_PURPOSE_SECONDS
        from openavc.core.state_store import StateStore
        from openavc.cloud.heartbeat import HeartbeatCollector

        ids = ["proj", "amp", "cam", "screen", "dsp"]
        paused_since = {"screen": time.time()}

        class FakeDevices:
            def list_devices(self):
                return [{"id": device_id} for device_id in ids]

            def pause_held(self, device_id):
                since = paused_since.get(device_id)
                return None if since is None else HeldPause(since, "live_test")

        state = StateStore()
        # proj is faulted; amp reconnected; cam is asleep on purpose; screen is
        # paused for Live Test; dsp has published nothing yet.
        state.set_batch({
            "device.proj.offline_reason": "connection_refused", "device.proj.presence": "offline",
            "device.amp.offline_reason": None, "device.amp.presence": "online",
            "device.cam.presence": "asleep",
            "device.screen.presence": "paused",
        })

        collector = HeartbeatCollector(state, FakeDevices())
        metrics = await collector.collect()
        assert metrics["devices_error"] == 1
        assert metrics["device_count"] == 5

        paused_since["screen"] -= PAUSE_ON_PURPOSE_SECONDS + 1
        assert (await collector.collect())["devices_error"] == 2

    @pytest.mark.asyncio
    async def test_the_heartbeat_says_whether_this_system_is_notify_only(self):
        """A system set to notify-only declines the cloud's maintenance window,
        and until now said so only in its own log -- so the portal offered a
        fleet-wide auto policy and the operator watched one room quietly never
        take it. It rides the heartbeat rather than the hello because the
        setting is edited while the agent is connected, and a fact a portal
        page shows must not be a whole session stale."""
        from unittest.mock import patch

        from openavc.core.state_store import StateStore
        from openavc.cloud.heartbeat import HeartbeatCollector

        class FakeDevices:
            def list_devices(self):
                return []

        class _Cfg:
            def __init__(self, notify_only):
                self._notify_only = notify_only

            def get(self, section, key, default=None):
                if (section, key) == ("updates", "notify_only"):
                    return self._notify_only
                return default

        collector = HeartbeatCollector(StateStore(), FakeDevices())
        for setting in (True, False):
            with patch("openavc.system_config.get_system_config",
                       return_value=_Cfg(setting)):
                metrics = await collector.collect()
            # Both halves pinned: a system that is NOT notify-only has to say
            # so, or the cloud cannot tell it from one too old to answer.
            assert metrics["notify_only"] is setting

    def test_a_caller_that_did_not_read_the_setting_says_nothing_about_it(self):
        """The minimal heartbeat the agent sends without a collector never
        looks at system.json. Sending False there would assert the opposite of
        what a notify-only room is set to; a missing key is "has not said",
        which is what the cloud stores and shows nothing for."""
        payload = build_heartbeat_payload(
            uptime_seconds=0, cpu_percent=0, memory_percent=0, disk_percent=0,
            device_count=0, devices_connected=0, devices_error=0,
            active_ws_clients=0,
        )
        assert "notify_only" not in payload

        # And a value read as something other than a bool is still sent as one:
        # system.json is hand-editable and the cloud stores a boolean column.
        coerced = build_heartbeat_payload(
            uptime_seconds=0, cpu_percent=0, memory_percent=0, disk_percent=0,
            device_count=0, devices_connected=0, devices_error=0,
            active_ws_clients=0, notify_only="yes",
        )
        assert coerced["notify_only"] is True

    @pytest.mark.asyncio
    async def test_first_collect_reports_primed_cpu(self):
        """Constructing the collector primes psutil's CPU sampling.

        ``psutil.cpu_percent(interval=0)`` returns a meaningless 0.0 on its
        first-ever call (it measures the delta since the previous call), so
        without a priming call in __init__ the first heartbeat under-reports
        a busy CPU.
        """
        from unittest.mock import patch

        from openavc.core.state_store import StateStore
        from openavc.cloud import heartbeat as hb

        if not hb.HAS_PSUTIL:
            pytest.skip("psutil not installed")

        class FakeDevices:
            def list_devices(self):
                return []

        calls = []

        def fake_cpu_percent(interval=None):
            calls.append(interval)
            return 12.5

        with patch.object(hb.psutil, "cpu_percent", side_effect=fake_cpu_percent):
            collector = hb.HeartbeatCollector(StateStore(), FakeDevices())
            assert len(calls) == 1, "__init__ must take the throwaway priming reading"
            metrics = await collector.collect()
        assert metrics["cpu_percent"] == 12.5


# ===========================================================================
# Command Handler Tests
# ===========================================================================


class TestCommandHandler:
    """Tests for openavc.cloud.command_handler."""

    @pytest.mark.asyncio
    async def test_handle_device_command(self):
        """Command handler delegates device commands to DeviceManager."""
        from openavc.core.state_store import StateStore
        from openavc.core.event_bus import EventBus
        from openavc.core.device_manager import DeviceManager
        from openavc.cloud.command_handler import CommandHandler

        state = StateStore()
        events = EventBus()
        devices = DeviceManager(state, events)

        # Track what the agent sends
        sent_messages = []

        class MockAgent:
            _config = {"heartbeat_interval": 30}
            _connected = True
            _session = None

            async def send_message(self, msg_type, payload):
                sent_messages.append((msg_type, payload))

        agent = MockAgent()
        handler = CommandHandler(agent, devices, events)

        msg = {
            "type": "command",
            "payload": {
                "request_id": "req-1",
                "device_id": "projector1",
                "command": "power_on",
                "params": {},
                "user_id": "user-1",
                "user_name": "tech@integrator.com",
            },
        }

        await handler.handle(msg)

        # Should have sent a command_result (device doesn't exist, so error)
        assert len(sent_messages) == 1
        assert sent_messages[0][0] == COMMAND_RESULT
        assert sent_messages[0][1]["request_id"] == "req-1"

    @staticmethod
    def _restart_rig(monkeypatch, *, armed=True):
        """A command handler whose answers and restart exits land in one
        ordered list, the exit recorded instead of run."""
        from types import SimpleNamespace

        from openavc import restart
        from openavc.core.state_store import StateStore
        from openavc.core.event_bus import EventBus
        from openavc.core.device_manager import DeviceManager
        from openavc.cloud.command_handler import CommandHandler

        state = StateStore()
        events = EventBus()
        order: list = []

        class MockAgent:
            _config = {}

            async def send_message(self, msg_type, payload):
                order.append(("answer", payload))

        async def exit_after(wait, engine):
            order.append(("exit", wait))

        events.on("cloud.restart", lambda e, p: order.append(("cloud.restart", p["mode"])))
        monkeypatch.setattr(restart, "_exit_after", exit_after)
        if armed:
            restart.accept_restarts(SimpleNamespace(stopping=False))
        handler = CommandHandler(MockAgent(), DeviceManager(state, events), events)

        async def ask(mode, request_id="req-2"):
            payload = {"request_id": request_id, "user_id": "u1", "user_name": "admin"}
            if mode is not None:
                payload["mode"] = mode
            await handler.handle({"type": "restart", "payload": payload})
            for _ in range(3):
                await asyncio.sleep(0)

        return SimpleNamespace(ask=ask, order=order)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("mode, wait", [("graceful", 2), ("hard", 0), (None, 2)])
    async def test_handle_restart(self, monkeypatch, caplog, mode, wait):
        """The restart door decides; the answer goes out before the exit begins."""
        import logging

        rig = self._restart_rig(monkeypatch)
        with caplog.at_level(logging.WARNING, logger="openavc.main"):
            await rig.ask(mode)

        said = mode or "graceful"
        answer = rig.order[0]
        assert answer[0] == "answer"
        assert answer[1]["success"] is True
        assert answer[1]["result"] == f"Restart ({said}) initiated"
        assert ("exit", wait) in rig.order
        assert ("cloud.restart", said) in rig.order
        assert any(f"source=cloud, mode={said}" in m for m in caplog.messages)

    @pytest.mark.asyncio
    async def test_a_restart_in_a_mode_the_door_refuses_answers_why(self, monkeypatch):
        rig = self._restart_rig(monkeypatch)
        await rig.ask("Hard")

        assert rig.order == [("answer", {
            "request_id": "req-2", "success": False, "result": None,
            "error": "'Hard' is not a restart mode. Use graceful or hard.",
        })]

    @pytest.mark.asyncio
    async def test_a_second_restart_is_refused_while_the_first_is_under_way(self, monkeypatch):
        from openavc import restart

        rig = self._restart_rig(monkeypatch)
        held = asyncio.Event()

        async def exit_after(wait, engine):
            rig.order.append(("exit", wait))
            await held.wait()

        monkeypatch.setattr(restart, "_exit_after", exit_after)
        try:
            await rig.ask("graceful", "req-1")
            await rig.ask("graceful", "req-2")
        finally:
            held.set()

        second = rig.order[-1][1]
        assert (second["request_id"], second["success"]) == ("req-2", False)
        assert second["error"] == "A restart is already under way."
        assert [e for e in rig.order if e[0] == "exit"] == [("exit", 2)]

    @pytest.mark.asyncio
    async def test_a_restart_before_the_server_is_up_is_refused_not_lost(self, monkeypatch):
        """A restart that reaches the agent while the server is still starting
        is answered as refused, and the retry once it is up restarts it."""
        from types import SimpleNamespace

        from openavc import restart

        rig = self._restart_rig(monkeypatch, armed=False)
        await rig.ask("graceful", "req-1")
        assert rig.order == [("answer", {
            "request_id": "req-1", "success": False, "result": None,
            "error": "The server is still starting. Try the restart again once it is up.",
        })]

        restart.accept_restarts(SimpleNamespace(stopping=False))
        await rig.ask("graceful", "req-2")
        assert rig.order[1][1]["success"] is True
        assert ("exit", 2) in rig.order

    @pytest.mark.asyncio
    async def test_config_push_migrates_old_schema(self, tmp_path):
        """A config_push carrying an older-schema project is migrated to the
        current format before it's validated and saved — not persisted with
        stale field placement to be re-migrated only on the next disk reload."""
        import json
        from openavc.core.state_store import StateStore
        from openavc.core.event_bus import EventBus
        from openavc.core.device_manager import DeviceManager
        from openavc.cloud.command_handler import CommandHandler

        state = StateStore()
        events = EventBus()
        devices = DeviceManager(state, events)

        sent = []

        class MockAgent:
            async def send_message(self, msg_type, payload):
                sent.append((msg_type, payload))

        # Pre-existing on-disk project uses a distinct id, so we can tell the
        # pushed project actually replaced it (i.e. the save happened).
        project_path = tmp_path / "project.avc"
        project_path.write_text(
            json.dumps({"openavc_version": "0.7.0", "project": {"id": "old", "name": "Old"}}),
            encoding="utf-8",
        )

        applied = []

        # Mirror the seam contract: apply_project persists the pushed project
        # (the reconcile itself is pinned by the engine tests).
        async def apply_fn(project, **kwargs):
            from openavc.core.project_changes import ApplyOutcome
            from openavc.core.project_loader import save_project
            save_project(project_path, project)
            applied.append(kwargs)
            return ApplyOutcome("r-1")

        handler = CommandHandler(
            MockAgent(), devices, events,
            apply_fn=apply_fn, project_path=str(project_path),
        )

        # Push a 0.6.0-schema project; the current schema is 0.7.0.
        old_schema = {"openavc_version": "0.6.0", "project": {"id": "pushed", "name": "Room"}}
        await handler._handle_config_push(
            {"project_json": old_schema, "mode": "full_replace"}, "req-cfg", "tech@x.com",
        )

        saved = json.loads(project_path.read_text(encoding="utf-8"))
        # Migration ran before the save: the persisted version is the current
        # one. Read from CURRENT_VERSION rather than written out again, so a
        # format bump does not fail here for no reason.
        from openavc.core.project_migration import CURRENT_VERSION
        assert saved["openavc_version"] == CURRENT_VERSION, saved.get("openavc_version")
        # And the pushed project is what got saved (not the pre-existing one).
        assert saved["project"]["id"] == "pushed"
        # The push went through the seam — LOAD origin, no OCC check (a fleet
        # push wins by design, but the apply bumps + broadcasts so an open IDE
        # 409s instead of silently reverting it).
        from openavc.core.project_update import MigrationNotes
        # The push replaces the running project: what its migration changed
        # (nothing, here) becomes the notice for it. Its rollback copy and
        # backup are the door's to take (tests/test_config_push_takes_in.py).
        assert [(a["update_notes"], a["keep"].backup) for a in applied] == [
            (MigrationNotes(), "Before cloud config push"),
        ]
        assert sent and sent[-1][1]["success"] is True

    @pytest.mark.asyncio
    async def test_a_config_push_with_no_project_is_refused(self, tmp_path):
        """A config_push with no project_json changes nothing, so it is
        refused rather than answered success."""
        import json
        from openavc.core.state_store import StateStore
        from openavc.core.event_bus import EventBus
        from openavc.core.device_manager import DeviceManager
        from openavc.cloud.command_handler import CommandHandler

        state = StateStore()
        events = EventBus()
        devices = DeviceManager(state, events)

        sent = []

        class MockAgent:
            async def send_message(self, msg_type, payload):
                sent.append((msg_type, payload))

        project_path = tmp_path / "project.avc"
        project_path.write_text(
            json.dumps({"openavc_version": "0.7.0", "project": {"id": "p", "name": "P"}}),
            encoding="utf-8",
        )

        applied = []

        async def apply_fn(project, **kwargs):
            applied.append(kwargs)
            return 1

        handler = CommandHandler(
            MockAgent(), devices, events,
            apply_fn=apply_fn, project_path=str(project_path),
        )

        await handler._handle_config_push({"mode": "reload"}, "req-cfg2", "tech@x.com")

        assert applied == []
        assert sent[-1][1]["success"] is False
        assert sent[-1][1]["error"] == (
            "Not applied: the push carried no project. The previous project is still running."
        )

    @pytest.mark.parametrize("failure,says", [
        ("write", "Not applied: the project file could not be written. The disk is full. "
                  "Free up disk space and try again. The previous project is still running."),
        ("reconcile", "Not applied: the running system could not take the change. The "
                      "Programmer's Log has the details. The previous project is still running."),
    ])
    @pytest.mark.asyncio
    async def test_a_push_the_system_does_not_run_answers_not_applied(self, tmp_path, failure, says):
        """The apply failed, so the project before the push still runs and
        its file is as it was: the answer says the push was not applied and
        why, with no path on this system in it."""
        import errno
        import json
        from openavc.cloud.command_handler import CommandHandler
        from openavc.core.device_manager import DeviceManager
        from openavc.core.event_bus import EventBus

        from openavc.core.project_changes import ProjectNotAppliedError
        from openavc.core.project_loader import ProjectSaveError
        from openavc.core.state_store import StateStore

        sent = []

        class MockAgent:
            async def send_message(self, msg_type, payload):
                sent.append((msg_type, payload))

        project_path = tmp_path / "project.avc"
        project_path.write_text(
            json.dumps({"openavc_version": "0.7.0", "project": {"id": "old", "name": "Old"}}),
            encoding="utf-8",
        )

        async def apply_fn(project, **kwargs):
            # As the engine raises it: the change was put back.
            if failure == "write":
                cause = ProjectSaveError(OSError(errno.ENOSPC, "No space left on device", str(project_path)))
                raise ProjectNotAppliedError(cause) from cause
            raise ProjectNotAppliedError(RuntimeError(f"the reconcile failed at {project_path}"))

        events = EventBus()
        handler = CommandHandler(
            MockAgent(), DeviceManager(StateStore(), events), events,
            apply_fn=apply_fn, project_path=str(project_path),
        )
        await handler._handle_config_push(
            {"project_json": {"openavc_version": "0.7.0", "project": {"id": "pushed", "name": "Room"}},
             "mode": "full_replace"},
            "req-cfg3", "tech@x.com",
        )

        assert sent[-1][1]["success"] is False
        assert sent[-1][1]["error"] == says
        assert str(tmp_path) not in sent[-1][1]["error"]


# ===========================================================================
# State Relay Tests
# ===========================================================================


class TestStateRelay:
    """Tests for openavc.cloud.state_relay."""

    def test_on_state_change_batches(self):
        """State changes are collected into the top-tier batch."""
        from openavc.core.state_store import StateStore
        from openavc.cloud.state_relay import StateRelay

        state = StateStore()
        agent = type("MockAgent", (), {"_config": {}})()
        relay = StateRelay(agent, state)

        relay._on_state_change("device.proj.power", None, "on", "driver")
        relay._on_state_change("var.room_active", False, True, "ws")

        # Both keys are top-level (3-segment device key + var key) so they
        # land in the fast tier — child/low buckets stay empty.
        top = relay._batches["top"]
        assert len(top) == 2
        assert top[0]["key"] == "device.proj.power"
        assert top[0]["value"] == "on"
        assert top[1]["key"] == "var.room_active"
        assert top[1]["value"] is True
        assert relay._batches["child"] == []
        assert relay._batches["low"] == []

    def test_skips_cloud_internal_state(self):
        """Cloud-internal state keys are not relayed."""
        from openavc.core.state_store import StateStore
        from openavc.cloud.state_relay import StateRelay

        state = StateStore()
        agent = type("MockAgent", (), {"_config": {}})()
        relay = StateRelay(agent, state)

        relay._on_state_change("system.cloud.connected", None, True, "system")
        assert all(len(b) == 0 for b in relay._batches.values())

    def test_skips_isc_state(self):
        """ISC remote state is not relayed (prevents echo loops)."""
        from openavc.core.state_store import StateStore
        from openavc.cloud.state_relay import StateRelay

        state = StateStore()
        agent = type("MockAgent", (), {"_config": {}})()
        relay = StateRelay(agent, state)

        relay._on_state_change("isc.peer1.status", None, "online", "isc")
        assert all(len(b) == 0 for b in relay._batches.values())

    def test_format_ts(self):
        """Timestamp formatting produces ISO 8601 with Z suffix."""
        from openavc.cloud.state_relay import StateRelay

        ts = 1711724400.123  # Fixed epoch
        formatted = StateRelay._format_ts(ts)
        assert formatted.endswith("Z")
        assert "T" in formatted

    @pytest.mark.asyncio
    async def test_start_stop_lifecycle(self):
        """Start subscribes to state, stop unsubscribes."""
        from openavc.core.state_store import StateStore
        from openavc.core.event_bus import EventBus
        from openavc.cloud.state_relay import StateRelay

        state = StateStore()
        events = EventBus()
        state.set_event_bus(events)

        sent = []

        class MockAgent:
            _config = {"state_batch_interval": 0.1, "state_batch_max_size": 500}
            async def send_message(self, msg_type, payload):
                sent.append((msg_type, payload))

        relay = StateRelay(MockAgent(), state)
        await relay.start()

        # Trigger a state change
        state.set("var.test", 42, source="test")

        # Wait for flush
        await asyncio.sleep(0.3)

        await relay.stop()

        # First message is the initial snapshot (empty, with snapshot flag),
        # followed by at least one incremental batch with the state change.
        assert len(sent) >= 2
        assert sent[0][0] == STATE_BATCH
        assert sent[0][1].get("snapshot") is True

        # Find the incremental batch containing our state change
        all_changes = []
        for msg_type, payload in sent[1:]:
            assert msg_type == STATE_BATCH
            all_changes.extend(payload.get("changes", []))
        assert any(c["key"] == "var.test" and c["value"] == 42 for c in all_changes)


# ===========================================================================
# Agent Throttle Cleanup Tests
# ===========================================================================


class TestAgentThrottle:
    """Tests for CloudAgent throttle handling."""

    @pytest.mark.asyncio
    async def test_unthrottle_removes_entry(self):
        """_unthrottle releases the event and removes all per-type tracking."""
        from openavc.cloud.agent import CloudAgent

        # Create a minimal agent instance without actually connecting
        agent = CloudAgent.__new__(CloudAgent)
        agent._throttles = {}
        agent._throttle_tasks = {}
        agent._throttle_deadlines = {}
        agent._connected = False  # nothing held is sent

        # Manually set up a throttle entry
        event = asyncio.Event()
        event.clear()
        agent._throttles["state_batch"] = event
        agent._throttle_deadlines["state_batch"] = 0.0

        # Run _unthrottle with a very short delay
        await agent._unthrottle("state_batch", 0.01)

        # Entry should be removed and the event released
        assert "state_batch" not in agent._throttles
        assert "state_batch" not in agent._throttle_deadlines
        assert event.is_set()


# ===========================================================================
# Capability Gating (A23) — Agent drops downstream messages whose required
# capability wasn't negotiated in session_start.enabled_capabilities. The
# protocol: "If `tunnel` is not enabled, the agent does not listen for
# `tunnel_open` messages." Same intent for `diagnostic`.
# ===========================================================================


class TestAgentCapabilityGating:
    """Tests for CloudAgent._handle_message capability gating."""

    def _make_agent(self, enabled_capabilities: list[str]):
        """Build a minimal CloudAgent for dispatch testing."""
        from openavc.cloud.agent import CloudAgent

        from openavc.cloud.in_flight import InFlight

        agent = CloudAgent.__new__(CloudAgent)
        agent._session = None  # Skip signature verification path
        agent._connected = False  # Refusal NACKs are held, never sent
        agent._stopping = False
        agent._in_flight = InFlight(agent.send_message)
        agent._enabled_capabilities = enabled_capabilities

        # Spy handlers — record calls without actually doing anything
        class Spy:
            def __init__(self):
                self.called = False

            def start_open(self, msg):
                self.called = "tunnel_open"

            async def handle_tunnel_close(self, msg):
                self.called = "tunnel_close"

            async def handle(self, msg):
                # CommandHandler dispatch covers diagnostic alongside command/config_push
                self.called = msg.get("type")

        agent._tunnel_handler = Spy()
        agent._command_handler = Spy()
        agent._ai_tool_handler = None
        return agent

    @pytest.mark.asyncio
    async def test_tunnel_open_dropped_when_capability_missing(self):
        """tunnel_open is silently dropped if 'tunnel' isn't in enabled_capabilities."""
        agent = self._make_agent(enabled_capabilities=["monitoring"])
        await agent._handle_message({"type": "tunnel_open", "payload": {"tunnel_id": "t1"}})
        assert agent._tunnel_handler.called is False

    @pytest.mark.asyncio
    async def test_tunnel_open_dispatched_when_capability_enabled(self):
        """tunnel_open reaches the handler when 'tunnel' is enabled."""
        agent = self._make_agent(enabled_capabilities=["monitoring", "tunnel"])
        await agent._handle_message({"type": "tunnel_open", "payload": {"tunnel_id": "t1"}})
        assert agent._tunnel_handler.called == "tunnel_open"

    @pytest.mark.asyncio
    async def test_tunnel_close_dropped_when_capability_missing(self):
        """tunnel_close is dropped without 'tunnel'."""
        agent = self._make_agent(enabled_capabilities=[])
        await agent._handle_message({"type": "tunnel_close", "payload": {"tunnel_id": "t1"}})
        assert agent._tunnel_handler.called is False

    @pytest.mark.asyncio
    async def test_diagnostic_dropped_when_capability_missing(self):
        """diagnostic is dropped without 'diagnostics' even though it routes through command_handler."""
        agent = self._make_agent(enabled_capabilities=["monitoring", "remote_access"])
        await agent._handle_message({
            "type": "diagnostic",
            "payload": {"request_id": "r1", "action": "ping", "target": "1.2.3.4"},
        })
        assert agent._command_handler.called is False

    @pytest.mark.asyncio
    async def test_diagnostic_dispatched_when_capability_enabled(self):
        """diagnostic reaches command_handler when 'diagnostics' is enabled."""
        agent = self._make_agent(enabled_capabilities=["diagnostics"])
        await agent._handle_message({
            "type": "diagnostic",
            "payload": {"request_id": "r1", "action": "ping", "target": "1.2.3.4"},
        })
        await agent._in_flight.settle()
        assert agent._command_handler.called == "diagnostic"

    @pytest.mark.asyncio
    async def test_command_dropped_when_remote_access_missing(self):
        """Command is gated on 'remote_access' — dropped when it's missing."""
        agent = self._make_agent(enabled_capabilities=["monitoring"])
        await agent._handle_message({
            "type": "command",
            "payload": {"request_id": "r1", "device_id": "d1", "command": "noop"},
        })
        assert agent._command_handler.called is False

    @pytest.mark.asyncio
    async def test_command_dispatched_when_remote_access_enabled(self):
        """Command reaches the handler when 'remote_access' is enabled."""
        agent = self._make_agent(enabled_capabilities=["monitoring", "remote_access"])
        await agent._handle_message({
            "type": "command",
            "payload": {"request_id": "r1", "device_id": "d1", "command": "noop"},
        })
        await agent._in_flight.settle()
        assert agent._command_handler.called == "command"

    @pytest.mark.asyncio
    async def test_config_push_and_restart_gated_on_remote_access(self):
        """config_push and restart are also gated on 'remote_access'."""
        # Without remote_access: both dropped.
        agent = self._make_agent(enabled_capabilities=["monitoring"])
        await agent._handle_message({"type": "config_push", "payload": {"request_id": "r1"}})
        assert agent._command_handler.called is False
        await agent._handle_message({"type": "restart", "payload": {"request_id": "r2"}})
        assert agent._command_handler.called is False

        # With remote_access: both dispatched.
        agent = self._make_agent(enabled_capabilities=["remote_access"])
        await agent._handle_message({"type": "config_push", "payload": {"request_id": "r1"}})
        await agent._in_flight.settle()
        assert agent._command_handler.called == "config_push"
        await agent._handle_message({"type": "restart", "payload": {"request_id": "r2"}})
        await agent._in_flight.settle()
        assert agent._command_handler.called == "restart"

    def test_capability_map_vocabulary_matches_default(self):
        """The capability names in _CAPABILITY_GATED must come from DEFAULT_CAPABILITIES.

        Regression for A44: cloud and agent must agree on the capability vocabulary,
        otherwise capability gating silently blocks everything.
        """
        from openavc.cloud.agent import DEFAULT_CAPABILITIES, _CAPABILITY_GATED

        for required in _CAPABILITY_GATED.values():
            assert required in DEFAULT_CAPABILITIES, (
                f"Gated capability '{required}' not in DEFAULT_CAPABILITIES "
                f"({DEFAULT_CAPABILITIES}) — vocabulary drift"
            )

    def test_software_update_gated_on_fleet_update(self):
        """A59: software_update is gated on the 'fleet_update' capability so a
        cloud with features_disabled=['fleet_update'] can disable updates."""
        from openavc.cloud.agent import _CAPABILITY_GATED
        assert _CAPABILITY_GATED.get("software_update") == "fleet_update"

    @pytest.mark.asyncio
    async def test_software_update_dropped_when_fleet_update_missing(self):
        """A59: software_update with fleet_update missing from
        enabled_capabilities is silently dropped, even if the message
        otherwise looks valid."""
        agent = self._make_agent(enabled_capabilities=["monitoring", "tunnel"])
        await agent._handle_message({
            "type": "software_update",
            "payload": {"target_version": "1.2.3"},
        })
        assert agent._command_handler.called is False

    @pytest.mark.asyncio
    async def test_software_update_dispatched_when_fleet_update_enabled(self):
        """A59: software_update reaches the command handler when fleet_update
        is enabled."""
        agent = self._make_agent(
            enabled_capabilities=["monitoring", "fleet_update"]
        )
        await agent._handle_message({
            "type": "software_update",
            "payload": {"request_id": "r1", "target_version": "1.2.3"},
        })
        await agent._in_flight.settle()
        assert agent._command_handler.called == "software_update"


# ===========================================================================
# NACK on refused dispatch — a capability-gated or subsystem-missing request
# is answered with its own typed failure result (command_result, project_data,
# diagnostic_result, ai_tool_result, tunnel_failed) so the cloud resolves the
# pending operation immediately instead of burning its request timeout. The
# cloud has no generic-error path into those futures.
# ===========================================================================


class TestAgentRefusalNacks:
    """Tests for CloudAgent._nack_undispatched wiring in _handle_message."""

    def _make_agent(self, enabled_capabilities, with_handlers=True):
        from openavc.cloud.agent import CloudAgent

        agent = CloudAgent.__new__(CloudAgent)
        agent._session = None
        agent._connected = False
        agent._enabled_capabilities = enabled_capabilities
        agent._command_handler = object() if with_handlers else None
        agent._ai_tool_handler = object() if with_handlers else None
        agent._tunnel_handler = object() if with_handlers else None
        agent.sent = []

        async def spy_send(msg_type, payload):
            agent.sent.append((msg_type, payload))

        agent.send_message = spy_send
        return agent

    @pytest.mark.asyncio
    async def test_gated_command_nacks_command_result(self):
        agent = self._make_agent(enabled_capabilities=["monitoring"])
        await agent._handle_message({
            "type": "command",
            "payload": {"request_id": "r1", "device_id": "d1", "command": "noop"},
        })
        assert len(agent.sent) == 1
        msg_type, payload = agent.sent[0]
        assert msg_type == "command_result"
        assert payload["request_id"] == "r1"
        assert payload["success"] is False
        assert "capability_disabled" in payload["error"]
        assert "remote_access" in payload["error"]

    @pytest.mark.asyncio
    async def test_gated_diagnostic_nacks_diagnostic_result(self):
        agent = self._make_agent(enabled_capabilities=["monitoring"])
        await agent._handle_message({
            "type": "diagnostic",
            "payload": {"request_id": "r2", "action": "ping", "target": "1.2.3.4"},
        })
        # The NACK is the request's own typed result in its canonical
        # shape (result key present and None), same as a direct failure.
        assert agent.sent == [(
            "diagnostic_result",
            {
                "request_id": "r2",
                "success": False,
                "result": None,
                "error": agent.sent[0][1]["error"],
            },
        )]
        assert "capability_disabled" in agent.sent[0][1]["error"]

    @pytest.mark.asyncio
    async def test_gated_tunnel_open_nacks_tunnel_failed(self):
        agent = self._make_agent(enabled_capabilities=["monitoring"])
        await agent._handle_message({
            "type": "tunnel_open",
            "payload": {"tunnel_id": "t1"},
        })
        assert len(agent.sent) == 1
        msg_type, payload = agent.sent[0]
        assert msg_type == "tunnel_failed"
        assert payload["tunnel_id"] == "t1"
        assert "capability_disabled" in payload["reason"]

    @pytest.mark.asyncio
    async def test_gated_request_without_request_id_sends_nothing(self):
        agent = self._make_agent(enabled_capabilities=["monitoring"])
        await agent._handle_message({
            "type": "software_update",
            "payload": {"target_version": "1.2.3"},
        })
        assert agent.sent == []

    @pytest.mark.asyncio
    async def test_gated_cert_renew_due_sends_nothing(self):
        """cert_renew_due is a nudge with no cloud-side future — no NACK."""
        agent = self._make_agent(enabled_capabilities=["monitoring"])
        await agent._handle_message({
            "type": "cert_renew_due",
            "payload": {"domain": "example.com"},
        })
        assert agent.sent == []

    @pytest.mark.asyncio
    async def test_missing_command_handler_nacks_command_result(self):
        agent = self._make_agent(
            enabled_capabilities=["remote_access"], with_handlers=False
        )
        await agent._handle_message({
            "type": "command",
            "payload": {"request_id": "r3", "device_id": "d1", "command": "noop"},
        })
        assert len(agent.sent) == 1
        msg_type, payload = agent.sent[0]
        assert msg_type == "command_result"
        assert payload["request_id"] == "r3"
        assert payload["success"] is False
        assert "subsystem_unavailable" in payload["error"]

    @pytest.mark.asyncio
    async def test_missing_command_handler_get_project_nacks_project_data(self):
        agent = self._make_agent(enabled_capabilities=[], with_handlers=False)
        await agent._handle_message({
            "type": "get_project",
            "payload": {"request_id": "r4"},
        })
        assert agent.sent[0][0] == "project_data"
        assert agent.sent[0][1]["success"] is False

    @pytest.mark.asyncio
    async def test_missing_ai_handler_nacks_ai_tool_result(self):
        agent = self._make_agent(enabled_capabilities=[], with_handlers=False)
        await agent._handle_message({
            "type": "ai_tool_call",
            "payload": {"request_id": "r5", "tool": "get_project_state"},
        })
        assert agent.sent[0][0] == "ai_tool_result"
        assert agent.sent[0][1]["request_id"] == "r5"
        assert agent.sent[0][1]["success"] is False


# ===========================================================================
# The cloud's upgrade notice: the two state keys the Programmer shows, the
# capabilities `features_disabled` switches off (the cloud still grants them in
# `enabled_capabilities`), and the keys cleared once the agent stops.
# ===========================================================================


def _agent_with_state():
    from unittest.mock import MagicMock

    from openavc.cloud.agent import CloudAgent
    from openavc.core.event_bus import EventBus
    from openavc.core.state_store import StateStore

    return CloudAgent(
        StateStore(), EventBus(), MagicMock(),
        {"endpoint": "wss://cloud.example.com/agent/v1", "system_id": "s1"},
    )


class TestUpgradeNotice:
    def test_a_notice_sets_the_keys_the_programmer_shows(self):
        agent = _agent_with_state()
        agent._enabled_capabilities = ["monitoring", "fleet_update"]

        agent._apply_upgrade_notice({
            "min_version": "0.5.14",
            "message": "Cloud features need OpenAVC v0.5.14 or later. Update this system.",
        })

        assert agent.state.get("system.cloud_upgrade_required") is True
        assert agent.state.get("system.cloud_min_version") == "0.5.14"
        # Below the floor alone, everything granted keeps working.
        assert agent._enabled_capabilities == ["monitoring", "fleet_update"]

    def test_features_disabled_subtracts_from_enabled_capabilities(self):
        agent = _agent_with_state()
        agent._enabled_capabilities = ["monitoring", "tunnel", "fleet_update", "diagnostics"]

        agent._apply_upgrade_notice({
            "min_version": "1.2.0", "message": "",
            "features_disabled": ["fleet_update", "diagnostics"],
        })

        assert agent._enabled_capabilities == ["monitoring", "tunnel"]

    @pytest.mark.parametrize("notice", [None, {}])
    def test_no_notice_clears_the_keys_and_keeps_every_capability(self, notice):
        agent = _agent_with_state()
        agent._apply_upgrade_notice({"min_version": "1.2.0", "message": ""})
        agent._enabled_capabilities = ["monitoring", "fleet_update"]

        agent._apply_upgrade_notice(notice)

        assert agent.state.get("system.cloud_upgrade_required") is False
        assert agent.state.get("system.cloud_min_version") == ""
        assert agent._enabled_capabilities == ["monitoring", "fleet_update"]

    def test_an_empty_features_disabled_keeps_all(self):
        agent = _agent_with_state()
        agent._enabled_capabilities = ["monitoring", "fleet_update"]

        agent._apply_upgrade_notice({"min_version": "1.2.0", "message": "", "features_disabled": []})

        assert agent._enabled_capabilities == ["monitoring", "fleet_update"]

    def test_a_min_version_that_is_not_text_is_kept_as_none(self):
        agent = _agent_with_state()

        agent._apply_upgrade_notice({"min_version": 5, "message": ""})

        assert agent.state.get("system.cloud_upgrade_required") is True
        assert agent.state.get("system.cloud_min_version") == ""

    @pytest.mark.asyncio
    async def test_stopping_the_agent_clears_the_notice(self):
        """Unpaired or switched off, no cloud's notice applies any more."""
        agent = _agent_with_state()
        agent._apply_upgrade_notice({"min_version": "0.5.14", "message": ""})

        await agent.stop()

        assert agent.state.get("system.cloud_upgrade_required") is False
        assert agent.state.get("system.cloud_min_version") == ""


# ===========================================================================
# Diagnostic actions. The agent now implements all five diagnostic
# actions instead of returning "not yet implemented".
# ===========================================================================


class TestDiagnosticActions:
    """Tests for the five diagnostic action implementations on the agent."""

    @pytest.mark.asyncio
    async def test_dns_lookup_resolves(self):
        """DNS lookup returns at least one address for a well-known host."""
        from openavc.cloud.command_handler import _diagnostic_dns_lookup
        result = await _diagnostic_dns_lookup("localhost", {"record_type": "A"})
        assert result["resolved"] is True
        assert result["host"] == "localhost"
        assert len(result["addresses"]) >= 1

    @pytest.mark.asyncio
    async def test_dns_lookup_fails_gracefully(self):
        """Unresolvable hostname returns resolved=False with the error string."""
        from openavc.cloud.command_handler import _diagnostic_dns_lookup
        result = await _diagnostic_dns_lookup(
            "definitely-not-a-real-host-12345.invalid", {"record_type": "A"},
        )
        assert result["resolved"] is False
        assert "error" in result

    @pytest.mark.asyncio
    async def test_tcp_check_requires_port(self):
        """tcp_check returns an error if `port` is missing from params."""
        from openavc.cloud.command_handler import _diagnostic_tcp_check
        result = await _diagnostic_tcp_check("127.0.0.1", {})
        assert result["open"] is False
        assert "port required" in result["error"]

    @pytest.mark.asyncio
    async def test_tcp_check_to_closed_port(self):
        """tcp_check returns open=False for a port that's almost certainly closed locally."""
        from openavc.cloud.command_handler import _diagnostic_tcp_check
        result = await _diagnostic_tcp_check("127.0.0.1", {"port": 1, "timeout": 1})
        assert result["open"] is False

    @pytest.mark.asyncio
    async def test_tcp_check_to_open_port(self):
        """tcp_check returns open=True when an asyncio server is bound to the port."""
        import asyncio
        from openavc.cloud.command_handler import _diagnostic_tcp_check

        async def _handle(reader, writer):
            writer.close()

        server = await asyncio.start_server(_handle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        try:
            result = await _diagnostic_tcp_check("127.0.0.1", {"port": port, "timeout": 2})
            assert result["open"] is True
            assert result["host"] == "127.0.0.1"
            assert result["port"] == port
        finally:
            server.close()
            await server.wait_closed()

    @pytest.mark.asyncio
    async def test_tcp_check_rejects_port_zero(self):
        """A literal port 0 is an invalid request — clear error, not a probe of
        port 1 (which the old clamp produced)."""
        from openavc.cloud.command_handler import _diagnostic_tcp_check
        result = await _diagnostic_tcp_check("127.0.0.1", {"port": 0})
        assert result["open"] is False
        assert "invalid port" in result["error"]
        assert "host" not in result  # never reached the probe

    @pytest.mark.asyncio
    async def test_tcp_check_rejects_out_of_range_port(self):
        """A port above 65535 is rejected with a clear error, not clamped."""
        from openavc.cloud.command_handler import _diagnostic_tcp_check
        result = await _diagnostic_tcp_check("127.0.0.1", {"port": 70000})
        assert result["open"] is False
        assert "invalid port" in result["error"]

    def test_validate_exec_target_accepts_hostnames_and_ips(self):
        """Hostnames and IPs (v4/v6) are valid diagnostic targets."""
        from openavc.cloud.command_handler import _validate_exec_target
        for good in ("example.com", "device-1.local", "192.168.1.10", "2001:db8::1"):
            assert _validate_exec_target(good) is None, good

    def test_validate_exec_target_rejects_dash_and_junk(self):
        """A leading dash (option injection) and non-host characters are rejected."""
        from openavc.cloud.command_handler import _validate_exec_target
        assert _validate_exec_target("") is not None
        assert _validate_exec_target("-oProxyCommand=x") is not None
        assert _validate_exec_target("--flood") is not None
        assert _validate_exec_target("a b") is not None  # whitespace
        assert _validate_exec_target("$(rm -rf)") is not None

    @pytest.mark.asyncio
    async def test_ping_rejects_dash_target(self):
        """ping never spawns a subprocess for a dash-prefixed target."""
        from openavc.cloud.command_handler import _diagnostic_ping
        result = await _diagnostic_ping("-c1000", {})
        assert result["reachable"] is False
        assert "must not start with '-'" in result["error"]

    @staticmethod
    def _no_ping_program(monkeypatch, method: str, answers: list[str] | None = None) -> list[str]:
        """An install with no ``ping`` program whose ICMP socket picks ``method``
        and answers each echo from ``answers``; returns the addresses pinged."""
        import asyncio
        from openavc.discovery import icmp

        async def _missing(*args, **kwargs):
            raise FileNotFoundError(2, "No such file or directory", "ping")

        async def _method():
            return method

        pinged: list[str] = []
        replies = iter(answers or [])

        async def _ping(ip, timeout=1.0, source_ip="", method=icmp.METHOD_EXEC):
            pinged.append(ip)
            return next(replies)

        monkeypatch.setattr(asyncio, "create_subprocess_exec", _missing)
        monkeypatch.setattr(icmp, "select_ping_method", _method)
        monkeypatch.setattr(icmp, "ping_host", _ping)
        return pinged

    @pytest.mark.asyncio
    async def test_ping_without_a_ping_program_sends_the_echoes_itself(self, monkeypatch):
        """An install with no ping program, such as appliance hardware: the
        echoes go out over an ICMP socket, a line each, as ping prints them."""
        from openavc.cloud.command_handler import _diagnostic_ping
        from openavc.discovery import icmp

        pinged = self._no_ping_program(
            monkeypatch, icmp.METHOD_DGRAM,
            [icmp.RESULT_ALIVE, icmp.RESULT_TIMEOUT, icmp.RESULT_ERROR],
        )
        result = await _diagnostic_ping("192.0.2.10", {"count": 3, "timeout": 2})

        assert pinged == ["192.0.2.10"] * 3
        assert result["reachable"] is True
        assert result["count"] == 3
        assert "error" not in result
        lines = result["output"].splitlines()
        assert lines[0] == (
            "PING 192.0.2.10 (192.0.2.10), sent by OpenAVC: this system has no ping program"
        )
        assert lines[1].startswith("Reply from 192.0.2.10: time=")
        assert lines[2] == "No reply from 192.0.2.10 within 2 s"
        assert lines[3] == "Could not send a ping to 192.0.2.10"
        assert lines[4] == "3 sent, 1 received"

    @pytest.mark.asyncio
    async def test_ping_without_a_ping_program_and_no_answer_is_unreachable(self, monkeypatch):
        from openavc.cloud.command_handler import _diagnostic_ping
        from openavc.discovery import icmp

        self._no_ping_program(monkeypatch, icmp.METHOD_RAW, [icmp.RESULT_TIMEOUT] * 2)
        result = await _diagnostic_ping("192.0.2.10", {"count": 2})

        assert result["reachable"] is False
        assert result["output"].splitlines()[-1] == "2 sent, 0 received"

    @pytest.mark.asyncio
    async def test_ping_looks_a_host_name_up_before_the_socket_does(self, monkeypatch):
        from openavc.cloud.command_handler import _diagnostic_ping
        from openavc.discovery import icmp

        pinged = self._no_ping_program(monkeypatch, icmp.METHOD_DGRAM, [icmp.RESULT_ALIVE])
        result = await _diagnostic_ping("localhost", {"count": 1})

        assert pinged == ["127.0.0.1"]
        assert result["output"].startswith("PING localhost (127.0.0.1)")

    @pytest.mark.asyncio
    async def test_ping_that_cannot_be_sent_says_so_never_no_reply(self, monkeypatch):
        """An install that can neither run ping nor open an ICMP socket is not
        a dead host, so it never reads as one."""
        from openavc.cloud.command_handler import _diagnostic_ping
        from openavc.discovery import icmp

        pinged = self._no_ping_program(monkeypatch, icmp.METHOD_NONE)
        result = await _diagnostic_ping("192.0.2.10", {"count": 2})

        assert pinged == []
        assert result["reachable"] is False
        assert result["output"] == ""
        assert result["error"] == (
            "This system has no ping program and is not allowed to send a ping itself"
        )

    @pytest.mark.asyncio
    async def test_ping_to_a_name_that_does_not_resolve_says_so(self, monkeypatch):
        from openavc.cloud.command_handler import _diagnostic_ping
        from openavc.discovery import icmp, network_scanner

        async def _nothing(address):
            return ""

        pinged = self._no_ping_program(monkeypatch, icmp.METHOD_DGRAM)
        monkeypatch.setattr(network_scanner, "resolve_address", _nothing)
        result = await _diagnostic_ping("nowhere.invalid", {"count": 1})

        assert pinged == []
        assert result["error"] == "Could not find an IPv4 address for nowhere.invalid"

    @pytest.mark.asyncio
    async def test_ping_without_a_ping_program_reaches_loopback(self, monkeypatch):
        """The real ICMP socket, where the install allows one (not Windows,
        whose ping program is always there)."""
        import asyncio
        import sys
        from openavc.cloud.command_handler import _diagnostic_ping
        from openavc.discovery import icmp

        if sys.platform == "win32":
            pytest.skip("Windows always has its ping program")
        if await icmp.select_ping_method() not in (icmp.METHOD_DGRAM, icmp.METHOD_RAW):
            pytest.skip("this machine allows no ICMP socket")

        async def _missing(*args, **kwargs):
            raise FileNotFoundError(2, "No such file or directory", "ping")

        monkeypatch.setattr(asyncio, "create_subprocess_exec", _missing)
        result = await _diagnostic_ping("127.0.0.1", {"count": 2})

        assert result["reachable"] is True
        assert result["output"].splitlines()[-1] == "2 sent, 2 received"

    @pytest.mark.asyncio
    async def test_traceroute_rejects_dash_target(self):
        """traceroute never spawns a subprocess for a dash-prefixed target."""
        from openavc.cloud.command_handler import _diagnostic_traceroute
        result = await _diagnostic_traceroute("-x", {})
        assert "must not start with '-'" in result["error"]

    @pytest.mark.asyncio
    async def test_communicate_bounded_kills_hung_process(self):
        """A subprocess that never returns is killed and reaped, and the overall
        bound raises TimeoutError instead of hanging the diagnostic task."""
        import asyncio
        from openavc.cloud.command_handler import _communicate_bounded

        class _HungProc:
            def __init__(self):
                self.killed = False
                self.waited = False

            async def communicate(self):
                await asyncio.sleep(3600)  # never within the test bound

            def kill(self):
                self.killed = True

            async def wait(self):
                self.waited = True

        proc = _HungProc()
        with pytest.raises(asyncio.TimeoutError):
            await _communicate_bounded(proc, 0.05)
        assert proc.killed is True
        assert proc.waited is True

    @pytest.mark.asyncio
    async def test_port_scan_finds_open_port(self):
        """port_scan returns the open ports from the requested list."""
        import asyncio
        from openavc.cloud.command_handler import _diagnostic_port_scan

        async def _handle(reader, writer):
            writer.close()

        server = await asyncio.start_server(_handle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        try:
            result = await _diagnostic_port_scan(
                "127.0.0.1", {"ports": [port, 1, 2, 3]},
            )
            assert port in result["open"]
            assert result["scanned"] == 4
        finally:
            server.close()
            await server.wait_closed()

    @pytest.mark.asyncio
    async def test_handle_diagnostic_dispatches_action(self):
        """_handle_diagnostic in CommandHandler routes to the right action and
        sends a DIAGNOSTIC_RESULT (not COMMAND_RESULT) message back."""
        from openavc.cloud.command_handler import CommandHandler
        from openavc.cloud.protocol import DIAGNOSTIC_RESULT
        from openavc.core.state_store import StateStore
        from openavc.core.event_bus import EventBus
        from openavc.core.device_manager import DeviceManager

        state = StateStore()
        events = EventBus()
        devices = DeviceManager(state, events)

        sent = []

        class MockAgent:
            _config = {}
            async def send_message(self, msg_type, payload):
                sent.append((msg_type, payload))

        handler = CommandHandler(MockAgent(), devices, events)

        msg = {
            "type": "diagnostic",
            "payload": {
                "request_id": "diag-1",
                "action": "dns_lookup",
                "target": "localhost",
                "params": {"record_type": "A"},
                "user_id": "u",
                "user_name": "tester",
            },
        }
        await handler.handle(msg)

        # Must send DIAGNOSTIC_RESULT, not COMMAND_RESULT
        assert len(sent) == 1
        assert sent[0][0] == DIAGNOSTIC_RESULT
        assert sent[0][1]["request_id"] == "diag-1"
        assert sent[0][1]["success"] is True
        assert sent[0][1]["result"]["resolved"] is True

    @pytest.mark.asyncio
    async def test_handle_diagnostic_unknown_action(self):
        """Unknown action returns success=False with a descriptive error."""
        from openavc.cloud.command_handler import CommandHandler
        from openavc.core.state_store import StateStore
        from openavc.core.event_bus import EventBus
        from openavc.core.device_manager import DeviceManager

        state = StateStore()
        events = EventBus()
        devices = DeviceManager(state, events)

        sent = []

        class MockAgent:
            _config = {}
            async def send_message(self, msg_type, payload):
                sent.append((msg_type, payload))

        handler = CommandHandler(MockAgent(), devices, events)

        msg = {
            "type": "diagnostic",
            "payload": {
                "request_id": "diag-bad",
                "action": "snorgle",
                "target": "x",
                "user_id": "u",
                "user_name": "tester",
            },
        }
        await handler.handle(msg)
        assert sent[0][1]["success"] is False
        assert "snorgle" in sent[0][1]["error"]


# ===========================================================================
# Downstream-silence liveness watchdog — during a silent partition (NAT
# timeout, dropped VPN, firewall state loss) nothing arrives but the socket
# still looks connected; the watchdog closes it so the normal reconnect path
# takes over instead of the status staying "connected" for minutes.
# ===========================================================================


class TestLivenessWatchdog:
    """Tests for CloudAgent._liveness_watchdog."""

    def _make_agent(self, silence_seconds: float):
        import time

        from openavc.cloud.agent import CloudAgent

        agent = CloudAgent.__new__(CloudAgent)
        agent._running = True
        agent._connected = True
        agent._last_downstream_at = time.monotonic() - silence_seconds

        class FakeWS:
            def __init__(self):
                self.closed = False

            async def close(self):
                self.closed = True

        agent._ws = FakeWS()
        return agent

    @pytest.mark.asyncio
    async def test_watchdog_closes_connection_after_silence(self, monkeypatch):
        import openavc.cloud.agent as agent_mod

        monkeypatch.setattr(agent_mod, "_WATCHDOG_CHECK_INTERVAL", 0.01)
        agent = self._make_agent(
            silence_seconds=agent_mod.DOWNSTREAM_SILENCE_TIMEOUT + 5
        )

        await asyncio.wait_for(agent._liveness_watchdog(), timeout=2)

        assert agent._ws.closed is True

    @pytest.mark.asyncio
    async def test_watchdog_quiet_while_traffic_is_fresh(self, monkeypatch):
        import openavc.cloud.agent as agent_mod

        monkeypatch.setattr(agent_mod, "_WATCHDOG_CHECK_INTERVAL", 0.01)
        agent = self._make_agent(silence_seconds=0)

        task = asyncio.create_task(agent._liveness_watchdog())
        await asyncio.sleep(0.1)
        assert agent._ws.closed is False

        agent._connected = False  # let the watchdog exit
        await asyncio.wait_for(task, timeout=2)
        assert agent._ws.closed is False

    @pytest.mark.asyncio
    async def test_receive_loop_records_downstream_traffic(self):
        from websockets.exceptions import ConnectionClosed

        from openavc.cloud.agent import CloudAgent

        agent = CloudAgent.__new__(CloudAgent)
        agent._running = True
        agent._connected = True
        agent._session = None
        agent._enabled_capabilities = []
        agent._ws = object()
        agent._last_downstream_at = 0.0

        frames = [json.dumps({"type": "pong", "payload": {}})]

        async def fake_recv():
            if frames:
                return frames.pop(0)
            raise ConnectionClosed(None, None)

        agent._recv_raw = fake_recv

        await agent._receive_loop()

        assert agent._last_downstream_at > 0.0


# ===========================================================================
# Feature switchboard — config.features drives the push subsystems
# (state relay via `state_forwarding`, alert monitor via `alerts`)
# ===========================================================================


class _FakeSubsystem:
    """Records start/stop calls; mirrors the idempotent real subsystems."""

    def __init__(self):
        self.running = False
        self.calls: list[str] = []

    async def start(self):
        if self.running:
            return
        self.running = True
        self.calls.append("start")

    async def stop(self):
        self.running = False
        self.calls.append("stop")

    def connected(self):
        self.calls.append("connected")


class TestFeatureSwitchboard:
    def _make_agent(self, features: dict):
        from openavc.cloud.agent import CloudAgent

        agent = CloudAgent.__new__(CloudAgent)
        agent._connected = True
        agent._config = {"features": dict(features)}
        agent._command_handler = None
        agent._state_relay = _FakeSubsystem()
        agent._alert_monitor = _FakeSubsystem()
        return agent

    def test_default_features_use_cloud_vocabulary(self):
        """The agent's default feature keys must be the ones the cloud sends.

        The cloud's DEFAULT_AGENT_CONFIG["features"] block (openavc-cloud
        api/ws/handler.py) sends exactly these keys; a renamed or extra key
        on either side silently detaches that switch from its subsystem.
        """
        from openavc.cloud.agent import CloudAgent

        agent = CloudAgent(None, None, None, {})
        assert set(agent._config["features"]) == {"state_forwarding", "alerts"}

    @pytest.mark.asyncio
    async def test_session_config_alerts_false_keeps_monitor_stopped(self):
        """A cloud config with alerts=false must gate the alert monitor off."""
        agent = self._make_agent({"state_forwarding": True, "alerts": True})
        agent._apply_config({"features": {"state_forwarding": True, "alerts": False}})

        await agent._sync_feature_subsystems()

        assert agent._alert_monitor.running is False
        assert agent._state_relay.running is True

    @pytest.mark.asyncio
    async def test_config_update_disables_running_alert_monitor(self):
        """Mid-session config_update {alerts: false} stops the monitor now."""
        agent = self._make_agent({"state_forwarding": True, "alerts": True})
        agent._state_relay.running = True
        agent._alert_monitor.running = True

        await agent._handle_config_update({"payload": {"features": {"alerts": False}}})

        assert agent._alert_monitor.running is False
        assert agent._alert_monitor.calls == ["stop"]
        # state_forwarding untouched by the partial merge — relay stays up
        assert agent._state_relay.running is True

    @pytest.mark.asyncio
    async def test_config_update_reenables_state_relay(self):
        """Re-enabling state_forwarding mid-session restarts the relay."""
        agent = self._make_agent({"state_forwarding": False, "alerts": True})
        agent._alert_monitor.running = True

        await agent._handle_config_update(
            {"payload": {"features": {"state_forwarding": True}}}
        )

        assert agent._state_relay.running is True
        assert agent._state_relay.calls == ["start"]

    @pytest.mark.asyncio
    async def test_config_update_without_features_leaves_subsystems_alone(self):
        """A config_update not carrying features must not touch the subsystems."""
        agent = self._make_agent({"state_forwarding": True, "alerts": True})
        agent._state_relay.running = True
        agent._alert_monitor.running = True

        await agent._handle_config_update({"payload": {"heartbeat_interval": 60}})

        assert agent._state_relay.calls == []
        assert agent._alert_monitor.calls == []

    @pytest.mark.asyncio
    async def test_the_alert_monitor_does_a_connections_work_once_per_connection(self):
        """It runs across connections: each new one, and alerts turning on,
        runs its connection work (manifest, sweep, active set); a config push
        that leaves alerts on does not."""
        agent = self._make_agent({"state_forwarding": True, "alerts": True})

        await agent._sync_feature_subsystems(new_connection=True)
        assert agent._alert_monitor.calls == ["start", "connected"]

        await agent._handle_config_update({"payload": {"features": {"alerts": True}}})
        assert agent._alert_monitor.calls == ["start", "connected"]

        await agent._sync_feature_subsystems(new_connection=True)
        assert agent._alert_monitor.calls == ["start", "connected", "connected"]

        await agent._handle_config_update({"payload": {"features": {"alerts": False}}})
        await agent._handle_config_update({"payload": {"features": {"alerts": True}}})
        assert agent._alert_monitor.calls[-3:] == ["stop", "start", "connected"]

    @pytest.mark.asyncio
    async def test_sync_is_a_noop_while_disconnected(self):
        agent = self._make_agent({"state_forwarding": True, "alerts": True})
        agent._connected = False

        await agent._sync_feature_subsystems()

        assert agent._state_relay.calls == []
        assert agent._alert_monitor.calls == []

    @pytest.mark.asyncio
    async def test_sync_tolerates_missing_subsystems(self):
        """Engine wiring may leave a subsystem unset — sync must not raise."""
        agent = self._make_agent({"state_forwarding": True, "alerts": True})
        agent._state_relay = None
        agent._alert_monitor = None

        await agent._sync_feature_subsystems()


# ===========================================================================
# Wire size limits — oversize embeds get typed errors, never a poisoned buffer
# ===========================================================================


class TestMessageSizeLimits:
    def _make_send_agent(self):
        """Agent with a real sequencer and a recording raw-send."""
        from openavc.cloud.agent import CloudAgent
        from openavc.cloud.sequencer import Sequencer

        agent = CloudAgent.__new__(CloudAgent)
        agent._sequencer = Sequencer(100)
        agent.raw_sent = []

        class StubSession:
            def sign_outgoing(self, msg):
                msg["session"] = "sess-1"
                msg["sig"] = "f" * 64

        agent._session = StubSession()

        async def spy_raw(raw):
            agent.raw_sent.append(raw)

        agent._send_raw_str = spy_raw
        return agent

    @pytest.mark.asyncio
    async def test_send_signed_refuses_oversize_and_does_not_buffer(self):
        """An over-cap message is dropped BEFORE sequencing — if it entered
        the replay buffer it would be re-sent and re-rejected on every
        reconnect forever (the poisoned-buffer failure mode)."""
        from openavc.cloud.protocol import MAX_MESSAGE_BYTES

        agent = self._make_send_agent()
        big = "x" * (MAX_MESSAGE_BYTES + 1)

        await agent._send_signed("command_result", {"request_id": "r1", "result": big})

        assert agent.raw_sent == []
        assert agent._sequencer.buffer_count == 0

        # The agent is not wedged: a normal message still flows.
        await agent._send_signed("heartbeat", {"metrics": {}})
        assert len(agent.raw_sent) == 1
        assert agent._sequencer.buffer_count == 1

    @pytest.mark.asyncio
    async def test_get_project_replies_typed_error_when_project_too_large(self, tmp_path):
        """An over-cap project answers project_data success=false instead of
        an oversize send the cloud would drop (opaque fetcher timeout)."""
        from openavc.core.state_store import StateStore
        from openavc.core.event_bus import EventBus
        from openavc.core.device_manager import DeviceManager
        from openavc.cloud.command_handler import CommandHandler
        from openavc.cloud.protocol import MAX_EMBED_BYTES

        state = StateStore()
        events = EventBus()
        devices = DeviceManager(state, events)

        sent = []

        class MockAgent:
            async def send_message(self, msg_type, payload):
                sent.append((msg_type, payload))

        from openavc.core.project_revision import SavedRead

        big_project = {
            "openavc_version": "0.7.0",
            "project": {"id": "big", "name": "Big"},
            "padding": "x" * (MAX_EMBED_BYTES + 1),
        }

        async def read_fn():
            return SavedRead(big_project, "rev-1")

        handler = CommandHandler(
            MockAgent(), devices, events, read_fn=read_fn,
            project_path=str(tmp_path / "project.avc"),
        )
        await handler._handle_get_project({}, "req-gp", "tech@x.com")

        assert len(sent) == 1
        msg_type, payload = sent[0]
        assert msg_type == "project_data"
        assert payload["success"] is False
        assert payload["error"].startswith("project_too_large:")
        assert "project_json" not in payload or not payload.get("project_json")
