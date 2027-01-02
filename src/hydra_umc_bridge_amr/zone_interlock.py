# =============================================================================
# HYDRA-UMC-BRIDGE-AMR - Zone interlock: an occupied zone pauses the vehicles that are about to enter it
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""Pause an AGV whose next node lies in a zone that is occupied, and let it go on when the zone is free.

The zone of a node comes from the plant graph (`zone` of the node, see plant_graph.py). What is occupied comes from a message on `HYDRA_UMC_AMR_ZONE_TOPIC`
(default `hydra/safety/zones/occupied`): `{"occupied": ["press-1"], "observed_at": <milliseconds>}`, with an optional `"known": false` that says the emitter could not see
the zones (then the empty list is not "free" and the reading is UNKNOWN, whatever `occupied` holds; without the field it reads as before). The next node is the lowest `sequenceId` of the vehicle's own
`nodeStates`. The rules:

* a vehicle that is already inside an occupied zone and still driving in it (its last node and its next node are both in that zone) is paused too: somebody has come in
  while it was there. `HYDRA_UMC_AMR_ZONE_INSIDE=ignore` leaves such a vehicle running (default `pause`);
* VDA 5050 `startPause` is a safety action and is always forwarded; the way back, `stopPause`, goes through the coordinator's gate (cell READY and the vehicle read as
  HOLDING) and is sent only to a vehicle THIS interlock paused: one paused by anybody else stays paused;
* a `startPause` that the vehicle has not confirmed (its `state` does not say `paused`) is sent again every `HYDRA_UMC_AMR_ZONE_PAUSE_RETRY_S` seconds (default 2)
  for as long as the zone stays blocked, because a publish is only queued, never confirmed;
* a message stamped more than `HYDRA_UMC_AMR_ZONE_MAX_FUTURE_S` seconds (default 2) ahead of this clock is not believed (a clock that runs ahead, or a forged stamp, would
  otherwise freeze the reading as "fresh" and make every later real message look like a replay);
* the vehicle is looked at again every `HYDRA_UMC_AMR_ZONE_TICK_S` seconds (default 1, `0` switches the timer off), not only when a message arrives: an occupancy that ages out
  while nobody speaks becomes UNKNOWN and is acted on;
* a vehicle that falls silent (its last `state` is too old, or its connection is not ONLINE) keeps its last known next node: if that zone is blocked it is sent `startPause`,
  and nothing is ever resumed from a state that is not current. `HYDRA_UMC_AMR_ZONE_SILENCE_PAUSE=0` restores the old behaviour (nothing is sent to a silent vehicle);
* an occupancy message that was never heard, is unreadable or is older than the maximum age counts as UNKNOWN. `HYDRA_UMC_AMR_ZONE_UNKNOWN` says what that means:
  `pause` (default, the conservative one: a zone that cannot be read is treated as occupied) or `ignore`.

Off by default: `HYDRA_UMC_AMR_ZONE_INTERLOCK=1` switches it on; without it the bridge subscribes to nothing and pauses nothing. Nothing here has run against a real AGV
or a real occupancy source.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from typing import Callable

from hydra_umc_sdk.bridge_contract import CellState

from .coordinator import AmrCoordinator, AmrDispatch
from .mqtt_transport import MqttPublisher, Vda5050Publisher, Vda5050Target
from .observer import Vda5050Observer, next_node_of
from .plant_graph import PlantGraph

ENABLE_ENVIRONMENT = "HYDRA_UMC_AMR_ZONE_INTERLOCK"
TOPIC_ENVIRONMENT = "HYDRA_UMC_AMR_ZONE_TOPIC"
MAX_AGE_ENVIRONMENT = "HYDRA_UMC_AMR_ZONE_MAX_AGE_S"
UNKNOWN_ENVIRONMENT = "HYDRA_UMC_AMR_ZONE_UNKNOWN"
RETRY_ENVIRONMENT = "HYDRA_UMC_AMR_ZONE_PAUSE_RETRY_S"
FUTURE_ENVIRONMENT = "HYDRA_UMC_AMR_ZONE_MAX_FUTURE_S"
TICK_ENVIRONMENT = "HYDRA_UMC_AMR_ZONE_TICK_S"
SILENCE_ENVIRONMENT = "HYDRA_UMC_AMR_ZONE_SILENCE_PAUSE"
INSIDE_ENVIRONMENT = "HYDRA_UMC_AMR_ZONE_INSIDE"
UNKNOWN_NODE_ENVIRONMENT = "HYDRA_UMC_AMR_INTERLOCK_UNKNOWN_NODE"  # pause (default) or ignore
DEFAULT_TICK_SECONDS = 1.0
DEFAULT_TOPIC = "hydra/safety/zones/occupied"
DEFAULT_MAX_AGE_SECONDS = 5.0
DEFAULT_PAUSE_RETRY_SECONDS = 2.0
DEFAULT_MAX_FUTURE_SECONDS = 2.0
MAX_MESSAGE_BYTES = 64 * 1024
_LOG = logging.getLogger(__name__)


