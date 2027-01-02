# =============================================================================
# HYDRA-UMC-BRIDGE-AMR - Entry point for jobs (cmd/job)
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""The entry point that receives jobs over MQTT, like the CNC and laser bridges, through the shared intake of the SDK.

`hydra/bridges/amr/cmd/job` carries one `BridgeJob` (the `job_to_dict` shape). The shared intake ignores a retained replay, refuses a message that is too large,
unreadable, malformed or (when signed commands are on) unsigned, and answers a repeated idempotency key with the stored answer instead of running the job again.
A new job goes to `AmrCoordinator.dispatch_all` with the cell state this process reports and the state the AGV itself reported (never the claim written in the job);
only the dispatches the gate accepted are published, as VDA 5050 messages, by `Vda5050Publisher`. The answer goes to `hydra/bridges/amr/cmd/job/result`.

Off by default: `HYDRA_UMC_AMR_JOB_ENTRY=1` (or `enabled=True`) switches it on. When it is off the bridge subscribes to nothing and answers nothing (the behaviour before
this entry existed). Nothing here has run against a real AGV or fleet manager.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
from typing import Callable

from hydra_umc_sdk.bridge_contract import BridgeError, BridgeJob, CellState, JobPhase, MachineState, job_from_dict
from hydra_umc_sdk.job_intake import IdempotencyStore, JobIntake, JobMessage, read_job_message
from hydra_umc_sdk.signed_commands import CommandVerifier

from .coordinator import AmrCoordinator, FrameTransform, AmrDispatch
from .plant_graph import PlantGraph
from .mqtt_transport import MqttPublisher, Vda5050Publisher, Vda5050Target

_LOG = logging.getLogger(__name__)

TOPIC_PREFIX = "hydra/bridges/amr/"
JOB_TOPIC = f"{TOPIC_PREFIX}cmd/job"
RESULT_TOPIC = f"{JOB_TOPIC}/result"
# the names every bridge answers to, and the instant action behind each one here
COMMAND_TOPICS = {f"{TOPIC_PREFIX}cmd/stop": AmrCoordinator.CANCEL_ORDER, f"{TOPIC_PREFIX}cmd/pause": AmrCoordinator.START_PAUSE, f"{TOPIC_PREFIX}cmd/resume": None}
ENABLE_ENVIRONMENT = "HYDRA_UMC_AMR_JOB_ENTRY"
# The factsheet gate is ON unless this is "0": with a vehicle that has told the bridge which actions it supports, a job that needs another one is refused.
FACTSHEET_GATE_ENVIRONMENT = "HYDRA_UMC_AMR_FACTSHEET_GATE"
# Off unless this is "1": a repeated job key whose first attempt left no answer is answered with what the vehicle reports now instead of a plain refusal.
IN_DOUBT_CONSULT_ENVIRONMENT = "HYDRA_UMC_AMR_IN_DOUBT_CONSULT"
# Never refused by the gate: what stops the vehicle must always get through, whatever the factsheet says.
_SAFETY_WIRE_TYPES = frozenset({"cancelOrder", "startPause", "stopPause"})
RESULT_QOS = 1


def enabled_from_environment() -> bool:
    return os.environ.get(ENABLE_ENVIRONMENT, "").strip() == "1"


def in_doubt_consult_from_environment() -> bool:
    return os.environ.get(IN_DOUBT_CONSULT_ENVIRONMENT, "").strip() == "1"


def factsheet_gate_from_environment() -> bool:
    return os.environ.get(FACTSHEET_GATE_ENVIRONMENT, "").strip() != "0"


def _publish_result(client: MqttPublisher, topic: str, answer: dict[str, object]) -> None:
    """An answer is published at least once; a publisher that takes no QoS (the minimal protocol) gets it as it is."""
    payload = json.dumps(answer)
    try:
        client.publish(topic, payload, qos=RESULT_QOS)  # type: ignore[call-arg]
    except TypeError:
        client.publish(topic, payload)


