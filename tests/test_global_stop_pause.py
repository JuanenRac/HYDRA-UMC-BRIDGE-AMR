# =============================================================================
# HYDRA-UMC-BRIDGE-AMR - startPause on the global stop
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""An announced global stop also pauses the vehicle: once per stop, on by default, switchable off."""

import json
import os
import unittest
from unittest import mock

from hydra_umc_bridge_amr import mqtt_transport
from hydra_umc_sdk.global_stop import DEFAULT_TOPIC

from test_global_stop import READY, SAFE_STOP, TARGET, FakeMqttModule, guard

PAUSE_TOPIC = TARGET.topic("instantActions")
SWITCH = "HYDRA_UMC_AMR_GLOBAL_STOP_PAUSE"


class SendingClient(FakeMqttModule.Client):
    rc = 0

    def publish(self, topic: str, payload: str, **_kwargs: object) -> object:
        self.__dict__.setdefault("sent", []).append((topic, payload))
        return type("Info", (), {"rc": self.rc})()


class Module(FakeMqttModule):
    Client = SendingClient


class StopPauseTests(unittest.TestCase):
    def open(self, **options):
        paho = type("Paho", (), {"mqtt": type("Mqtt", (), {"client": Module})()})
        with mock.patch.dict("sys.modules", {"paho": paho, "paho.mqtt": paho.mqtt, "paho.mqtt.client": Module}):
            return mqtt_transport.open_mqtt_client("127.0.0.1", 1883, connack_timeout_seconds=1.0, **options)

    def say(self, client, payload: bytes) -> None:
        client.on_message(client, None, type("Message", (), {"topic": DEFAULT_TOPIC, "payload": payload, "retain": True})())

    def pauses(self, client) -> list[dict]:
        return [json.loads(payload) for topic, payload in getattr(client, "sent", []) if topic == PAUSE_TOPIC]

    def test_a_stop_sends_start_pause_once(self) -> None:
        client = self.open(global_stop=guard(), vehicle=TARGET)
        self.say(client, SAFE_STOP)
        self.say(client, SAFE_STOP)
        sent = self.pauses(client)
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["actions"][0]["actionType"], "startPause")

    def test_ready_resumes_nothing_and_the_next_stop_pauses_again(self) -> None:
        client = self.open(global_stop=guard(), vehicle=TARGET)
        self.say(client, SAFE_STOP)
        self.say(client, READY)
        self.assertEqual(len(self.pauses(client)), 1)
        self.say(client, SAFE_STOP)
        self.assertEqual(len(self.pauses(client)), 2)

    def test_a_reconnect_and_a_failed_publish_are_sent_again(self) -> None:
        client = self.open(global_stop=guard(), vehicle=TARGET)
        client.rc = 4
        self.say(client, SAFE_STOP)
        client.rc = 0
        self.say(client, SAFE_STOP)
        self.assertEqual(len(self.pauses(client)), 2)
        client.on_connect(client, None, None, type("Reason", (), {"is_failure": False})(), None)
        self.say(client, SAFE_STOP)
        self.assertEqual(len(self.pauses(client)), 3)

    def test_the_vehicle_of_the_observer_is_used(self) -> None:
        observer = type("Observer", (), {"_target": TARGET, "subscriptions": lambda self: [], "on_message": lambda self, t, p: None})()
        client = self.open(global_stop=guard(), observer=observer)
        self.say(client, SAFE_STOP)
        self.assertEqual(len(self.pauses(client)), 1)

    def test_it_can_be_switched_off(self) -> None:
        with mock.patch.dict(os.environ, {SWITCH: "0"}):
            client = self.open(global_stop=guard(), vehicle=TARGET)
        self.say(client, SAFE_STOP)
        self.assertEqual(self.pauses(client), [])
        client = self.open(global_stop=guard(), vehicle=TARGET, global_stop_pause=False)
        self.say(client, SAFE_STOP)
        self.assertEqual(self.pauses(client), [])

    def test_without_a_vehicle_it_only_warns(self) -> None:
        with self.assertLogs(mqtt_transport.__name__, "WARNING"):
            client = self.open(global_stop=guard())
        self.say(client, SAFE_STOP)
        self.assertEqual(self.pauses(client), [])


if __name__ == "__main__":
    unittest.main()
