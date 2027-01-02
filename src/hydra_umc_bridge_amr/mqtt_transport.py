# =============================================================================
# HYDRA-UMC-BRIDGE-AMR - Real VDA 5050 MQTT transport
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""Publish a gated AmrDispatch as a real, schema-shaped VDA 5050 MQTT message.

This module never computes a route or plans a path - it stays exactly
inside AmrCoordinator's own documented boundary. What it adds is real: a
correctly-shaped VDA 5050 topic
(`{interfaceName}/{majorVersion}/{manufacturer}/{serialNumber}/{topic}`,
github.com/VDA5050/VDA5050 section 4.2) and a minimal, spec-correct message
body per channel - a real "order" message describes exactly ONE destination
node (this bridge's own resolved local_x/local_y) with the action attached
to it and an empty edge list (a destination node only: a route that starts
at the node the AGV stands on needs its reported position and the plant graph,
which are not wired in yet); a real "instantActions" message carries the action
directly. Action types are the ones VDA 5050 defines (`pick`, `drop`,
`cancelOrder`); a movement has no action type of its own. Only a
dispatch the shared SDK gate already accepted is ever published - a
rejected AmrDispatch never reaches the network.

The MQTT client identifies itself with a client id (the broker only accepts a
credential whose client id starts with the credential's prefix), waits for the
broker to accept the connection, and can listen to the AGV's `state` and
`connection` topics through a `Vda5050Observer`. Nothing here has run against a
real AGV or fleet manager.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import os
import secrets
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Protocol

from hydra_umc_sdk.bridge_transport import connect_with_retry
from hydra_umc_sdk.mqtt_connection import apply_connection_settings, settings_from_env

from .coordinator import AmrCoordinator, AmrDispatch, AmrRouteDispatch
from hydra_umc_sdk.global_stop import GlobalStopGuard, follow_on_connect, GlobalStopSettings, settings_from_environment

_LOG = logging.getLogger(__name__)

DEFAULT_CLIENT_ID = "hydra-umc-bridge-amr"
GLOBAL_STOP_ENVIRONMENT_NAME = "AMR"

# Obeying the global stop is the factory setting: a host switches it off with one of these words in HYDRA_UMC_AMR_GLOBAL_STOP.
GLOBAL_STOP_OFF_WORDS = frozenset({"0", "false", "no", "off"})


def global_stop_settings_from_environment() -> GlobalStopSettings:
    """The `HYDRA_UMC_AMR_GLOBAL_STOP*` switches of the host, with the stop obeyed unless the first one says 0, false, no or off."""
    value = os.environ.get(f"HYDRA_UMC_{GLOBAL_STOP_ENVIRONMENT_NAME}_GLOBAL_STOP", "").strip().lower()
    return dataclasses.replace(settings_from_environment(GLOBAL_STOP_ENVIRONMENT_NAME), enabled=value not in GLOBAL_STOP_OFF_WORDS)


_PROCESS_GUARD: GlobalStopGuard | None = None
_PROCESS_GUARD_LOCK = threading.Lock()


def process_guard() -> GlobalStopGuard:
    """The one guard of this process: the MQTT client feeds it and the publisher asks it, without the caller passing it around."""
    global _PROCESS_GUARD
    with _PROCESS_GUARD_LOCK:
        if _PROCESS_GUARD is None:
            _PROCESS_GUARD = GlobalStopGuard(global_stop_settings_from_environment())
        return _PROCESS_GUARD


# On unless this is "0": when a global stop is announced the vehicle is also sent `startPause`.
GLOBAL_STOP_PAUSE_ENVIRONMENT = "HYDRA_UMC_AMR_GLOBAL_STOP_PAUSE"


def global_stop_pause_from_environment() -> bool:
    return os.environ.get(GLOBAL_STOP_PAUSE_ENVIRONMENT, "").strip() != "0"


@dataclass(frozen=True)
class Vda5050Target:
    """Identifies one real AGV on the VDA 5050 MQTT bus."""

    interface_name: str  # e.g. "vda5050" - the shared root topic segment
    major_version: str  # e.g. "v2" or "v3" - VDA 5050's own topic-level version segment
    manufacturer: str
    serial_number: str
    protocol_version: str = "2.0.0"  # the "version" header field - full semver, per spec

    def topic(self, channel: str) -> str:
        return f"{self.interface_name}/{self.major_version}/{self.manufacturer}/{self.serial_number}/{channel}"


AVAILABILITY_TOPIC = "hydra/bridges/amr/availability"


class MqttPublisher(Protocol):
    """The minimal real interface this module depends on - matches paho-mqtt's Client.publish()."""

    def publish(self, topic: str, payload: str) -> object: ...


def open_mqtt_client(
    host: str,
    port: int = 1883,
    *,
    keepalive_seconds: int = 60,
    max_connect_attempts: int = 5,
    connect_retry_delay_seconds: float = 2.0,
    username: str | None = None,
    password: str | None = None,
    client_id: str = DEFAULT_CLIENT_ID,
    connack_timeout_seconds: float = 10.0,
    observer: "Observer | None" = None,
    global_stop: GlobalStopGuard | None = None,
    job_entry: "JobEntryLike | None" = None,
    zone_interlock: "ZoneInterlockLike | None" = None,
    state_reporter: "StateReporterLike | None" = None,
    remote_settings: "RemoteSettingsLike | None" = None,
    vehicle: "Vda5050Target | None" = None,
    global_stop_pause: bool | None = None,
) -> MqttPublisher:
    """Open a real MQTT connection. The only place this module imports paho-mqtt.

    Raises RuntimeError with a clear message if paho-mqtt isn't installed,
    rather than letting an ImportError surface from deep inside this module.
    The initial connect is retried (see connect_with_retry()) - once
    connected, paho-mqtt's own loop_start() background thread already
    handles a later mid-session drop/reconnect on its own, so only the
    first connect needed this.

    The broker only authenticates a credential whose client id starts with the
    credential's prefix, so the client id is explicit (`client_id`). A refused
    login arrives as a CONNACK after `connect()` has returned: this waits up to
    `connack_timeout_seconds` for the broker's answer and raises RuntimeError if
    it is a refusal or does not come, instead of returning a client whose every
    publish would fail. With an `observer` (see observer.py) it also subscribes to
    the AGV's `state` and `connection` topics, again after every reconnect.

    `global_stop` is the guard that follows the global stop of the server (see `global_stop.py`); when it is not given the one of this process is used
    (on as it comes; `HYDRA_UMC_AMR_GLOBAL_STOP=0`, false, no or off switches it off). When it is on, the client subscribes to the announcement after every reconnect and feeds the
    guard, which the publisher asks before it sends anything that moves the vehicle. When a stop is announced the vehicle is also sent `startPause`, once per stop and
    again after a reconnect (`HYDRA_UMC_AMR_GLOBAL_STOP_PAUSE=0`, or `global_stop_pause=False`, switches that off). The vehicle is `vehicle`, or the one of the
    observer, the job entry or the zone interlock. Nothing is resumed when the stop ends.

    `zone_interlock` (zone_interlock.py) subscribes to the occupancy of the zones and pauses a vehicle about to enter an occupied one; `state_reporter`
    (state_report.py) publishes the observed state after each state message. The interlock also gets its timer started (`ZoneInterlock.start`), so that silence is acted on. Both are off unless their own switch is on.

    `remote_settings` (remote_settings.py) follows the retained switches of Server Admin on `hydra/bridges/amr/settings`; it subscribes and acts only when the host
    of the bridge allows it (`HYDRA_UMC_AMR_REMOTE_SETTINGS=1`).
    """

    if password is not None and username is None:
        raise ValueError("password was given without a username - MQTT credentials need both")

    try:
        import paho.mqtt.client as mqtt  # type: ignore[import-untyped]
    except ImportError as error:
        raise RuntimeError(
            "paho-mqtt is not installed - install it to publish real VDA 5050 orders "
            "(this module's payload-building/gating logic works and is tested without it)"
        ) from error
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
    # the credentials and TLS of this service's environment (HYDRA_MQTT_*), unless the caller gave a user name explicitly
    apply_connection_settings(client, settings_from_env(), username=username, password=password)
    client.reconnect_delay_set(min_delay=1, max_delay=30)

    guard = global_stop if global_stop is not None else process_guard()
    follow = follow_on_connect(guard)
    stop_pause: _StopPause | None = None
    if follow is not None and (global_stop_pause_from_environment() if global_stop_pause is None else global_stop_pause):
        # the observer, the job entry and the interlock each already name the vehicle
        named = vehicle or next((t for t in (getattr(part, "_target", None) for part in (observer, job_entry, zone_interlock)) if t is not None), None)
        if named is None:
            _LOG.warning("no vehicle is named: a global stop refuses what moves it but sends it no startPause")
        else:
            stop_pause = _StopPause(guard, named)
    answered = threading.Event()
    refusal: list[str] = []

    def on_connect(client: object, userdata: object, flags: object, reason_code: object, properties: object = None) -> None:
        if getattr(reason_code, "is_failure", False):
            refusal.append(str(reason_code))
        else:
            # the stop first: a retained SAFE_STOP is not overtaken by anything that brings work
            if stop_pause is not None:
                stop_pause.forget()  # the retained announcement is delivered again
            if follow is not None:
                follow(client)
            if announces:
                client.publish(AVAILABILITY_TOPIC, "online", qos=1, retain=True)  # type: ignore[attr-defined,call-arg]
            if observer is not None:
                client.subscribe(observer.subscriptions())  # type: ignore[attr-defined]
            if job_entry is not None:
                subscriptions = job_entry.subscriptions()
                if subscriptions:
                    client.subscribe(subscriptions)  # type: ignore[attr-defined]
            if zone_interlock is not None:
                subscriptions = zone_interlock.subscriptions()
                if subscriptions:
                    client.subscribe(subscriptions)  # type: ignore[attr-defined]
            if remote_settings is not None:
                subscriptions = remote_settings.subscriptions()
                if subscriptions:
                    client.subscribe(subscriptions)  # type: ignore[attr-defined]
        answered.set()

    def on_disconnect(client: object, userdata: object, *args: object) -> None:
        _LOG.warning("the MQTT connection to the broker was lost; the client reconnects on its own")

    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    # the server shows the bridge as unknown without this: "online" once connected, "offline" by the broker when the link dies
    announces = callable(getattr(client, "will_set", None))
    if announces:
        client.will_set(AVAILABILITY_TOPIC, "offline", qos=1, retain=True)
    if observer is not None or follow is not None or job_entry is not None or zone_interlock is not None or remote_settings is not None:

        def on_message(_client: object, _userdata: object, message: object) -> None:
            if follow is not None and message.topic == guard.topic:  # type: ignore[attr-defined]
                guard.observe(bytes(message.payload))  # type: ignore[attr-defined]  # retained or not: it is the state
                if stop_pause is not None:
                    stop_pause.step(client)  # type: ignore[arg-type]
            elif remote_settings is not None and remote_settings.handles(message.topic):  # type: ignore[attr-defined]
                remote_settings.on_message(client, bytes(message.payload))  # type: ignore[attr-defined]  # retained or not: it is the state of the switches
            elif job_entry is not None and job_entry.handles(message.topic):  # type: ignore[attr-defined]
                job_entry.on_message(client, message.topic, bytes(message.payload), retained=bool(getattr(message, "retain", False)))  # type: ignore[attr-defined]
            elif zone_interlock is not None and zone_interlock.handles(message.topic):  # type: ignore[attr-defined]
                zone_interlock.on_message(message.topic, bytes(message.payload))  # type: ignore[attr-defined]
                zone_interlock.step(client)  # type: ignore[attr-defined]
            elif observer is not None:
                observer.on_message(message.topic, bytes(message.payload))  # type: ignore[attr-defined]
                if zone_interlock is not None:
                    zone_interlock.step(client)  # type: ignore[attr-defined]
                if state_reporter is not None:
                    state_reporter.maybe_publish(client)  # type: ignore[attr-defined]

        def guarded(_client: object, _userdata: object, message: object) -> None:
            try:
                on_message(_client, _userdata, message)
            except Exception:  # noqa: BLE001 - nothing a message does may end the network loop
                _LOG.exception("could not handle a message of %s", getattr(message, "topic", "?"))

        client.on_message = guarded

    def connect() -> None:
        client.connect(host, port, keepalive=keepalive_seconds)

    connect_with_retry(
        connect,
        max_attempts=max_connect_attempts,
        retry_delay_seconds=connect_retry_delay_seconds,
    )
    client.loop_start()
    if not answered.wait(connack_timeout_seconds):
        client.loop_stop()
        raise RuntimeError(f"the MQTT broker did not answer the connection within {connack_timeout_seconds}s")
    if refusal:
        client.loop_stop()
        raise RuntimeError(f"the MQTT broker refused the connection: {refusal[0]}")
    start_timer = getattr(zone_interlock, "start", None)
    if start_timer is not None:
        start_timer(client)  # silence is acted on as well as messages
    return client


class _StopPause:
    """Sends `startPause` once for each announced global stop. A publish that fails is tried again at the next announcement."""

    def __init__(self, guard: GlobalStopGuard, target: "Vda5050Target") -> None:
        self._guard = guard
        self._target = target
        self._publisher = Vda5050Publisher(global_stop=guard)
        self._sent = False

    def forget(self) -> None:
        self._sent = False

    def step(self, client: MqttPublisher) -> None:
        if not self._guard.blocks():
            self._sent = False
            return
        if self._sent:
            return
        pause = AmrDispatch(True, AmrCoordinator.START_PAUSE, "global stop announced", channel="instantActions")
        result = self._publisher.publish(client, self._target, None, None, pause)
        self._sent = result.published
        if not result.published:
            _LOG.error("the startPause of the global stop was not published: %s", result.reason)


class JobEntryLike(Protocol):
    """What `open_mqtt_client` needs of the job entry (`AmrJobEntry`)."""

    def subscriptions(self) -> list[tuple[str, int]]: ...
    def handles(self, topic: str) -> bool: ...
    def on_message(self, client: MqttPublisher, topic: str, payload: bytes, *, retained: bool = False) -> object: ...


class RemoteSettingsLike(Protocol):
    """What `open_mqtt_client` needs of the remote settings (`RemoteSettings`)."""

    def subscriptions(self) -> list[tuple[str, int]]: ...
    def handles(self, topic: str) -> bool: ...
    def on_message(self, client: object, payload: bytes) -> object: ...


class ZoneInterlockLike(Protocol):
    """What `open_mqtt_client` needs of the zone interlock (`ZoneInterlock`)."""

    def subscriptions(self) -> list[tuple[str, int]]: ...
    def handles(self, topic: str) -> bool: ...
    def on_message(self, topic: str, payload: bytes) -> None: ...
    def step(self, client: MqttPublisher) -> object: ...


class StateReporterLike(Protocol):
    """What `open_mqtt_client` needs of the state reporter (`StateReporter`)."""

    def maybe_publish(self, client: MqttPublisher) -> bool: ...


class Observer(Protocol):
    """What `open_mqtt_client` needs of an observer (`Vda5050Observer`)."""

    def subscriptions(self) -> list[tuple[str, int]]: ...
    def on_message(self, topic: str, payload: bytes) -> None: ...


@dataclass(frozen=True)
class PublishResult:
    published: bool
    reason: str
    topic: str | None = None


def _utc_timestamp() -> str:
    """The ISO 8601 UTC time with milliseconds that VDA 5050 asks for in every header."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _valid_timestamp(value: object) -> bool:
    if not isinstance(value, str) or not value:
        return False
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return False
    return parsed.tzinfo is not None and parsed.utcoffset() == timezone.utc.utcoffset(None)


class Vda5050Publisher:
    """Build and publish a real VDA 5050 message for one already-gated AmrDispatch.

    VDA 5050 refuses a new order that reuses the `orderId` of an earlier one with `orderUpdateId` 0, and a bridge that restarts counts its `headerId` from the beginning again:
    an `orderId` made from the header id alone then collides with the orders of the previous run. The publisher therefore adds a random token of its own to the `orderId`,
    to the `actionId` and to the `nodeId` (one per publisher, so it differs after every restart; the AGV correlates its action states by `actionId`),
    unless the caller names the order (`order_id`, for example the job id).

    `header_id` and `timestamp_iso` may be left out (None): the publisher then counts the header ids itself, per topic, and stamps the current UTC time.
    When a caller does give them they must be a non-negative integer and an ISO 8601 UTC timestamp, which VDA 5050 requires.
    """

    def __init__(self, clock: Callable[[], str] = _utc_timestamp, *, global_stop: GlobalStopGuard | None = None) -> None:
        # while the server announces a global stop (and the switch is on) nothing that moves the vehicle is published; the abort actions always are
        self._global_stop = global_stop if global_stop is not None else process_guard()
        self._session = secrets.token_hex(4)
        self._clock = clock
        self._header_ids: dict[str, int] = {}
        self._lock = threading.Lock()

    def _next_header_id(self, topic: str) -> int:
        with self._lock:
            self._header_ids[topic] = self._header_ids.get(topic, 0) + 1
            return self._header_ids[topic]

    def publish_route(self, client: MqttPublisher, target: Vda5050Target, route: AmrRouteDispatch, order_id: str | None = None) -> PublishResult:
        """Publish the multi-node order of a route the coordinator accepted. A refused route never reaches the network, and a global stop blocks it like any movement."""
        if not route.accepted:
            return PublishResult(False, route.reason)
        if self._global_stop.blocks():
            return PublishResult(False, self._global_stop.reason())
        if not route.nodes or not route.map_id:
            return PublishResult(False, "the route has no nodes or no map_id - refusing to publish a non-spec-compliant order")
        topic = target.topic("order")
        header_id = self._next_header_id(topic)
        payload = {
            "headerId": header_id,
            "timestamp": self._clock(),
            "version": target.protocol_version,
            "manufacturer": target.manufacturer,
            "serialNumber": target.serial_number,
            "orderId": order_id or f"hydra-umc-{self._session}-{header_id}",
            "orderUpdateId": 0,
            "nodes": list(route.nodes),
            "edges": list(route.edges),
        }
        try:
            message = json.dumps(payload, allow_nan=False)
        except ValueError as error:
            return PublishResult(False, f"the message cannot be encoded as JSON: {error}", topic)
        try:
            result = client.publish(topic, message)
        except OSError as error:
            return PublishResult(False, f"MQTT publish failed: {error}", topic)
        rc = getattr(result, "rc", 0)
        if rc != 0:
            return PublishResult(False, f"MQTT publish not queued (rc={rc})", topic)
        return PublishResult(True, "queued for MQTT delivery (rc=0) - not a confirmed AGV acceptance", topic)

    def publish(
        self,
        client: MqttPublisher,
        target: Vda5050Target,
        header_id: int | None,
        timestamp_iso: str | None,
        dispatch: AmrDispatch,
        order_id: str | None = None,
    ) -> PublishResult:
        # A rejected dispatch (the shared SDK gate already said no) must
        # never reach the network - the transport layer is not a second
        # place to reconsider a safety decision already made.
        if not dispatch.accepted:
            return PublishResult(False, dispatch.reason)
        if dispatch.action not in AmrCoordinator.ABORT_ACTIONS and self._global_stop.blocks():
            return PublishResult(False, self._global_stop.reason())

        topic = target.topic(dispatch.channel)
        if header_id is None:
            header_id = self._next_header_id(topic)
        elif not isinstance(header_id, int) or isinstance(header_id, bool) or header_id < 0:
            return PublishResult(False, f"header_id must be a non-negative integer, got {header_id!r}", topic)
        if timestamp_iso is None:
            timestamp_iso = self._clock()
        elif not _valid_timestamp(timestamp_iso):
            return PublishResult(False, f"timestamp_iso must be an ISO 8601 UTC timestamp, got {timestamp_iso!r}", topic)

        header = {
            "headerId": header_id,
            "timestamp": timestamp_iso,
            "version": target.protocol_version,
            "manufacturer": target.manufacturer,
            "serialNumber": target.serial_number,
        }
        wire_type = AmrCoordinator.VDA_ACTION_TYPES.get(dispatch.action)
        unique = f"{dispatch.action.lower()}-{self._session}-{header_id}"
        action = {"actionId": unique, "actionType": wire_type, "blockingType": "HARD"} if wire_type else None

        if dispatch.channel == "instantActions":
            if action is None:
                return PublishResult(False, f"{dispatch.action} has no VDA 5050 instant action type", topic)
            # HARD blocks everything else, per VDA 5050's own real blockingType enum
            # (NONE/SOFT/SINGLE/HARD) - a cancel-order-class action must preempt, not
            # queue behind whatever the AGV is already doing.
            # The official VDA 5050 2.0.0 instantActions schema names the action field "actionName" (its order schema says "actionType"), so an
            # instant action carries both with the same value: a fleet manager reading either finds it.
            payload = {**header, "actions": [{**action, "actionName": wire_type}]}
        else:
            node: dict[str, object] = {
                "nodeId": unique,
                "sequenceId": 0,
                "released": True,
                # a movement is the node itself: it carries no action type
                "actions": [action] if action else [],
            }
            # nodePosition is only meaningful for a movement action -
            # PICK_LOAD/DROP_LOAD resolve no coordinate (see coordinator.py's
            # own _MOVEMENT_ACTIONS), and VDA 5050 allows an omitted
            # nodePosition for a node the AGV already has a fixed location
            # for.
            if dispatch.local_x is not None and dispatch.local_y is not None:
                # VDA 5050 2.0.0's own real <nodePosition> schema
                # requires x, y AND mapId together
                # (github.com/VDA5050/VDA5050/blob/2.0.0/json_schemas/order.schema) -
                # a message with x/y but no mapId is not spec-valid, so a
                # dispatch missing one (which should never happen once a
                # real AmrCoordinator resolved local_x/local_y from a real
                # FrameTransform - see that class's own required map_id
                # field) is refused here rather than published anyway.
                if not dispatch.map_id:
                    return PublishResult(False, "movement dispatch is missing a real map_id - refusing to publish a non-spec-compliant nodePosition", topic)
                node["nodePosition"] = {"x": dispatch.local_x, "y": dispatch.local_y, "mapId": dispatch.map_id}
            payload = {
                **header,
                "orderId": order_id or f"hydra-umc-{self._session}-{header_id}",
                "orderUpdateId": 0,
                "nodes": [node],
                # A single-node order has nothing to traverse - this bridge
                # was never meant to plan a multi-waypoint route (see this
                # module's own docstring), so an empty edge list is the
                # real, correct shape here, not a placeholder.
                "edges": [],
            }

        try:
            # allow_nan=False: JSON has no NaN/Infinity, and an AGV cannot read them
            message = json.dumps(payload, allow_nan=False)
        except ValueError as error:
            return PublishResult(False, f"the message cannot be encoded as JSON: {error}", topic)
        try:
            result = client.publish(topic, message)
        except OSError as error:
            return PublishResult(False, f"MQTT publish failed: {error}", topic)

        # paho-mqtt's own real Client.publish() does NOT raise on "not
        # connected" - it returns an MQTTMessageInfo whose own `.rc` field
        # (mqtt.MQTT_ERR_SUCCESS == 0 on success, MQTT_ERR_NO_CONN == 4
        # with no live connection, among other real paho-mqtt result
        # codes) is the only real signal a caller gets. Read
        # defensively (`getattr`, default 0/success) rather than assumed
        # present, since a minimal test double's own return value may not
        # carry it.
        rc = getattr(result, "rc", 0)
        if rc != 0:
            return PublishResult(False, f"MQTT publish not queued (rc={rc})", topic)

        # Honest about what this actually confirms: the local MQTT client
        # queued the message for delivery (rc == MQTT_ERR_SUCCESS). It
        # does NOT mean the broker delivered it, nor that the AGV itself
        # received or accepted the order - VDA 5050's own real
        # acceptance/execution ACK arrives later, asynchronously, on that
        # AGV's own state topic (see observer.py), which is not correlated
        # to individual orders here.
        return PublishResult(True, "queued for MQTT delivery (rc=0) - not a confirmed AGV acceptance", topic)
