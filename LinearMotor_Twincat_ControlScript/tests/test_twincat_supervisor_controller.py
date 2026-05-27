# -*- coding: utf-8 -*-
"""Tests for the TwinCAT supervisor ADS adapter."""

from __future__ import annotations

import unittest

from twincat_supervisor_controller import TwinCatSupervisorController


class FakePlc:
    def __init__(self) -> None:
        self.closed = False
        self.writes = []
        self.write_snapshots = []
        self.read_counts = {}
        self.values = {
            "GVL_Control.g_bReqSystemEnable": False,
            "GVL_Control.g_bReqFaultReset": False,
            "GVL_Control.g_bReqStop": False,
            "GVL_Control.g_bReqHome": False,
            "GVL_Control.g_bReqMotionEnable": False,
            "GVL_Control.g_bReqJogPositive": False,
            "GVL_Control.g_bReqJogNegative": False,
            "GVL_Control.g_bReqMoveAbs": False,
            "GVL_Control.g_rTargetPosition": 0.0,
            "GVL_Control.g_rMoveVelocity": 1.0,
            "GVL_Control.g_rAcceleration": 10.0,
            "GVL_Control.g_rDeceleration": 10.0,
            "GVL_Control.g_rJogVelocity": 1.0,
            "GVL_Control.g_rStopDeceleration": 1000.0,
            "GVL_Control.g_rHomeAdoptPosition": 0.0,
            "GVL_Status.g_wHomeStatuswordRaw": 0,
            "GVL_Status.g_wHomeErrorCode": 0,
            "GVL_Status.g_bReadyToSwitchOn": True,
            "GVL_Status.g_bSwitchedOn": True,
            "GVL_Status.g_bOperationEnabled": False,
            "GVL_Status.g_bFault": False,
            "GVL_Status.g_bHomeTargetReached": True,
            "GVL_Status.g_bHomeAttained": True,
            "GVL_Status.g_bHomingError": False,
            "GVL_Status.g_bHomeFinished": True,
            "GVL_Status.g_sStatus": "HOME_DONE",
            "GVL_Status.g_bPermitHomeDriveEnable": False,
            "GVL_Status.g_bPermitMotionDriveEnable": True,
            "GVL_Status.g_bInterlockFault": False,
            "GVL_Status.g_bHomeDoneLatched": True,
            "GVL_Status.g_bMotionPositionAdopted": True,
            "GVL_Status.g_bMotionDriveReady": True,
            "GVL_Status.g_bMotionBusy": False,
            "GVL_Status.g_bMotionError": False,
            "GVL_Status.g_nMotionErrorID": 0,
            "GVL_Status.g_rMotionActualPosition": 12.5,
            "GVL_Status.g_rMotionActualVelocity": 1.2,
            "GVL_Status.g_sSupervisorState": "MOTION_READY",
            "GVL_Status.g_sMotionStatus": "MOTION_READY",
            "GVL_Axis.gAxisMotion.NcToPlc.StateDWord": 0,
            "GVL_Axis.gAxisMotion.NcToPlc.AxisState": 0,
            "GVL_Axis.gAxisMotion.NcToPlc.HomingState": 0,
            "GVL_Axis.gAxisMotion.NcToPlc.ErrorCode": 0,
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
        self.write_snapshots.append((name, value, dict(self.values)))


class HomeDriveEnablesBeforeHomeStartPlc(FakePlc):
    def __init__(self) -> None:
        super().__init__()
        self.home_feedback_scans = 0
        self.values.update(
            {
                "GVL_Status.g_bReadyToSwitchOn": False,
                "GVL_Status.g_bSwitchedOn": False,
                "GVL_Status.g_bOperationEnabled": False,
                "GVL_Status.g_bHomeTargetReached": False,
                "GVL_Status.g_bHomeAttained": False,
                "GVL_Status.g_bHomeFinished": False,
                "GVL_Status.g_sStatus": "HOME_DRIVE_DISABLED",
                "GVL_Status.g_bPermitHomeDriveEnable": False,
                "GVL_Status.g_bPermitMotionDriveEnable": False,
                "GVL_Status.g_bHomeDoneLatched": False,
                "GVL_Status.g_bMotionPositionAdopted": False,
                "GVL_Status.g_bMotionDriveReady": False,
                "GVL_Status.g_bMotionBusy": True,
                "GVL_Status.g_rMotionActualPosition": -449.1,
                "GVL_Status.g_rMotionActualVelocity": 0.0,
                "GVL_Status.g_sSupervisorState": "IDLE",
                "GVL_Status.g_sMotionStatus": "MOTION_DISABLED",
            }
        )

    def read_by_name(self, name, plc_type):
        if name == "GVL_Status.g_wHomeStatuswordRaw":
            self._update_home_sequence()
        return super().read_by_name(name, plc_type)

    def _update_home_sequence(self) -> None:
        if not self.values["GVL_Control.g_bReqHome"]:
            return
        self.home_feedback_scans += 1
        if self.home_feedback_scans == 1:
            self.values.update(
                {
                    "GVL_Status.g_bPermitHomeDriveEnable": True,
                    "GVL_Status.g_sSupervisorState": "HOMING_WITH_HOME_DRIVE",
                    "GVL_Status.g_sStatus": "HOME_DRIVE_ENABLED",
                }
            )
        elif self.home_feedback_scans == 2:
            self.values.update(
                {
                    "GVL_Status.g_bReadyToSwitchOn": True,
                    "GVL_Status.g_bSwitchedOn": True,
                    "GVL_Status.g_bOperationEnabled": True,
                    "GVL_Status.g_sStatus": "HOME_DRIVE_ENABLED",
                }
            )
        else:
            self.values.update(
                {
                    "GVL_Status.g_bOperationEnabled": True,
                    "GVL_Status.g_sStatus": "HOME_START",
                }
            )


class MoveAbsRequiresScanWhileRequestHighPlc(FakePlc):
    def read_by_name(self, name, plc_type):
        if name.startswith("GVL_Status."):
            self._scan_move_request()
        return super().read_by_name(name, plc_type)

    def _scan_move_request(self) -> None:
        if not self.values["GVL_Control.g_bReqMoveAbs"]:
            return
        self.values.update(
            {
                "GVL_Status.g_bMotionBusy": True,
                "GVL_Status.g_rMotionActualVelocity": 5.0,
                "GVL_Status.g_sMotionStatus": "MOTION_MOVE_ABS",
            }
        )


class FailingReadPlc(FakePlc):
    def read_by_name(self, name, plc_type):
        del name, plc_type
        raise RuntimeError("typed read failed")


class StringFallbackPlc(FakePlc):
    def read_by_name(self, name, plc_type):
        if name == "GVL_Status.g_sSupervisorState":
            self.read_counts[name] = self.read_counts.get(name, 0) + 1
            if isinstance(plc_type, tuple) and plc_type[0] == "typed-string":
                raise RuntimeError("typed string read failed")
            return list(b"MOTION_READY\x00")
        return super().read_by_name(name, plc_type)


class FakePyadsModule:
    PLCTYPE_BOOL = object()
    PLCTYPE_DWORD = object()
    PLCTYPE_LREAL = object()
    PLCTYPE_UDINT = object()
    PLCTYPE_UINT = object()
    PLCTYPE_DINT = object()
    PLCTYPE_SINT = object()

    def __init__(self, plc: FakePlc) -> None:
        self._plc = plc
        self.connection_calls = []

    def Connection(self, ams_netid, port, ip_address=None):
        self.connection_calls.append((ams_netid, port, ip_address))
        return self._plc

    @staticmethod
    def PLCTYPE_STRING(max_chars):
        return ("typed-string", max_chars)


class TwinCatSupervisorControllerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fake_plc = FakePlc()
        self.controller = TwinCatSupervisorController(pyads_module=FakePyadsModule(self.fake_plc))

    def test_read_feedback_maps_supervisor_status(self) -> None:
        self.assertTrue(self.controller.connect())

        feedback = self.controller.read_feedback()

        self.assertTrue(feedback["connected"])
        self.assertAlmostEqual(feedback["position_mm"], 12.5)
        self.assertTrue(feedback["controller_homed"])
        self.assertEqual(feedback["supervisor_state"], "MOTION_READY")
        self.assertEqual(feedback["motion_status"], "MOTION_READY")
        self.assertFalse(feedback["fault_present"])

    def test_connect_passes_explicit_target_ip_to_pyads(self) -> None:
        fake_pyads = FakePyadsModule(self.fake_plc)
        controller = TwinCatSupervisorController(
            ams_netid="5.6.7.8.1.1",
            port=851,
            target_ip="192.168.31.222",
            pyads_module=fake_pyads,
        )

        self.assertTrue(controller.connect())

        self.assertEqual(fake_pyads.connection_calls[0], ("5.6.7.8.1.1", 851, "192.168.31.222"))

    def test_connect_fails_when_initial_feedback_read_fails(self) -> None:
        controller = TwinCatSupervisorController(pyads_module=FakePyadsModule(FailingReadPlc()))

        self.assertFalse(controller.connect())
        self.assertFalse(controller.is_connected)
        self.assertIn("typed read failed", controller.read_feedback()["status_message"])

    def test_system_and_motion_enable_write_provider_level_bits(self) -> None:
        self.controller.connect()

        self.assertTrue(self.controller.set_system_enable(True))
        self.assertTrue(self.controller.set_motion_enable(True))

        self.assertIn(("GVL_Control.g_bReqSystemEnable", True), self.fake_plc.writes)
        self.assertIn(("GVL_Control.g_bReqMotionEnable", True), self.fake_plc.writes)

    def test_motion_profile_writes_supervisor_parameters(self) -> None:
        self.controller.connect()

        self.assertTrue(self.controller.set_motion_params(20.0, 30.0, 40.0, stop_deceleration_mm_s2=50.0))
        self.assertTrue(self.controller.set_jog_speed(6.0))
        self.assertTrue(self.controller.set_home_adopt_position(2.0))

        self.assertIn(("GVL_Control.g_rMoveVelocity", 20.0), self.fake_plc.writes)
        self.assertIn(("GVL_Control.g_rJogVelocity", 20.0), self.fake_plc.writes)
        self.assertIn(("GVL_Control.g_rAcceleration", 30.0), self.fake_plc.writes)
        self.assertIn(("GVL_Control.g_rDeceleration", 40.0), self.fake_plc.writes)
        self.assertIn(("GVL_Control.g_rStopDeceleration", 50.0), self.fake_plc.writes)
        self.assertIn(("GVL_Control.g_rJogVelocity", 6.0), self.fake_plc.writes)
        self.assertIn(("GVL_Control.g_rHomeAdoptPosition", 2.0), self.fake_plc.writes)

    def test_home_request_is_released_after_plc_latches_start(self) -> None:
        self.controller.connect()
        self.fake_plc.values["GVL_Status.g_sStatus"] = "HOME_START"
        self.fake_plc.values["GVL_Status.g_sSupervisorState"] = "HOMING_WITH_HOME_DRIVE"

        self.assertTrue(self.controller.go_home())

        home_writes = [value for name, value in self.fake_plc.writes if name == "GVL_Control.g_bReqHome"]
        self.assertEqual(home_writes, [False, True, False])

    def test_home_request_stays_high_until_drive_latches_home_command(self) -> None:
        plc = HomeDriveEnablesBeforeHomeStartPlc()
        controller = TwinCatSupervisorController(pyads_module=FakePyadsModule(plc))
        controller.connect()

        self.assertTrue(controller.go_home())

        home_releases = [
            snapshot
            for name, value, snapshot in plc.write_snapshots
            if name == "GVL_Control.g_bReqHome" and value is False
        ]
        final_release = home_releases[-1]
        self.assertEqual(final_release["GVL_Status.g_sStatus"], "HOME_START")
        self.assertTrue(final_release["GVL_Status.g_bOperationEnabled"])

    def test_move_absolute_waits_for_motion_ready_and_pulses_execute(self) -> None:
        plc = MoveAbsRequiresScanWhileRequestHighPlc()
        controller = TwinCatSupervisorController(pyads_module=FakePyadsModule(plc))
        controller.connect()

        self.assertTrue(controller.move_to_position(42.0))

        self.assertNotIn(("GVL_Control.g_bReqMotionEnable", True), plc.writes)
        self.assertNotIn(("GVL_Control.g_bReqMotionEnable", False), plc.writes)
        self.assertIn(("GVL_Control.g_rTargetPosition", 42.0), plc.writes)
        move_writes = [value for name, value in plc.writes if name == "GVL_Control.g_bReqMoveAbs"]
        self.assertEqual(move_writes[-3:], [False, True, False])

    def test_move_absolute_holds_request_until_plc_latches_motion(self) -> None:
        plc = MoveAbsRequiresScanWhileRequestHighPlc()
        controller = TwinCatSupervisorController(pyads_module=FakePyadsModule(plc))
        controller.connect()

        self.assertTrue(controller.move_to_position(42.0))

        move_releases = [
            snapshot
            for name, value, snapshot in plc.write_snapshots
            if name == "GVL_Control.g_bReqMoveAbs" and value is False
        ]
        final_release = move_releases[-1]
        self.assertEqual(final_release["GVL_Status.g_sMotionStatus"], "MOTION_MOVE_ABS")
        self.assertTrue(final_release["GVL_Status.g_bMotionBusy"])

    def test_jog_directions_are_mutually_exclusive_and_stop_jog_clears_both(self) -> None:
        self.controller.connect()

        self.assertTrue(self.controller.jog_positive())
        self.assertTrue(self.controller.jog_negative())
        self.assertTrue(self.controller.stop_jog())

        motion_enable_writes = [value for name, value in self.fake_plc.writes if name == "GVL_Control.g_bReqMotionEnable"]
        self.assertEqual(motion_enable_writes, [])
        self.assertIn(("GVL_Control.g_bReqJogNegative", False), self.fake_plc.writes)
        self.assertIn(("GVL_Control.g_bReqJogPositive", True), self.fake_plc.writes)
        self.assertEqual(self.fake_plc.values["GVL_Control.g_bReqJogPositive"], False)
        self.assertEqual(self.fake_plc.values["GVL_Control.g_bReqJogNegative"], False)

    def test_supervisor_diagnostics_includes_status_and_request_bits(self) -> None:
        self.controller.connect()
        self.controller.set_system_enable(True)

        diagnostics = self.controller.read_supervisor_diagnostics()

        self.assertTrue(diagnostics["control"]["g_bReqSystemEnable"])
        self.assertEqual(diagnostics["status"]["g_sSupervisorState"], "MOTION_READY")
        self.assertIn("g_bPermitHomeDriveEnable", diagnostics["status"])

    def test_nc_diagnostics_reads_raw_state_dword_and_decodes_flags(self) -> None:
        self.fake_plc.values.update(
            {
                "GVL_Axis.gAxisMotion.NcToPlc.StateDWord": 0xC0000007,
                "GVL_Axis.gAxisMotion.NcToPlc.AxisState": 0,
                "GVL_Axis.gAxisMotion.NcToPlc.HomingState": 0,
                "GVL_Axis.gAxisMotion.NcToPlc.ErrorCode": 17510,
            }
        )
        self.assertTrue(self.controller.connect())

        diagnostics = self.controller.read_nc_diagnostics()

        self.assertTrue(diagnostics["available"])
        self.assertEqual(diagnostics["axis_error_id"], 17510)
        self.assertEqual(diagnostics["state_dword"], 0xC0000007)
        self.assertTrue(diagnostics["state_flags"]["operational"])
        self.assertTrue(diagnostics["state_flags"]["homed"])
        self.assertTrue(diagnostics["state_flags"]["not_moving"])
        self.assertTrue(diagnostics["state_flags"]["io_data_invalid"])
        self.assertTrue(diagnostics["state_flags"]["error"])

    def test_string_read_falls_back_to_raw_bytes_when_typed_read_fails(self) -> None:
        controller = TwinCatSupervisorController(pyads_module=FakePyadsModule(StringFallbackPlc()))

        self.assertTrue(controller.connect())

        self.assertEqual(controller.read_feedback()["supervisor_state"], "MOTION_READY")


if __name__ == "__main__":
    unittest.main()
