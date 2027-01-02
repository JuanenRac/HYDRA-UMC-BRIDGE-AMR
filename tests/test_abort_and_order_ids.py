# =============================================================================
# HYDRA-UMC-BRIDGE-AMR - tests/test_abort_and_order_ids.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""An ABORT reaches the vehicle whatever it carries and with the key store failing, and every phase of a job is its own order."""
import sqlite3
import unittest

from hydra_umc_sdk.job_intake import IdempotencyStore, JobIntake

from test_route_telemetry_interlock import JOB_TOPIC, TARGET, TRANSFORM, Client, entry, publisher, route_job
from hydra_umc_bridge_amr.coordinator import AmrCoordinator
from hydra_umc_bridge_amr.job_entry import AmrJobEntry
from hydra_umc_sdk.bridge_contract import CellState, MachineState


class LockedStore(IdempotencyStore):
    def claim(self, *args, **kwargs):
        raise sqlite3.OperationalError("database is locked")

    def remember(self, *args, **kwargs):
        raise sqlite3.OperationalError("database is locked")


class AbortTests(unittest.TestCase):
    def test_an_abort_that_names_a_goal_node_is_sent(self):
        client = Client()
        answer = entry().on_message(client, JOB_TOPIC, route_job(phase="ABORT", key="a1"))
        self.assertTrue(answer["allowed"], answer)
        self.assertTrue(client.on("/instantActions"))

    def test_an_abort_is_sent_with_the_key_store_locked(self):
        locked = AmrJobEntry(AmrCoordinator(), publisher(), TARGET, TRANSFORM, lambda: CellState.FAULT, lambda: MachineState.RUNNING, LockedStore(), enabled=True)
        client = Client()
        answer = locked.on_message(client, JOB_TOPIC, route_job(phase="ABORT", key="a2"))
        self.assertTrue(answer["allowed"], answer)
        self.assertTrue(client.on("/instantActions"))
        refused = locked.on_message(Client(), JOB_TOPIC, route_job(key="p2"))
        self.assertFalse(refused["allowed"])

        # an intake that lets the store failure out (the one of the SDK does not): the bridge still sends the ABORT and refuses anything else
        class RaisingIntake(JobIntake):
            def accept(self, *args, **kwargs):
                raise sqlite3.OperationalError("database is locked")

        strict = AmrJobEntry(AmrCoordinator(), publisher(), TARGET, TRANSFORM, lambda: CellState.READY, lambda: MachineState.IDLE, intake=RaisingIntake(), enabled=True)
        client = Client()
        answer = strict.on_message(client, JOB_TOPIC, route_job(phase="ABORT", key="a3"))
        self.assertTrue(answer["allowed"], answer)
        self.assertTrue(client.on("/instantActions"))
        self.assertFalse(strict.on_message(Client(), JOB_TOPIC, route_job(key="p3"))["allowed"])

    def test_each_phase_of_a_job_is_a_different_order(self):
        shared, client = entry(), Client()
        for phase, key in (("PREPARE", "k1"), ("LOAD", "k2"), ("PROCESS", "k3")):
            shared.on_message(client, JOB_TOPIC, route_job(phase=phase, key=key))
        ids = [order["orderId"] for order in client.on("/order")]
        self.assertGreaterEqual(len(ids), 2, ids)
        self.assertEqual(len(set(ids)), len(ids), ids)
        self.assertTrue(all(value.startswith("job-1-") for value in ids), ids)


if __name__ == "__main__":
    unittest.main()
