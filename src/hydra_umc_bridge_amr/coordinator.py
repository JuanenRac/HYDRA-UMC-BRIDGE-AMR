# =============================================================================
# HYDRA-UMC-BRIDGE-AMR - AMR/AGV coordinate-frame and order coordinator
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""Map a correlated cell job onto a real AMR-local order, never raw motion.

This module deliberately never avoids an obstacle - it does exactly two real
things (a route over the lanes of the plant graph, `dispatch_route`, is optional
and planned only when a graph is given; see plant_graph.py): (1) a real, hand-checkable 2D rigid-body transform
from the factory's own shared coordinate frame into a specific AMR's local
frame (every fleet has its own origin/heading on the factory floor), and
(2) maps a job phase onto a minimal, VDA 5050-inspired order action name.
Real-time navigation, localization and obstacle avoidance stay the AMR's
own onboard authority, or its fleet manager's (MiR/Omron-class REST/
WebSocket, or an open-source stack's own 2D navigation topics) - reached
only through a future, separately deployed transport adapter.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from hydra_umc_sdk.bridge_contract import BridgeJob, CellState, JobPhase, MachineState
from hydra_umc_sdk.phase_coordinator import PhaseCoordinator

from .plant_graph import PlantGraph
from hydra_umc_bridge_amr.finite import is_finite


@dataclass(frozen=True)
class FrameTransform:
    """A real, hand-checkable 2D rigid-body transform between two frames.

    `origin_x`/`origin_y`/`heading_rad` describe where this AMR's own local
    origin sits, and how it is rotated, expressed in the shared factory
    frame - the exact real quantity a site survey or fleet-manager
    configuration would hand this bridge, not something guessed at.
    """

    origin_x: float
    origin_y: float
    heading_rad: float
    # A real VDA 5050 2.0.0 <nodePosition> requires x, y AND mapId (see
    # github.com/VDA5050/VDA5050/blob/2.0.0/json_schemas/order.schema -
    # "required": ["x", "y", "mapId"]) - this bridge's own emitted order
    # previously had no concept of a map at all, so it could never be
    # spec-compliant regardless of how correct the x/y transform itself
    # was. Required (no default) on purpose: a real map identity has to
    # come from that AMR's own validated site-survey/fleet profile, never
    # invented here just to fill the field.
    map_id: str
    # The factory-frame area the AMR may be sent to, (min_x, max_x, min_y, max_y)
    # in the same units as x/y. None means no limit is configured: a site sets its
    # own (the AMR's navigable area), nothing here guesses one.
    bounds: tuple[float, float, float, float] | None = None

    def __post_init__(self) -> None:
        if not all(is_finite(value) for value in (self.origin_x, self.origin_y, self.heading_rad)):
            raise ValueError("FrameTransform origin and heading must be finite")
        if not self.map_id:
            raise ValueError("FrameTransform.map_id must be a real, non-empty map identity")
        if self.bounds is not None:
            if len(self.bounds) != 4 or not all(is_finite(value) for value in self.bounds):
                raise ValueError("FrameTransform.bounds must be four finite numbers (min_x, max_x, min_y, max_y)")
            if self.bounds[0] >= self.bounds[1] or self.bounds[2] >= self.bounds[3]:
                raise ValueError("FrameTransform.bounds must have min < max on both axes")

    @staticmethod
    def _require_finite_point(x: float, y: float) -> None:
        if not is_finite(x) or not is_finite(y):
            raise ValueError("coordinate x/y must be finite")

    def to_local(self, x: float, y: float) -> tuple[float, float]:
        """Factory-frame (x, y) -> this AMR's own local-frame (x, y)."""

        self._require_finite_point(x, y)
        if self.bounds is not None and not (self.bounds[0] <= x <= self.bounds[1] and self.bounds[2] <= y <= self.bounds[3]):
            raise ValueError(f"point ({x}, {y}) is outside the configured area {self.bounds}")
        dx, dy = x - self.origin_x, y - self.origin_y
        cos_h, sin_h = math.cos(self.heading_rad), math.sin(self.heading_rad)
        local_x, local_y = dx * cos_h + dy * sin_h, -dx * sin_h + dy * cos_h
        # Two finite numbers can still overflow when subtracted (1e308 - -1e308): the result is what is sent.
        if not (is_finite(local_x) and is_finite(local_y)):
            raise ValueError("the AMR-local coordinate is not finite")
        return local_x, local_y

    def to_factory(self, x: float, y: float) -> tuple[float, float]:
        """This AMR's own local-frame (x, y) -> factory-frame (x, y) - the real inverse of `to_local`."""

        self._require_finite_point(x, y)
        cos_h, sin_h = math.cos(self.heading_rad), math.sin(self.heading_rad)
        dx = x * cos_h - y * sin_h
        dy = x * sin_h + y * cos_h
        return dx + self.origin_x, dy + self.origin_y


