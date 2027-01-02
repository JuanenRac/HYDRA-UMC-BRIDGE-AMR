# =============================================================================
# HYDRA-UMC-BRIDGE-AMR - Regression: obeying the global stop is the factory setting
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""With nothing configured the bridge follows the announcement of the global stop; 0, false, no or off switches it off; starting while the stop is already announced is safe.

Run against stand-ins only: no machine, broker or vehicle is involved.
"""

import os
import unittest
from unittest import mock

from hydra_umc_sdk.global_stop import DEFAULT_TOPIC

from hydra_umc_bridge_amr.mqtt_transport import global_stop_settings_from_environment
from hydra_umc_bridge_amr import mqtt_transport
from test_global_stop import FakeMqttModule, SAFE_STOP, TARGET

ENVIRONMENT = "HYDRA_UMC_AMR_GLOBAL_STOP"


def from_environment(value):
    with mock.patch.dict(os.environ):
        for name in (ENVIRONMENT, ENVIRONMENT + "_STRICT", ENVIRONMENT + "_TOPIC"):
            os.environ.pop(name, None)
        if value is not None:
            os.environ[ENVIRONMENT] = value
        return global_stop_settings_from_environment()


class FactorySwitchTests(unittest.TestCase):
    def test_nothing_set_or_not_a_word_for_off_obeys_the_stop(self) -> None:
        for value in (None, "", "1", "true", "yes", "on", "offf"):
            with self.subTest(value=value):
                settings = from_environment(value)
                self.assertTrue(settings.enabled)
                self.assertFalse(settings.strict)
                self.assertEqual(settings.topic, DEFAULT_TOPIC)

    def test_the_words_for_off_switch_it_off(self) -> None:
        for value in ("0", "false", "no", "off", " OFF ", "False"):
            with self.subTest(value=value):
                self.assertFalse(from_environment(value).enabled)


class RecordingClient(FakeMqttModule.Client):
    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        self.published: list[str] = []

    def publish(self, topic: str, payload: str, *args: object, **kwargs: object) -> object:
        self.published.append(topic)
        return type("Info", (), {"rc": 0})()


class Module(FakeMqttModule):
    Client = RecordingClient


class FactoryClientTests(unittest.TestCase):
    def open(self, **kwargs: object):
        paho = type("Paho", (), {"mqtt": type("Mqtt", (), {"client": Module})()})
        environment = mock.patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop(ENVIRONMENT, None)
        os.environ.pop(ENVIRONMENT + "_PAUSE", None)
        fresh = mock.patch.object(mqtt_transport, "_PROCESS_GUARD", None)
        fresh.start()
        self.addCleanup(fresh.stop)
        with mock.patch.dict("sys.modules", {"paho": paho, "paho.mqtt": paho.mqtt, "paho.mqtt.client": Module}):
            return mqtt_transport.open_mqtt_client("127.0.0.1", connack_timeout_seconds=1.0, **kwargs)  # type: ignore[arg-type]

    def stop(self, client) -> None:
        message = type("Message", (), {"topic": DEFAULT_TOPIC, "payload": SAFE_STOP, "retain": True})()
        client.on_message(client, None, message)

    def test_with_no_vehicle_named_a_stop_that_was_already_there_sends_nothing(self) -> None:
        client = self.open()
        self.assertIn((DEFAULT_TOPIC, 1), client.subscribed)
        self.stop(client)
        self.assertEqual(client.published, [])
        self.assertTrue(mqtt_transport.process_guard().blocks())

    def test_with_a_vehicle_named_it_is_sent_one_start_pause(self) -> None:
        client = self.open(vehicle=TARGET)
        self.stop(client)
        self.stop(client)
        self.assertEqual(len(client.published), 1)
        self.assertIn("instantActions", client.published[0])


if __name__ == "__main__":
    unittest.main()
