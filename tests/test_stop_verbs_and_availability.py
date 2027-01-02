# =============================================================================
# HYDRA-UMC-BRIDGE-AMR - Stop verbs, unknown nodes, store failures and availability
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""What only stops is reachable by name, what was sent stays sent when the store fails, and the bridge says it is alive."""

import json
import sqlite3
import sys
import types
import unittest
from unittest import mock

from hydra_umc_bridge_amr import PlantGraph, Vda5050Observer, ZoneInterlock
from hydra_umc_bridge_amr.coordinator import AmrCoordinator
from hydra_umc_bridge_amr.mqtt_transport import open_mqtt_client
from hydra_umc_sdk.bridge_contract import CellState
from hydra_umc_sdk.job_intake import IdempotencyStore

from test_job_entry import JOB_TOPIC, Client, entry, job
from test_route_telemetry_interlock import GRAPH, TARGET, ZONE_TOPIC, agv_state, occupied, publisher

CMD = "hydra/bridges/amr/cmd/"
AVAILABILITY_TOPIC = "hydra/bridges/amr/availability"


class StopVerbTests(unittest.TestCase):
    def test_stop_cancels_the_order_and_pause_holds_it(self) -> None:
        for name, action in (("stop", "cancelOrder"), ("pause", "startPause")):
            with self.subTest(verb=name):
                client = Client()
                answer = entry().on_message(client, CMD + name, b"{}")
                self.assertTrue(answer["allowed"])
                self.assertEqual(len(client.vda()), 2)  # the instant action and the answer
                self.assertIn(action, client.sent[0][1])

    def test_resume_is_refused_and_a_retained_stop_is_ignored(self) -> None:
        client = Client()
        self.assertFalse(entry().on_message(client, CMD + "resume", b"{}")["allowed"])
        self.assertFalse(any(topic.endswith("/instantActions") for topic, _ in client.sent))
        client = Client()
        self.assertIsNone(entry().on_message(client, CMD + "stop", b"{}", retained=True))
        self.assertEqual(client.sent, [])


class StoreFailureTests(unittest.TestCase):
    def test_a_store_that_fails_after_the_order_does_not_turn_the_answer_into_a_no(self) -> None:
        store = IdempotencyStore()
        client = Client()
        with mock.patch.object(store, "remember", side_effect=sqlite3.OperationalError("database is locked")):
            answer = entry(store=store).on_message(client, JOB_TOPIC, job())
        self.assertTrue(answer["allowed"])
        self.assertTrue(client.vda()[0].endswith("/order"))


class UnknownNodeTests(unittest.TestCase):
    def _interlock(self, zones: list[str], **options) -> ZoneInterlock:
        observer = Vda5050Observer(TARGET, max_age_seconds=10.0, clock=lambda: 0.0)
        observer.on_message(observer.connection_topic, json.dumps({"manufacturer": "hydra-umc", "serialNumber": "amr-1", "connectionState": "ONLINE"}).encode())
        observer.on_message(observer.state_topic, agv_state(last="A", next_nodes=("X-not-in-graph",)))
        interlock = ZoneInterlock(
            PlantGraph.from_dict(GRAPH), observer, AmrCoordinator(), publisher(), TARGET, lambda: CellState.READY,
            enabled=True, topic=ZONE_TOPIC, wall_clock_ms=lambda: 1000.0, **options,
        )
        interlock.on_message(ZONE_TOPIC, occupied(zones))
        return interlock

    def test_a_node_outside_the_graph_is_held_while_any_zone_is_occupied(self) -> None:
        client = Client()
        self._interlock(["somewhere"]).step(client)
        self.assertTrue(any("startPause" in payload for _, payload in client.sent))

    def test_it_runs_with_every_zone_free_or_with_the_check_off(self) -> None:
        for interlock in (self._interlock([]), self._interlock(["somewhere"], unknown_node="ignore")):
            client = Client()
            interlock.step(client)
            self.assertEqual(client.sent, [])


class AvailabilityTests(unittest.TestCase):
    def test_online_on_connect_and_offline_as_the_last_will(self) -> None:
        events: list[tuple] = []

        class FakeClient:
            def __init__(self, *args: object, **kwargs: object) -> None:
                self.on_connect = None

            def will_set(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> None:
                events.append(("will", topic, payload, retain))

            def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> None:
                events.append(("publish", topic, payload, retain))

            def connect(self, *args: object, **kwargs: object) -> None:
                self.on_connect(self, None, None, types.SimpleNamespace(is_failure=False))

            def __getattr__(self, name: str):
                return lambda *args, **kwargs: None

        mqtt = types.ModuleType("paho.mqtt.client")
        mqtt.Client = FakeClient
        mqtt.CallbackAPIVersion = types.SimpleNamespace(VERSION2=2)
        package = types.ModuleType("paho.mqtt")
        package.client = mqtt
        paho = types.ModuleType("paho")
        paho.mqtt = package
        with mock.patch.dict(sys.modules, {"paho": paho, "paho.mqtt": package, "paho.mqtt.client": mqtt}):
            open_mqtt_client("broker")
        self.assertIn(("will", AVAILABILITY_TOPIC, "offline", True), events)
        self.assertIn(("publish", AVAILABILITY_TOPIC, "online", True), events)


class MalformedStateTests(unittest.TestCase):
    def test_an_action_status_that_is_not_text_does_not_raise(self) -> None:
        observer = Vda5050Observer(TARGET, max_age_seconds=10.0, clock=lambda: 0.0)
        observer.on_message(observer.connection_topic, json.dumps({"manufacturer": "hydra-umc", "serialNumber": "amr-1", "connectionState": "ONLINE"}).encode())
        state = json.loads(agv_state(last="A", next_nodes=()))
        state["actionStates"] = [{"actionStatus": []}]
        observer.on_message(observer.state_topic, json.dumps(state).encode())
        observer.machine_state()


if __name__ == "__main__":
    unittest.main()