def _positive_seconds(value: float | None, environment: str, default: float, what: str) -> float:
    if value is None:
        raw = os.environ.get(environment, "").strip()
        value = float(raw) if raw else default
    if not value > 0:
        raise ValueError(f"{what} must be positive")
    return float(value)


class ZoneInterlock:
    def __init__(
        self,
        graph: PlantGraph,
        observer: Vda5050Observer,
        coordinator: AmrCoordinator,
        publisher: Vda5050Publisher,
        target: Vda5050Target,
        cell_state: Callable[[], CellState],
        *,
        enabled: bool | None = None,
        topic: str | None = None,
        max_age_seconds: float | None = None,
        unknown: str | None = None,
        pause_retry_seconds: float | None = None,
        max_future_seconds: float | None = None,
        tick_seconds: float | None = None,
        silence_pause: bool | None = None,
        inside: str | None = None,
        unknown_node: str | None = None,
        wall_clock_ms: Callable[[], float] = lambda: time.time() * 1000.0,
    ) -> None:
        self._graph, self._observer, self._coordinator = graph, observer, coordinator
        self._publisher, self._target, self._cell_state = publisher, target, cell_state
        self.enabled = os.environ.get(ENABLE_ENVIRONMENT, "").strip() == "1" if enabled is None else bool(enabled)
        self.topic = topic or os.environ.get(TOPIC_ENVIRONMENT, "").strip() or DEFAULT_TOPIC
        if max_age_seconds is None:
            raw = os.environ.get(MAX_AGE_ENVIRONMENT, "").strip()
            max_age_seconds = float(raw) if raw else DEFAULT_MAX_AGE_SECONDS
        if not max_age_seconds > 0:
            raise ValueError("the maximum age of the occupancy must be positive")
        self._max_age_ms = float(max_age_seconds) * 1000.0
        self._retry_ms = _positive_seconds(pause_retry_seconds, RETRY_ENVIRONMENT, DEFAULT_PAUSE_RETRY_SECONDS, "the pause retry interval") * 1000.0
        self._max_future_ms = _positive_seconds(max_future_seconds, FUTURE_ENVIRONMENT, DEFAULT_MAX_FUTURE_SECONDS, "the tolerated lead of a stamp") * 1000.0
        policy = (unknown or os.environ.get(UNKNOWN_ENVIRONMENT, "").strip() or "pause").lower()
        if policy not in ("pause", "ignore"):
            raise ValueError("the policy for an unknown occupancy must be pause or ignore")
        self._unknown = policy
        inside_policy = (inside or os.environ.get(INSIDE_ENVIRONMENT, "").strip() or "pause").lower()
        if inside_policy not in ("pause", "ignore"):
            raise ValueError("the policy for a vehicle inside an occupied zone must be pause or ignore")
        self._inside = inside_policy
        node_policy = (unknown_node or os.environ.get(UNKNOWN_NODE_ENVIRONMENT, "").strip() or "pause").lower()
        if node_policy not in ("pause", "ignore"):
            raise ValueError("the policy for a node that is not in the graph must be pause or ignore")
        self._unknown_node = node_policy
        self._wall = wall_clock_ms
        self._occupied: frozenset[str] | None = None
        self._observed_ms = 0.0
        self._seen = True  # False when the last message said `known: false`
        self._paused_by_us = False
        self._pause_sent_ms = 0.0
        if tick_seconds is None:
            raw = os.environ.get(TICK_ENVIRONMENT, "").strip()
            tick_seconds = float(raw) if raw else DEFAULT_TICK_SECONDS
        if not 0 <= tick_seconds <= 3600:
            raise ValueError("the tick of the interlock must be 0 (off) or a number of seconds up to 3600")
        self.tick_seconds = float(tick_seconds)
        self._silence_pause = os.environ.get(SILENCE_ENVIRONMENT, "").strip() != "0" if silence_pause is None else bool(silence_pause)
        self._step_lock = threading.Lock()  # the MQTT thread and the timer both call step()
        self._stop_ticking = threading.Event()
        self._ticker: threading.Thread | None = None

    def set_unknown_policy(self, policy: str) -> None:
        """What an occupancy that cannot be read means from now on: `pause` (the conservative one) or `ignore`."""
        if policy not in ("pause", "ignore"):
            raise ValueError("the policy for an unknown occupancy must be pause or ignore")
        self._unknown = policy

    def subscriptions(self) -> list[tuple[str, int]]:
        return [(self.topic, 1)] if self.enabled else []

    def handles(self, topic: str) -> bool:
        return self.enabled and topic == self.topic

    def on_message(self, topic: str, payload: bytes) -> None:
        """Take one occupancy message. Anything unreadable leaves the last reading to age out (and so become UNKNOWN)."""
        if not self.handles(topic) or len(payload) > MAX_MESSAGE_BYTES:
            return
        try:
            body = json.loads(payload)
        except Exception:  # noqa: BLE001 - not JSON, too deep, bad encoding
            return
        zones = body.get("occupied") if isinstance(body, dict) else None
        stamp = body.get("observed_at") if isinstance(body, dict) else None
        if not isinstance(zones, list) or not all(isinstance(z, str) for z in zones):
            return
        known = body.get("known", True)
        if not isinstance(known, bool):
            return  # a field of the contract with the wrong type: the message is not believed
        if isinstance(stamp, bool) or not isinstance(stamp, (int, float)) or stamp < self._observed_ms:
            return  # no stamp, or a replay of an older message
        if stamp > self._wall() + self._max_future_ms:
            return  # stamped in the future: not believed, and it must not become the newest stamp
        self._occupied = frozenset(zones)
        self._seen = known
        self._observed_ms = float(stamp)

    def occupied(self) -> frozenset[str] | None:
        """The occupied zones, or None (UNKNOWN) when nothing current has been heard."""
        now = self._wall()
        if self._occupied is None or not self._seen or now - self._observed_ms > self._max_age_ms or self._observed_ms - now > self._max_future_ms:
            return None
        return self._occupied

    def _blocked(self, zone: str | None) -> bool:
        if zone is None:
            return False
        occupied = self.occupied()
        if occupied is None:
            return self._unknown == "pause"
        return zone in occupied

    def _must_pause(self, next_zone: str | None, inside: str | None) -> bool:
        """The zone of the next node is blocked, whether the vehicle is about to enter it or is already driving in it (unless the host says to leave that one running)."""
        if next_zone == inside and self._inside == "ignore":
            return False
        return self._blocked(next_zone)

    def _may_head_into_a_blocked_zone(self, next_node: str | None) -> bool:
        """A node the graph does not know (an order by coordinates) has no zone: with any zone occupied, or an occupancy that cannot be read, it cannot be told apart."""
        if self._unknown_node == "ignore" or not next_node or next_node in self._graph.nodes:
            return False
        occupied = self.occupied()
        return self._unknown == "pause" if occupied is None else bool(occupied)

    def start(self, client: MqttPublisher) -> None:
        """Look at the vehicle on a timer too, so that silence is acted on. Does nothing with a tick of 0 or when the timer already runs."""
        if not self.tick_seconds or (self._ticker is not None and self._ticker.is_alive()):
            return
        self._stop_ticking = stop = threading.Event()

        def run() -> None:
            while not stop.wait(self.tick_seconds):
                try:
                    self.step(client)
                except Exception:  # noqa: BLE001 - the timer must outlive one bad step
                    _LOG.exception("the zone interlock could not look at the vehicle")

        self._ticker = threading.Thread(target=run, name="hydra-amr-zone-interlock", daemon=True)
        self._ticker.start()

    def stop(self) -> None:
        """End the timer of start()."""
        self._stop_ticking.set()
        if self._ticker is not None:
            self._ticker.join(timeout=5.0)
            self._ticker = None

    def step(self, client: MqttPublisher) -> str | None:
        """Look at the vehicle once; return "pause", "resume" or None for what was sent. Never raises on a publish failure."""
        if not self.enabled:
            return None
        with self._step_lock:
            return self._step(client)

    def _pause(self, client: MqttPublisher, reason: str) -> str | None:
        now = self._wall()
        if self._paused_by_us and now - self._pause_sent_ms < self._retry_ms:
            return None  # asked a moment ago; the vehicle has not said yet
        dispatch = AmrDispatch(True, AmrCoordinator.START_PAUSE, reason, channel="instantActions")
        if self._publisher.publish(client, self._target, None, None, dispatch).published:
            self._paused_by_us = True
            self._pause_sent_ms = now
            return "pause"
        return None

    def _step(self, client: MqttPublisher) -> str | None:
        seen = self._observer.snapshot()
        if seen is None:
            return self._step_silent(client)
        state = seen[0]
        next_node = self._observer.next_node_id
        next_zone = self._graph.zone_of(next_node)
        inside = self._graph.zone_of(self._observer.last_node_id)
        blocked = self._must_pause(next_zone, inside) or self._may_head_into_a_blocked_zone(next_node)
        paused = state.get("paused") is True
        if blocked and not paused:
            where = "around the vehicle" if next_zone == inside else "ahead"
            return self._pause(client, f"the zone {next_zone} {where} is occupied or unreadable")
        if not blocked and self._paused_by_us:
            if not paused and state.get("driving") is True:
                self._paused_by_us = False  # somebody else already let it go
                return None
            dispatch = self._coordinator.resume(self._cell_state(), self._observer.machine_state())
            if dispatch.accepted and self._publisher.publish(client, self._target, None, None, dispatch).published:
                self._paused_by_us = False
                return "resume"
        return None

    def _step_silent(self, client: MqttPublisher) -> str | None:
        """The vehicle is silent: only a pause may be sent, from what it said last. Nothing is resumed, and a vehicle never heard is not addressed."""
        if not self._silence_pause:
            return None
        last = self._observer.last_known_state()
        if last is None or last.get("paused") is True:
            return None
        next_zone = self._graph.zone_of(next_node_of(last))
        inside = self._graph.zone_of(self._observer.last_node_id)
        if not self._must_pause(next_zone, inside):
            return None
        return self._pause(client, f"the vehicle is silent and the zone {next_zone} is occupied or unreadable")
