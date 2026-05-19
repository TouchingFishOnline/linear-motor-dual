# -*- coding: utf-8 -*-
"""Unit tests for the TwinCAT ADS controller wrapper."""

from __future__ import annotations

import unittest

import config
from linear_motor_controller import LinearMotorController


class FakePlc:
    def __init__(self) -> None:
        self.closed = False
        self.writes = []
        self.read_counts = {}
        self.values = {
            "GVL_Status.g_bHomeError": False,
            "GVL_Status.g_nHomeErrorID": 0,
            "GVL_Status.g_bError": False,
            "GVL_Status.g_nErrorID": 0,
            "GVL_Status.g_rActualPosition": 12.5,
            "GVL_Control.g_rTargetPosition": 15.0,
            "GVL_Status.g_rActualVelocity": 1.2,
            "GVL_Status.g_bDriveReady": True,
            "GVL_Status.g_bMovementBusy": False,
            "GVL_Status.g_bMovementDone": True,
            "GVL_Status.g_bCommandAborted": False,
            "GVL_Status.g_bHomeDone": True,
            "GVL_Status.g_sStatusMessage": "Ready",
            "GVL_Status.g_sHomeStatus": "Home complete",
        }

    def open(self) -> None:
        return None

    def close(self) -> None:
        self.closed = True

    def read_by_name(self, name, plc_type):
        del plc_type
        self.read_counts[name] = self.read_counts.get(name, 0) + 1
        return self.values[name]

    def write_by_name(self, name, value, plc_type):
        del plc_type
        self.writes.append((name, value))
        self.values[name] = value


class FakePyadsModule:
    PLCTYPE_BOOL = object()
    PLCTYPE_LREAL = object()
    PLCTYPE_UDINT = object()

    def __init__(self, plc):
        self._plc = plc

    def Connection(self, ams_netid, port, ip_address=None):
        del ams_netid, port, ip_address
        return self._plc

    @staticmethod
    def PLCTYPE_STRING(max_chars):
        del max_chars
        return object()


class LinearMotorControllerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fake_plc = FakePlc()
        self.controller = LinearMotorController(pyads_module=FakePyadsModule(self.fake_plc))

    def test_connect_and_read_feedback(self) -> None:
        self.assertTrue(self.controller.connect())
        feedback = self.controller.read_feedback()
        self.assertTrue(feedback["connected"])
        self.assertAlmostEqual(feedback["position_mm"], 12.5)
        self.assertEqual(feedback["status_message"], "Ready")

    def test_motion_commands_write_expected_symbols(self) -> None:
        self.controller.connect()
        self.assertTrue(self.controller.move_to_position(42.0))
        self.assertTrue(self.controller.go_home())
        self.assertTrue(self.controller.emergency_stop())

        written_symbols = [name for name, _ in self.fake_plc.writes]
        self.assertIn(f"{config.GVL_CONTROL_PREFIX}{config.VAR_TARGET_POSITION}", written_symbols)
        self.assertIn(f"{config.GVL_CONTROL_PREFIX}{config.VAR_HOME_START}", written_symbols)
        self.assertIn(f"{config.GVL_CONTROL_PREFIX}{config.VAR_EMERGENCY_STOP}", written_symbols)

    def test_stop_motion_does_not_trigger_emergency_stop(self) -> None:
        self.controller.connect()

        self.assertTrue(self.controller.stop_motion())

        written_symbols = [name for name, _ in self.fake_plc.writes]
        self.assertIn(f"{config.GVL_CONTROL_PREFIX}{config.VAR_JOG_POSITIVE}", written_symbols)
        self.assertIn(f"{config.GVL_CONTROL_PREFIX}{config.VAR_JOG_NEGATIVE}", written_symbols)
        self.assertIn(f"{config.GVL_CONTROL_PREFIX}{config.VAR_EXECUTE_MOVE_ABSOLUTE}", written_symbols)
        self.assertIn(f"{config.GVL_CONTROL_PREFIX}{config.VAR_EXECUTE_MOVE_RELATIVE}", written_symbols)
        self.assertNotIn(f"{config.GVL_CONTROL_PREFIX}{config.VAR_EMERGENCY_STOP}", written_symbols)

    def test_read_feedback_reads_status_strings_once_per_call(self) -> None:
        self.controller.connect()
        self.fake_plc.read_counts.clear()

        feedback = self.controller.read_feedback()

        self.assertEqual(feedback["status_message"], "Ready")
        self.assertEqual(feedback["home_status"], "Home complete")
        self.assertEqual(self.fake_plc.read_counts["GVL_Status.g_sStatusMessage"], 1)
        self.assertEqual(self.fake_plc.read_counts["GVL_Status.g_sHomeStatus"], 1)


if __name__ == "__main__":
    unittest.main()
