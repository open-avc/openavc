"""
OpenAVC MQTT Transport — async MQTT client for pub/sub device protocols.

Unlike TCP/Serial/UDP, MQTT is not a byte stream and not request/response: a
driver CONNECTs to a broker, SUBSCRIBEs to topics, and PUBLISHes to topics.
Inbound messages arrive unsolicited on subscribed topics. So, like the HTTP
transport, this class breaks the byte-stream model and exposes its own verbs
(``publish`` / ``subscribe``) plus a settable ``on_message(topic, payload)``
callback, while still implementing the common transport lifecycle
(``open``/``close``/``verify``/``connected``/``last_error``) so the device
manager's connect + reconnect machinery and the shared connection-fault
classifier work unchanged.

Designed for devices and integrations that speak MQTT natively: Hisense VIDAA
TVs (an embedded broker on the TV), building-management gateways, IoT sensors,
lighting bridges, and Home Assistant style mirrors.

This is a Python-driver transport (like SSH): it has no declarative YAML
authoring surface, because topic-based pub/sub doesn't map onto the
request/response shape the ``.avcdriver`` schema expresses. A driver selects it
with ``DRIVER_INFO["transport"] = "mqtt"`` and drives it from Python.

Backed by gmqtt (MIT, pure-Python, asyncio-native).

TLS:
    - Plain (use_tls=False) for local brokers.
    - TLS with verification (use_tls=True, verify_ssl=True).
    - TLS without verification (verify_ssl=False) — required by many AV devices
      that ship a self-signed broker cert. When verification is off the cipher
      security level is also lowered so old/weak self-signed certs (e.g. the
      mosquitto 1.4.2 embedded in Hisense TVs) still negotiate.
    - Optional client certificate (client_cert/client_key) — required by some
      devices for inbound connections.

Reach devices through:
    gmqtt dials without a local address, so while Settings pins device traffic
    to one adapter the transport connects through :func:`_bound_client_class`,
    gmqtt's client with its one dialing step done from that address.

Inbound messages:
    The driver's handler runs one message at a time, in the order they
    arrived, and ends at close() (transport/handler_runs.py). gmqtt has
    already acknowledged a QoS 1 or 2 message when it hands it over, so a
    slow handler never holds the broker's acknowledgement.

Protocol version:
    Defaults to MQTT 3.1.1, which is what the overwhelming majority of devices
    speak (a 5.0 CONNECT to a 3.1.1-only broker is rejected). Override with
    protocol_version="5.0" for brokers that require it.
"""

from __future__ import annotations

import asyncio
import functools
import ssl
import time
import uuid
from typing import Any, Awaitable, Callable, Coroutine

from openavc.core.device_traffic import RX, TX, record_traffic
from openavc.transport.handler_runs import HandlerRuns
from openavc.utils.background import failure_logger
from openavc.utils.logger import get_logger

log = get_logger(__name__)

_log_task_exception = failure_logger(log, "[{name}] MQTT on_message handler error")

# How long a broker has to answer a connection request: the dial, TLS and its
# CONNACK together.
CONNACK_TIMEOUT_S = 15.0

# A message handler the driver registers: called with (topic, payload_bytes).
# May be sync or async; an async handler runs once the one before it has ended.
MessageHandler = Callable[[str, bytes], Awaitable[None] | None]

# CONNACK return codes (MQTT 3.1.1) → human strings. The wording is chosen so
# the shared connection-fault classifier recognises the auth cases.
_CONNACK_MESSAGES = {
    1: "connection refused: unacceptable protocol version",
    2: "connection refused: client identifier rejected",
    3: "connection refused: server unavailable",
    4: "connection refused: bad username or password",
    5: "connection refused: not authorized",
}


_bound_client: type | None = None


def _bound_client_class() -> type:
    """gmqtt's ``Client``, dialing from the address in ``local_address``.

    gmqtt 0.10.0 opens its connection in ``Client._create_connection`` through
    ``MQTTConnection.create_connection``, which passes no local address to
    ``loop.create_connection``. This override does the same steps with the
    address added; ``tests/test_reach_devices_own_connections.py`` fails if a gmqtt
    upgrade changes either method, so the copy cannot drift silently.
    """
    global _bound_client
    if _bound_client is None:
        from gmqtt import Client
        from gmqtt.mqtt.connection import MQTTConnection
        from gmqtt.mqtt.protocol import MQTTProtocol

        class BoundClient(Client):
            local_address: str | None = None

            async def _create_connection(self, host, port, ssl, clean_session, keepalive):
                self._exit_reconnecting_state()
                self._package_handler.clear_topics_aliases()
                self._connack_received.clear()
                self._connection_lost.clear()
                loop = asyncio.get_running_loop()
                protocol_factory = functools.partial(
                    MQTTProtocol,
                    connection_state=self._connection_state,
                    id_generator=self._package_handler.id_generator,
                )
                transport, protocol = await loop.create_connection(
                    protocol_factory, host, port, ssl=ssl,
                    local_addr=(self.local_address, 0) if self.local_address else None,
                )
                return MQTTConnection(
                    transport, protocol, clean_session, keepalive,
                    package_handler=self._package_handler, logger=self._logger,
                )

        _bound_client = BoundClient
    return _bound_client