class AmrJobEntry:
    """Receives the jobs of `cmd/job`, decides them with the coordinator and publishes what the gate accepts."""

    def __init__(
        self,
        coordinator: AmrCoordinator,
        publisher: Vda5050Publisher,
        target: Vda5050Target,
        transform: FrameTransform,
        cell_state: Callable[[], CellState],
        machine_state: Callable[[], MachineState | None],
        idempotency: IdempotencyStore | None = None,
        *,
        enabled: bool | None = None,
        intake: JobIntake | None = None,
        graph: PlantGraph | None = None,
        last_node: Callable[[], str | None] | None = None,
        supports_action: Callable[[str], bool | None] | None = None,
        factsheet_gate: bool | None = None,
        in_doubt_consult: bool | None = None,
    ) -> None:
        """`cell_state` and `machine_state` are read for every job (the state of this cell, and the state the AGV reported: `Vda5050Observer.machine_state`).
        `enabled` None follows `HYDRA_UMC_AMR_JOB_ENTRY=1` (default off).
        With a `graph` (see plant_graph.py) and `last_node` (`lambda: observer.last_node_id`), a movement job that names `goal_node` is planned on the graph and published as one multi-node order; without them a job with `goal_node` is refused.
        With `supports_action` (`observer.supports_action`) a job whose actions the factsheet of the vehicle says it does not support (`False`) is refused before anything is published;
        "unknown" (no factsheet heard) never refuses, and the actions that stop the vehicle are never refused. `factsheet_gate` None follows `HYDRA_UMC_AMR_FACTSHEET_GATE` (on unless it is `0`).
        `in_doubt_consult` None follows `HYDRA_UMC_AMR_IN_DOUBT_CONSULT=1` (default off): a repeated job key that was claimed but never got an answer is then answered with the state the AGV
        reports now (and its last node) instead of a plain refusal; the job is never published again, and a vehicle that reports nothing keeps the repeat refused. It applies to the intake this class
        builds; an `intake` passed in keeps its own policy."""
        self._coordinator = coordinator
        self._publisher = publisher
        self._target = target
        self._transform = transform
        self._cell_state = cell_state
        self._machine_state = machine_state
        self._store = idempotency
        consult = in_doubt_consult_from_environment() if in_doubt_consult is None else bool(in_doubt_consult)
        self._intake = intake if intake is not None else JobIntake(idempotency, CommandVerifier.from_environment("AMR"), in_doubt_policy="consult" if consult else "refuse", status_query=self._report_for_job_in_doubt)
        self._graph = graph
        self._last_node = last_node
        self._supports_action = supports_action
        self.factsheet_gate = factsheet_gate_from_environment() if factsheet_gate is None else bool(factsheet_gate)
        self.enabled = enabled_from_environment() if enabled is None else bool(enabled)

    def subscriptions(self) -> list[tuple[str, int]]:
        """What the MQTT client subscribes to after every (re)connect: nothing while the entry is off."""
        return [(topic, 1) for topic in (JOB_TOPIC, *COMMAND_TOPICS)] if self.enabled else []

    def handles(self, topic: str) -> bool:
        return self.enabled and (topic == JOB_TOPIC or topic in COMMAND_TOPICS)

    def on_message(self, client: MqttPublisher, topic: str, payload: bytes, *, retained: bool = False) -> dict[str, object] | None:
        """Handle one message of `cmd/job`; publish the answer and return it (None when there is nothing to answer). Never raises."""
        if not self.handles(topic):
            return None
        if topic in COMMAND_TOPICS:
            return self._command(client, topic, retained)
        try:
            answer = self._decide(client, topic, payload, retained)
        except Exception as error:  # noqa: BLE001 - nothing a message does may end the loop
            _LOG.exception("could not handle %s", topic)
            answer = {"allowed": False, "reason": f"the job could not be handled: {type(error).__name__}"}
        if answer is None:
            return None
        _publish_result(client, RESULT_TOPIC, answer)
        return answer

    def _command(self, client: MqttPublisher, topic: str, retained: bool) -> dict[str, object] | None:
        """The names the server sends: `stop` cancels the order, `pause` holds the vehicle. Neither moves anything; `resume` is refused, a job goes through the gate."""
        if retained:
            return None
        action = COMMAND_TOPICS[topic]
        if action is None:
            answer: dict[str, object] = {"allowed": False, "published": False, "reason": "resume is not taken here: it moves the vehicle"}
        else:
            try:
                sent = self._publisher.publish(client, self._target, None, None, AmrDispatch(True, action, f"{topic} over MQTT", channel="instantActions"))
                answer = {"allowed": True, "published": sent.published, "reason": sent.reason}
            except Exception as error:  # noqa: BLE001 - nothing a message does may end the loop
                _LOG.exception("could not handle %s", topic)
                answer = {"allowed": False, "published": False, "reason": f"the command could not be handled: {type(error).__name__}"}
        _publish_result(client, f"{topic}/result", answer)
        return answer

    def _decide(self, client: MqttPublisher, topic: str, payload: bytes, retained: bool) -> dict[str, object] | None:
        repeated_abort: BridgeJob | None
        try:
            message = read_job_message(self._intake, topic, payload, retained=retained)
        except sqlite3.Error:
            # the key store is locked or broken. The intake checks the signature before it touches the store, so an ABORT is still sent; anything else is refused
            abort = self._abort_in(payload)
            if abort is None:
                raise
            _LOG.exception("the key store failed: the ABORT is sent all the same")
            message, repeated_abort = JobMessage(), abort
        else:
            if message.ignore:
                return None
            # an abort only ever stops things: one whose key was already seen (its first attempt failed to publish, or died half way) is sent again, never answered from the store
            repeated_abort = self._repeated_abort(message, payload)
        if repeated_abort is None:
            if message.refusal is not None:
                return message.refusal
            if message.repeat_answer is not None:
                try:
                    return json.loads(message.repeat_answer)
                except ValueError:
                    return {"allowed": False, "reason": "this idempotency key was already handled"}
        job = repeated_abort if repeated_abort is not None else message.job
        assert job is not None
        # fail closed: what the AGV reported, not what the job claims; an unreadable cell is not READY
        observed = self._machine_state()
        cell = self._cell_state()
        if job.phase is not JobPhase.ABORT and "goal_node" in job.parameters:  # an abort is sent whatever it carries
            return self._route_answer(client, job, cell, observed)
        dispatches = self._coordinator.dispatch_all(job, cell, self._transform, observed)
        unsupported = self._unsupported_by_vehicle(dispatches)
        if unsupported:
            refused: dict[str, object] = {
                "allowed": False,
                "reason": f"the factsheet of the vehicle does not list the action type {unsupported[0]!r}: nothing was published",
                "job_id": job.job_id,
                "unsupported_action_types": unsupported,
            }
            self._remember(job, refused)
            return refused
        results = []
        for dispatch in dispatches:
            published = self._publisher.publish(client, self._target, None, None, dispatch, order_id=self._order_id(job))
            results.append(
                {
                    "action": dispatch.action,
                    "channel": dispatch.channel,
                    "accepted": dispatch.accepted,
                    "reason": dispatch.reason,
                    "published": published.published,
                    "publish_reason": published.reason,
                }
            )
        allowed = bool(results) and all(r["accepted"] and r["published"] for r in results)
        answer: dict[str, object] = {
            "allowed": allowed,
            "reason": "published" if allowed else next((str(r["publish_reason"] if r["accepted"] else r["reason"]) for r in results if not (r["accepted"] and r["published"])), "nothing to publish"),
            "job_id": job.job_id,
            "dispatches": results,
        }
        self._remember(job, answer)
        return answer

    def _remember(self, job: BridgeJob, answer: dict[str, object]) -> None:
        """Stores the answer of a job. A store that fails does not take back what was already sent."""
        if self._store is None:
            return
        try:
            self._store.remember(job.idempotency_key, json.dumps(answer))
        except sqlite3.Error:
            # what was sent to the vehicle stays sent: a store that fails never turns the answer into a "no"
            _LOG.exception("could not store the answer of job %s", job.job_id)

    @staticmethod
    def _order_id(job: BridgeJob) -> str:
        """One VDA 5050 order per job message: every phase of a job has its own key, and a vehicle drops a second order with the `orderId` of an earlier one and `orderUpdateId` 0."""
        return f"{job.job_id}-{hashlib.sha256(job.idempotency_key.encode('utf-8', 'surrogatepass')).hexdigest()[:8]}"

    @staticmethod
    def _abort_in(payload: bytes) -> BridgeJob | None:
        """The job of a payload, when it is a well formed ABORT."""
        try:
            job = job_from_dict(json.loads(payload))
        except (ValueError, BridgeError, AttributeError, TypeError):
            return None
        return job if job.phase is JobPhase.ABORT else None

    @staticmethod
    def _repeated_abort(message, payload: bytes) -> BridgeJob | None:
        """The job of a message that was refused or answered only because its idempotency key had been handled before, when that job is an ABORT. The message has passed
        the signature check by then (a repeat is recognised after it), so only the repeat itself is let through."""
        if message.repeat_answer is None and not (message.refusal is not None and "idempotency key was already handled" in str(message.refusal.get("reason", ""))):
            return None
        try:
            raw = json.loads(payload)
            job = job_from_dict(raw)
        except (ValueError, BridgeError, AttributeError, TypeError):
            return None
        return job if job.phase is JobPhase.ABORT else None

    def _report_for_job_in_doubt(self, job: BridgeJob) -> str | None:
        """What the vehicle says now about a job whose first attempt left no answer (the `status_query` of the shared intake).

        It is a reading, not a decision: nothing is evaluated and nothing is published. A vehicle that reports no state gives no answer and the repeat is refused.
        """

        state = self._machine_state()
        if state is None:
            return None
        report: dict[str, object] = {
            "allowed": False,
            "in_doubt": True,
            "published": False,
            "job_id": job.job_id,
            "reason": f"the first attempt of this job left no answer; the vehicle now reports {state.value} and the job is not published again",
            "machine_state": state.value,
        }
        last_node = self._last_node() if self._last_node is not None else None
        if last_node:
            report["last_node"] = last_node
        return json.dumps(report)

    def _unsupported_by_vehicle(self, dispatches) -> list[str]:
        """The VDA 5050 action types of the accepted dispatches that the factsheet of the vehicle says it cannot do (empty when the gate is off, nothing is known or all are listed)."""
        if not self.factsheet_gate or self._supports_action is None:
            return []
        missing: list[str] = []
        for dispatch in dispatches:
            wire_type = AmrCoordinator.VDA_ACTION_TYPES.get(dispatch.action)
            if not dispatch.accepted or wire_type is None or wire_type in _SAFETY_WIRE_TYPES or wire_type in missing:
                continue
            if self._supports_action(wire_type) is False:
                missing.append(wire_type)
        return missing

    def _route_answer(self, client: MqttPublisher, job, cell: CellState, observed: MachineState | None) -> dict[str, object]:
        """A job with `goal_node`: planned on the plant graph from the last node the vehicle reported, published as one order."""
        if self._graph is None:
            answer: dict[str, object] = {"allowed": False, "reason": "goal_node needs a plant graph (HYDRA_UMC_AMR_PLANT_GRAPH) and none is loaded", "job_id": job.job_id}
        else:
            start = self._last_node() if self._last_node is not None else None
            route = self._coordinator.dispatch_route(job, cell, self._transform, self._graph, start, observed)
            published = self._publisher.publish_route(client, self._target, route, order_id=self._order_id(job))
            allowed = route.accepted and published.published
            answer = {
                "allowed": allowed,
                "reason": "published" if allowed else (published.reason if route.accepted else route.reason),
                "job_id": job.job_id,
                "route": list(route.route),
            }
        if self._store is not None:
            self._store.remember(job.idempotency_key, json.dumps(answer))
        return answer