@dataclass(frozen=True)
class AmrDispatch:
    accepted: bool
    action: str
    reason: str
    # Populated only for a movement action (see _MOVEMENT_ACTIONS below) -
    # the real AMR-local target this job's factory-frame x/y resolved to.
    # None for a non-movement order action (PICK_LOAD/DROP_LOAD/
    # CANCEL_ORDER), which never needed a coordinate at all.
    local_x: float | None = None
    local_y: float | None = None
    # The map this local_x/local_y pair is expressed against - see
    # FrameTransform.map_id's own comment. Populated alongside
    # local_x/local_y for exactly the same set of actions, None for the
    # same reason local_x/local_y are None otherwise.
    map_id: str | None = None
    mode: str = "plan-only"
    # Real VDA 5050 channel this action belongs on - see AmrCoordinator's
    # own _INSTANT_ACTIONS comment for why this matters for interop, not
    # just labeling.
    channel: str = "order"


@dataclass(frozen=True)
class AmrRouteDispatch:
    """A movement planned on the plant graph: the nodes and edges of ONE VDA 5050 order, or the reason it was refused."""

    accepted: bool
    action: str
    reason: str
    route: tuple[str, ...] = ()
    nodes: tuple[dict, ...] = ()
    edges: tuple[dict, ...] = ()
    map_id: str | None = None
    channel: str = "order"


@dataclass(frozen=True)
class AmrOrderPlan:
    """Static evidence of the real, VDA 5050-inspired order vocabulary."""

    schema_version: str
    mode: str
    actions: tuple[str, ...]
    # Real VDA 5050 channel split - see AmrCoordinator's own
    # _INSTANT_ACTIONS comment. A future transport adapter reads this to
    # know which actions publish to the real "order" topic (queued, part
    # of a route) vs "instantActions" (immediate, bypasses the queue) -
    # VDA 5050 defines these as two genuinely separate MQTT topics, not
    # two labels on the same channel.
    instant_actions: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "mode": self.mode,
            "actions": list(self.actions),
            "instant_actions": list(self.instant_actions),
        }


