# =============================================================================
# HYDRA-UMC-BRIDGE-AMR - the signed commands switch is obeyed
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hydra_umc_bridge_amr import job_entry as module
from hydra_umc_bridge_amr.coordinator import AmrCoordinator
from hydra_umc_sdk.bridge_contract import CellState, MachineState
from hydra_umc_sdk.signed_commands import CommandSigningError, sign_command
from test_job_entry import entry

JOB = {"job_id": "j", "idempotency_key": "k", "source": "s", "phase": "ABORT", "machine_state": "IDLE", "parameters": {}}


def build():
    return module.AmrJobEntry(AmrCoordinator(), None, None, None, lambda: CellState.READY, lambda: MachineState.IDLE, enabled=True)


class Client:
    def __init__(self):
        self.sent = []

    def publish(self, topic, payload):
        self.sent.append(payload)


def refusal():
    return build().on_message(Client(), module.JOB_TOPIC, json.dumps(JOB).encode())["reason"]


class SignedJobSwitchTests(unittest.TestCase):
    def test_an_unsigned_job_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            key = Path(folder) / "key"
            key.write_text("k" * 64, encoding="ascii")
            os.chmod(key, 0o600)
            switch = {"HYDRA_UMC_AMR_SIGNED_COMMANDS": "yes", "HYDRA_UMC_AMR_COMMAND_KEY_FILE": str(key)}
            with mock.patch.dict(os.environ, switch):
                self.assertIn("not signed", refusal())

    def test_an_expired_abort_with_a_good_signature_is_accepted(self):
        with tempfile.TemporaryDirectory() as folder:
            key = Path(folder) / "key"
            key.write_text("k" * 64, encoding="ascii")
            os.chmod(key, 0o600)
            switch = {"HYDRA_UMC_AMR_SIGNED_COMMANDS": "yes", "HYDRA_UMC_AMR_COMMAND_KEY_FILE": str(key)}
            signed = sign_command(module.JOB_TOPIC, JOB, b"k" * 64, now_ms=1_000_000, expires_in_ms=1_000)
            with mock.patch.dict(os.environ, switch), self.assertLogs("hydra_umc_sdk.signed_commands", level="WARNING") as logs:
                client = Client()
                answer = entry().on_message(client, module.JOB_TOPIC, json.dumps(signed).encode())
        self.assertIn("AUDIT accepted an expired ABORT", logs.output[0])
        self.assertTrue(answer["allowed"], answer["reason"])
        self.assertTrue(client.sent)

    def test_without_a_key_the_bridge_does_not_start(self):
        with mock.patch.dict(os.environ, {"HYDRA_UMC_AMR_SIGNED_COMMANDS": "yes"}):
            with self.assertRaises(CommandSigningError):
                build()


if __name__ == "__main__":
    unittest.main()