class MQTTTransport:
    """
    Async MQTT client transport.

    Lifecycle: build with :meth:`create` (which connects and waits for the
    broker's CONNACK, raising on failure so the device manager classifies it),
    then ``publish`` / ``subscribe``. Inbound messages are delivered to the
    ``on_message`` callback. ``close`` disconnects cleanly.
    """

    def __init__(
        self,
        host: str,
        port: int = 1883,
        *,
        client_id: str | None = None,
        username: str | None = None,
        password: str | None = None,
        use_tls: bool = False,
        verify_ssl: bool = True,
        client_cert: str | None = None,
        client_key: str | None = None,
        ca_cert: str | None = None,
        ciphers: str | None = None,
        keepalive: int = 60,
        protocol_version: str = "3.1.1",
        clean_session: bool = True,
        on_message: MessageHandler | None = None,
        on_disconnect: Callable[[], Any] | None = None,
        name: str | None = None,
        local_address: str | None = None,
    ):
        """
        Args:
            host: Broker host (the device's IP/hostname).
            port: Broker TCP port.
            client_id: MQTT client identifier. A random one is generated when
                omitted. (This is the MQTT-level id, distinct from any
                app/topic name a protocol embeds in its topics.)
            username/password: Broker credentials (omit for anonymous).
            use_tls: Wrap the connection in TLS.
            verify_ssl: Verify the broker's TLS certificate. Set False for the
                self-signed certs common on AV devices.
            client_cert/client_key: Paths to a client certificate + private key
                (PEM) for devices that require client-cert auth.
            ca_cert: Optional CA bundle path to verify the broker against.
            ciphers: Optional OpenSSL cipher string. Defaults to a permissive
                level when verify_ssl is False so weak self-signed certs work.
            keepalive: MQTT keepalive interval (seconds).
            protocol_version: "3.1.1" (default) or "5.0".
            clean_session: MQTT clean-session flag.
            on_message: Callback ``(topic, payload_bytes)`` for inbound
                messages. Sync or async. Settable after construction too.
            on_disconnect: Called with no args on an unexpected disconnect, so
                the device manager can drive its reconnect loop.
            name: Label for logs (defaults to ``host:port``).
            local_address: The local IP the connection leaves from (Settings >
                Network > Reach devices through), or None for the OS's choice.
        """
        self.host = host
        self.port = int(port)
        self.client_id = client_id or f"openavc-{uuid.uuid4().hex[:8]}"
        self.username = username
        self.password = password
        self.use_tls = use_tls
        self.verify_ssl = verify_ssl
        self.client_cert = client_cert
        self.client_key = client_key
        self.ca_cert = ca_cert
        self.ciphers = ciphers
        self.keepalive = int(keepalive)
        self.protocol_version = protocol_version
        self.clean_session = clean_session
        self.on_message: MessageHandler | None = on_message
        self.on_disconnect: Callable[[], Any] | None = on_disconnect
        self._name = name or f"{host}:{self.port}"
        # The device id traffic is recorded under (core/device_traffic.py).
        self._traffic_name = name or ""
        self.local_address = local_address or None

        self._client: Any = None  # gmqtt.Client
        self._connack_rc: int | None = None
        self._closing = False
        # The handler's runs, one message at a time in arrival order.
        self._handler_runs = HandlerRuns(_log_task_exception, name=self._name)
        self.last_data_received: float = 0.0
        self._last_error = ""

    @classmethod
    async def create(cls, host: str, port: int = 1883, **kwargs: Any) -> "MQTTTransport":
        """Construct and connect, returning a ready transport.

        Raises on connect/auth failure (with ``last_error`` populated) so the
        device manager's reconnect loop can classify the fault.
        """
        transport = cls(host, port, **kwargs)
        await transport.open()
        return transport

    # --- Lifecycle -------------------------------------------------------

    async def open(self) -> None:
        """Connect to the broker and wait for CONNACK."""
        if self._client is not None and self.connected:
            return

        try:
            from gmqtt import Client as MQTTClient
        except ImportError as e:  # pragma: no cover - dependency is declared
            self._last_error = "gmqtt not installed"
            raise ConnectionError(
                "MQTT transport requires the 'gmqtt' package"
            ) from e

        self._closing = False
        self._handler_runs.reopen()
        self._connack_rc = None

        if self.local_address:
            client = _bound_client_class()(self.client_id, clean_session=self.clean_session)
            client.local_address = self.local_address
        else:
            client = MQTTClient(self.client_id, clean_session=self.clean_session)
        # The platform owns reconnect (device_manager backoff + offline_reason
        # classification). Disable gmqtt's own reconnect so a drop surfaces as
        # one on_disconnect and stays down until the platform reconnects.
        client.set_config({"reconnect_retries": 0})

        if self.username:
            client.set_auth_credentials(self.username, self.password or None)

        client.on_connect = self._on_connect
        client.on_message = self._on_message
        client.on_disconnect = self._on_disconnect

        ssl_param = self._build_ssl_context()
        version = self._gmqtt_version()

        self._client = client
        try:
            await self._answered(client.connect(
                self.host,
                self.port,
                ssl=ssl_param,
                keepalive=self.keepalive,
                version=version,
            ))
        except Exception as e:
            # gmqtt raises MQTTConnectError(code) on a non-zero CONNACK and does
            # NOT call on_connect, so read the CONNACK code off the exception
            # (._code) when present; fall back to anything on_connect captured.
            code = getattr(e, "_code", None)
            rc = code if isinstance(code, int) else self._connack_rc
            rc_msg = _CONNACK_MESSAGES.get(rc) if rc is not None else None
            self._last_error = rc_msg or str(e) or type(e).__name__
            self._closing = True  # suppress the on_disconnect reconnect callback
            await self._safe_disconnect()
            self._client = None
            if rc_msg:
                # A broker rejection (bad creds / not authorized). Normalize to
                # ConnectionError but keep the chain so the classifier still
                # sees any underlying errno/timeout.
                raise ConnectionError(rc_msg) from e
            # A transport-level failure (refused/unreachable/timeout) — re-raise
            # the original so its errno/timeout chain reaches the classifier.
            raise

        # A non-zero CONNACK that gmqtt didn't raise on.
        if self._connack_rc not in (0, None):
            self._last_error = _CONNACK_MESSAGES.get(
                self._connack_rc, f"connection refused: CONNACK rc={self._connack_rc}"
            )
            await self._safe_disconnect()
            self._client = None
            raise ConnectionError(self._last_error)

        log.info(
            f"[{self._name}] MQTT connected "
            f"(tls={self.use_tls}, verify={self.verify_ssl}, "
            f"client_cert={'yes' if self.client_cert else 'no'}, "
            f"v{self.protocol_version})"
        )

    async def close(self) -> None:
        """Disconnect cleanly (suppresses the reconnect callback)."""
        self._closing = True
        # The handler runs still to come end with the connection.
        self._handler_runs.close()
        await self._safe_disconnect()
        self._client = None
        log.info(f"[{self._name}] MQTT closed")

    async def verify(self, timeout: float = 5.0) -> bool:
        """Reachability check — for MQTT, open() already established CONNACK."""
        return self.connected

    # --- Pub/sub verbs ---------------------------------------------------

    async def publish(
        self,
        topic: str,
        payload: bytes | str | None = None,
        qos: int = 0,
        retain: bool = False,
    ) -> None:
        """Publish a message to a topic."""
        if self._client is None or not self.connected:
            raise ConnectionError(f"[{self._name}] MQTT not connected")
        if isinstance(payload, str):
            payload = payload.encode("utf-8")
        self._client.publish(topic, payload, qos=qos, retain=retain)
        record_traffic(
            self._traffic_name, TX, payload or b"", channel="mqtt",
            meta={"topic": topic, "qos": qos, "retain": retain},
        )

    async def subscribe(self, topic: str, qos: int = 0) -> None:
        """Subscribe to a topic (or topic filter)."""
        if self._client is None or not self.connected:
            raise ConnectionError(f"[{self._name}] MQTT not connected")
        self._client.subscribe(topic, qos=qos)

    async def unsubscribe(self, topic: str) -> None:
        """Unsubscribe from a topic."""
        if self._client is None or not self.connected:
            return
        self._client.unsubscribe(topic)

    # --- Transport-interface compatibility shims -------------------------

    async def send(self, data: bytes) -> None:
        """Compatibility shim: interpret ``"topic payload"`` and publish.

        Lets the generic raw-test path (which sends bytes) exercise an MQTT
        device. The first whitespace-separated token is the topic; the rest is
        the payload.
        """
        text = data.decode("utf-8", errors="replace")
        topic, _, payload = text.partition(" ")
        if topic:
            await self.publish(topic, payload)

    async def send_and_wait(self, data: bytes, timeout: float = 5.0) -> bytes:
        """Pub/sub has no synchronous reply; publish and return empty bytes."""
        await self.send(data)
        return b""

    # --- Properties ------------------------------------------------------

    @property
    def connected(self) -> bool:
        """True when the gmqtt client reports an active session."""
        client = self._client
        if client is None:
            return False
        return bool(getattr(client, "is_connected", False))

    @property
    def last_error(self) -> str:
        """Last error string (for the connection-fault classifier)."""
        return self._last_error

    # --- gmqtt callbacks -------------------------------------------------

    def _on_connect(self, client: Any, flags: int, rc: int, properties: Any) -> None:
        self._connack_rc = rc
        if rc not in (0, None):
            self._last_error = _CONNACK_MESSAGES.get(
                rc, f"connection refused: CONNACK rc={rc}"
            )

    def _on_message(
        self, client: Any, topic: str, payload: bytes, qos: int, properties: Any
    ) -> int:
        """One message in. Not a coroutine: gmqtt would start each as a task
        of its own, in no order."""
        if self._closing:
            return 0
        self.last_data_received = time.monotonic()
        record_traffic(
            self._traffic_name, RX, bytes(payload or b""), channel="mqtt",
            meta={"topic": topic, "qos": qos},
        )
        handler = self.on_message
        if handler is not None:
            try:
                self._handler_runs.run(handler(topic, payload))
            except Exception:
                log.exception(f"[{self._name}] MQTT on_message handler error")
        return 0

    def _on_disconnect(self, client: Any, packet: Any, exc: Any = None) -> None:
        if exc is not None:
            self._last_error = str(exc) or type(exc).__name__
        if self._closing or self._lost_while_connecting():
            return
        # Unexpected drop — let the device manager reconnect.
        cb = self.on_disconnect
        if cb is not None:
            try:
                cb()
            except Exception:
                log.exception(f"[{self._name}] MQTT on_disconnect callback error")

    # --- Internals -------------------------------------------------------

    # Set by a connection lost while open() waits for the broker's answer.
    _lost_unanswered: asyncio.Future[None] | None = None

    def _lost_while_connecting(self) -> bool:
        """Whether a connect is waiting for the broker, which then reports the
        loss itself."""
        lost = self._lost_unanswered
        if lost is not None and not lost.done():
            lost.set_result(None)
        return lost is not None

    async def _answered(self, connecting: Coroutine[Any, Any, Any]) -> None:
        """Wait for the broker's answer. The client waits for it without a
        limit, even once the broker has closed the connection, so a port that
        takes the connection and never answers would hold this device, and
        whoever dialed it, for good."""
        lost = self._lost_unanswered = asyncio.get_running_loop().create_future()
        attempt = asyncio.ensure_future(connecting)
        try:
            await asyncio.wait(
                {attempt, lost}, timeout=CONNACK_TIMEOUT_S, return_when=asyncio.FIRST_COMPLETED,
            )
            if attempt.done():
                attempt.result()
            elif lost.done():
                raise ConnectionResetError("The broker closed the connection before answering")
            else:
                raise TimeoutError("The broker did not answer the connection request")
        finally:
            self._lost_unanswered = None
            if not attempt.done():
                attempt.cancel()

    async def _safe_disconnect(self) -> None:
        client = self._client
        if client is None:
            return
        try:
            await client.disconnect()
        except Exception:
            pass

    def _gmqtt_version(self) -> Any:
        from gmqtt.mqtt.constants import MQTTv311, MQTTv50

        return MQTTv50 if str(self.protocol_version).startswith("5") else MQTTv311

    def _build_ssl_context(self) -> ssl.SSLContext | bool:
        """Build the TLS context, or False for a plain connection."""
        if not self.use_tls:
            return False

        ctx = ssl.create_default_context()

        if not self.verify_ssl:
            # Order matters: clear hostname check before relaxing verify_mode.
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            # Tolerate old/weak self-signed certs (e.g. Hisense mosquitto 1.4.2,
            # SHA1 / short RSA keys that OpenSSL 3 rejects at SECLEVEL>=1).
            try:
                ctx.set_ciphers(self.ciphers or "DEFAULT@SECLEVEL=0")
            except ssl.SSLError:
                pass
        elif self.ca_cert:
            ctx.load_verify_locations(self.ca_cert)
        elif self.ciphers:
            ctx.set_ciphers(self.ciphers)

        if self.client_cert:
            ctx.load_cert_chain(
                certfile=self.client_cert, keyfile=self.client_key or None
            )

        return ctx