class AmrCoordinator:
    """Gate jobs and resolve factory-frame targets before a future fleet-manager adapter reaches a real AMR."""

    MOVE_TO_STAGING = "MOVE_TO_STAGING"
    PICK_LOAD = "PICK_LOAD"
    MOVE_TO_DESTINATION = "MOVE_TO_DESTINATION"
    DROP_LOAD = "DROP_LOAD"
    MOVE_TO_HOME = "MOVE_TO_HOME"
    CANCEL_ORDER = "CANCEL_ORDER"  # the internal name of VDA 5050's "cancelOrder" instant action
    START_PAUSE = "START_PAUSE"  # VDA 5050's "startPause" instant action: hold the vehicle where it is, keep its order
    STOP_PAUSE = "STOP_PAUSE"  # VDA 5050's "stopPause" instant action: let a paused vehicle go on (a motion: it goes through the gate)

    # What each action is called on the wire. VDA 5050 action types are
    # case-sensitive camelCase words and only a few exist: pick, drop and
    # cancelOrder are the ones used here. The movement actions have no action
    # type at all - a VDA 5050 AGV moves along the nodes and edges of an order,
    # so the destination node carries no invented action.
    VDA_ACTION_TYPES = {PICK_LOAD: "pick", DROP_LOAD: "drop", CANCEL_ORDER: "cancelOrder", START_PAUSE: "startPause", STOP_PAUSE: "stopPause"}

    _MOVEMENT_ACTIONS = {MOVE_TO_STAGING, MOVE_TO_DESTINATION, MOVE_TO_HOME}

    # Real VDA 5050 (github.com/VDA5050/VDA5050 json_schemas/) publishes
    # 8 real MQTT topics, 2 of which carry actions: "order" (a node/edge
    # route with actions embedded in it - MOVE_TO_*/PICK_LOAD/DROP_LOAD
    # here) and "instantActions" - a SEPARATE topic for commands that
    # bypass the order queue and execute immediately regardless of the
    # AGV's current order state (the spec's own real, documented examples:
    # cancelOrder, startPause, stopPause, stateRequest, factsheetRequest).
    # CANCEL_ORDER was previously modeled identically to the queued
    # actions above - real, but not real VDA 5050 wire compatibility: a
    # fleet manager expecting cancelOrder on the instantActions topic
    # would never see it if this bridge published it as an order action
    # instead. This set is what future transport adapter work reads to
    # route each action to its real, correct topic.
    _INSTANT_ACTIONS = {CANCEL_ORDER, START_PAUSE, STOP_PAUSE}

    # What the ABORT phase sends. cancelOrder is the default (the vehicle drops its order); startPause is the configurable
    # "hold" (the vehicle stops where it is and keeps the order, to be resumed or cancelled later). Both are safety actions
    # and are always forwarded, whatever the cell state.
    ABORT_ACTIONS = (CANCEL_ORDER, START_PAUSE)
    # Both at once: the vehicle drops its order and holds where it is. Two instant actions are published, cancelOrder first.
    ABORT_BOTH = "CANCEL_AND_PAUSE"
    _ABORT_CHOICES = (CANCEL_ORDER, START_PAUSE, ABORT_BOTH)

    _phase_actions = {
        JobPhase.PREPARE: MOVE_TO_STAGING,
        JobPhase.LOAD: PICK_LOAD,
        JobPhase.PROCESS: MOVE_TO_DESTINATION,
        JobPhase.UNLOAD: DROP_LOAD,
        JobPhase.COMPLETE: MOVE_TO_HOME,
        # Always forwarded regardless of cell/machine state (see
        # evaluate_job's own "abort requests are always forwarded"
        # comment) - VDA 5050's own cancelOrder is the real analog of an
        # abort for a fleet order.
        JobPhase.ABORT: CANCEL_ORDER,
    }

    def __init__(self, abort_action: str = CANCEL_ORDER) -> None:
        if abort_action not in self._ABORT_CHOICES:
            raise ValueError(f"abort_action must be one of {self._ABORT_CHOICES}, got {abort_action!r}")
        self._abort_action = abort_action
        # the first action of the abort; for CANCEL_AND_PAUSE the pause follows it (see dispatch_all)
        first = self.CANCEL_ORDER if abort_action == self.ABORT_BOTH else abort_action
        self._phase_actions = {**self._phase_actions, JobPhase.ABORT: first}
        # the shared coordinator holds the steps every bridge has: the table of phases, the gate and the actions that are
        # always forwarded; the target of a movement depends on the vehicle's frame, so this class resolves it
        self._phases = PhaseCoordinator(
            self._phase_actions,
            safe_actions=frozenset({self.CANCEL_ORDER, self.START_PAUSE}),
            extra_actions=(self.STOP_PAUSE,),
        )

    def order_plan(self) -> AmrOrderPlan:
        """Return the static order-action vocabulary without opening any real transport."""

        all_actions = self._phases.vocabulary()
        order_actions = tuple(a for a in all_actions if a not in self._INSTANT_ACTIONS)
        instant_actions = tuple(a for a in all_actions if a in self._INSTANT_ACTIONS)
        if self._abort_action == self.ABORT_BOTH and self.START_PAUSE not in instant_actions:
            instant_actions = (*instant_actions, self.START_PAUSE)
        return AmrOrderPlan("1.1", "plan-only", order_actions, instant_actions)

    def dispatch(self, job: BridgeJob, cell_state: CellState, transform: FrameTransform, observed_machine_state: MachineState | None = None) -> AmrDispatch:
        action = self._phases.action_for(job.phase)
        if action is None:
            return AmrDispatch(False, "none", "job phase has no mapped AMR order action")

        local_x = local_y = None
        map_id = None
        if action in self._MOVEMENT_ACTIONS:
            x_raw, y_raw = job.parameters.get("x"), job.parameters.get("y")
            if x_raw is None or y_raw is None:
                return AmrDispatch(False, action, f"missing required parameter(s) for {action}: x, y")
            try:
                local_x, local_y = transform.to_local(float(x_raw), float(y_raw))
            except ValueError:
                return AmrDispatch(False, action, f"x/y must be real numbers, got x={x_raw!r} y={y_raw!r}")
            map_id = transform.map_id

        # `observed_machine_state` is what the fleet manager reported about this vehicle (see Vda5050Observer.machine_state()); the claim written in the job is not a reading, so without it the SDK gate refuses every productive order (fail-closed)
        decision = self._phases.decide(job, cell_state, observed_machine_state)
        channel = "instantActions" if action in self._INSTANT_ACTIONS else "order"
        return AmrDispatch(decision.accepted, action, decision.reason, local_x, local_y, map_id, channel=channel)

    def dispatch_route(
        self,
        job: BridgeJob,
        cell_state: CellState,
        transform: FrameTransform,
        graph: PlantGraph,
        start_node: str | None,
        observed_machine_state: MachineState | None = None,
    ) -> AmrRouteDispatch:
        """Gate a movement job that names `goal_node` and plan its route on the plant graph, from the node the vehicle last reported.

        The gate is the one of every movement (cell READY, vehicle read as IDLE...). A vehicle whose last node is unknown or not in the graph is refused
        (fail closed): the route would start from a guess.
        """

        action = self._phases.action_for(job.phase)
        if action not in self._MOVEMENT_ACTIONS:
            return AmrRouteDispatch(False, action or "none", "a route is only planned for a movement phase")
        goal = job.parameters.get("goal_node")
        if not isinstance(goal, str) or not goal:
            return AmrRouteDispatch(False, action, "missing required parameter for a route: goal_node")
        decision = self._phases.decide(job, cell_state, observed_machine_state)
        if not decision.accepted:
            return AmrRouteDispatch(False, action, decision.reason)
        if not start_node:
            return AmrRouteDispatch(False, action, "the vehicle did not report its last node: the route would start from a guess")
        try:
            route = graph.route(start_node, goal)
            nodes, edges = graph.order_parts(route, transform.to_local, transform.map_id)
        except ValueError as error:  # NoRouteError and the finite-number check of to_local
            return AmrRouteDispatch(False, action, str(error))
        return AmrRouteDispatch(True, action, decision.reason, tuple(route), tuple(nodes), tuple(edges), transform.map_id)

    def dispatch_all(self, job: BridgeJob, cell_state: CellState, transform: FrameTransform, observed_machine_state: MachineState | None = None) -> tuple[AmrDispatch, ...]:
        """Every dispatch the job asks for: one, or two for an ABORT configured as CANCEL_AND_PAUSE (cancelOrder, then startPause).

        Both are safety actions and are always forwarded; a transport publishes them in this order.
        """

        first = self.dispatch(job, cell_state, transform, observed_machine_state)
        if self._abort_action == self.ABORT_BOTH and job.phase is JobPhase.ABORT:
            pause = AmrDispatch(True, self.START_PAUSE, f"{self.START_PAUSE} is always forwarded together with {self.CANCEL_ORDER}", channel="instantActions")
            return (first, pause)
        return (first,)

    def resume(self, cell_state: CellState, observed_machine_state: MachineState | None) -> AmrDispatch:
        """Let a paused vehicle go on (VDA 5050 stopPause).

        Going on is a motion, so it is not a safety action and it is never forwarded blindly: the cell must be READY and the
        vehicle must have been READ as HOLDING (paused). A vehicle that is held on purpose therefore stays held while the cell
        is not READY, and a vehicle whose state was not read is refused (fail closed).
        """

        action = self.STOP_PAUSE
        if cell_state is not CellState.READY:
            return AmrDispatch(False, action, f"cell is {cell_state.value}, not READY", channel="instantActions")
        if observed_machine_state is None:
            return AmrDispatch(False, action, "the bridge did not read the state of its machine: stopPause is refused", channel="instantActions")
        if observed_machine_state is not MachineState.HOLDING:
            return AmrDispatch(False, action, f"external machine is {observed_machine_state.value}, not HOLDING (paused)", channel="instantActions")
        return AmrDispatch(True, action, "cell is ready and the vehicle is paused", channel="instantActions")
