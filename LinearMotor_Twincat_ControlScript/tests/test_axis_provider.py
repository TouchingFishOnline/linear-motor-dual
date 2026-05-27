# -*- coding: utf-8 -*-
"""Provider-level tests for the linear motor provider."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from axis_provider import LiveAxisProvider, SimAxisProvider


class FakeLiveController:
    def __init__(self) -> None:
        self.connected = False
        self.stop_calls = 0
        self.emergency_stop_calls = 0
        self.clear_estop_calls = 0
        self.reset_calls = 0
        self.feedback = {
            "connected": False,
            "position_mm": 10.0,
            "target_position_mm": 10.0,
            "velocity_mm_s": 5.0,
            "drive_ready": True,
            "moving": True,
            "movement_done": False,
            "command_aborted": False,
            "controller_homed": True,
            "fault_present": False,
            "fault_details": {},
            "fault_message": "",
            "status_message": "Ready",
            "home_status": "Home complete",
            "motion_status": "MOTION_READY",
            "supervisor_state": "MOTION_READY",
            "home_done_latched": True,
            "motion_position_adopted": True,
            "permit_home_drive_enable": False,
            "permit_motion_drive_enable": True,
            "interlock_fault": False,
            "motion_busy": True,
            "motion_error": False,
            "motion_error_id": 0,
            "positive_limit": False,
            "negative_limit": False,
        }
        self.system_enable_calls = []
        self.motion_enable_calls = []
        self.nc_diagnostics = {
            "available": True,
            "state_dword": 0,
            "axis_error_id": 0,
            "axis_state": 0,
            "homing_state": 0,
            "state_flags": {},
        }
        self.jog_positive_calls = 0
        self.jog_negative_calls = 0
        self.stop_jog_calls = 0
        self.home_adopt_positions = []
        self.move_to_targets = []
        self.move_by_distances = []
        self.configure_calls = []

    def configure(self, ams_netid: str, port: int, target_ip: str | None = None) -> None:
        self.configure_calls.append((ams_netid, port, target_ip))

    def connect(self) -> bool:
        self.connected = True
        self.feedback["connected"] = True
        return True

    def disconnect(self) -> bool:
        self.connected = False
        self.feedback["connected"] = False
        return True

    def read_feedback(self) -> dict:
        return dict(self.feedback)

    def set_motion_params(
        self,
        velocity_mm_s: float,
        accel_mm_s2: float,
        decel_mm_s2: float,
        stop_deceleration_mm_s2: float | None = None,
    ) -> bool:
        del stop_deceleration_mm_s2
        self.feedback["velocity_mm_s"] = velocity_mm_s
        self.feedback["status_message"] = f"profile:{accel_mm_s2}:{decel_mm_s2}"
        return True

    def set_home_speed(self, speed_mm_s: float) -> bool:
        del speed_mm_s
        return True

    def set_system_enable(self, enabled: bool) -> bool:
        self.system_enable_calls.append(enabled)
        self.feedback["connected"] = True
        return True

    def set_motion_enable(self, enabled: bool) -> bool:
        self.motion_enable_calls.append(enabled)
        return True

    def set_home_adopt_position(self, position_mm: float) -> bool:
        self.home_adopt_positions.append(position_mm)
        return True

    def move_to_position(self, target_position_mm: float) -> bool:
        self.move_to_targets.append(target_position_mm)
        self.feedback["position_mm"] = target_position_mm
        self.feedback["target_position_mm"] = target_position_mm
        self.feedback["moving"] = False
        self.feedback["motion_busy"] = False
        return True

    def move_relative(self, distance_mm: float) -> bool:
        self.move_by_distances.append(distance_mm)
        target_position = self.feedback["position_mm"] + distance_mm
        self.feedback["position_mm"] = target_position
        self.feedback["target_position_mm"] = target_position
        self.feedback["moving"] = False
        self.feedback["motion_busy"] = False
        return True

    def go_home(self) -> bool:
        self.feedback["target_position_mm"] = 0.0
        self.feedback["moving"] = True
        return True

    def stop_motion(self) -> bool:
        self.stop_calls += 1
        self.feedback["moving"] = False
        self.feedback["motion_busy"] = False
        self.feedback["velocity_mm_s"] = 0.0
        self.feedback["status_message"] = "Stopped"
        return True

    def emergency_stop(self) -> bool:
        self.emergency_stop_calls += 1
        self.feedback["moving"] = False
        self.feedback["velocity_mm_s"] = 0.0
        self.feedback["fault_present"] = True
        self.feedback["fault_message"] = "Emergency stop active"
        self.feedback["status_message"] = "Emergency stop active"
        return True

    def clear_emergency_stop(self) -> bool:
        self.clear_estop_calls += 1
        self.feedback["fault_present"] = False
        self.feedback["fault_message"] = ""
        self.feedback["status_message"] = "Ready"
        return True

    def reset_error(self) -> bool:
        self.reset_calls += 1
        self.feedback["fault_present"] = False
        self.feedback["fault_message"] = ""
        self.feedback["status_message"] = "Ready"
        return True

    def jog_positive(self) -> bool:
        self.jog_positive_calls += 1
        self.feedback["moving"] = True
        self.feedback["motion_busy"] = True
        self.feedback["motion_status"] = "MOTION_JOG"
        return True

    def jog_negative(self) -> bool:
        self.jog_negative_calls += 1
        self.feedback["moving"] = True
        self.feedback["motion_busy"] = True
        self.feedback["motion_status"] = "MOTION_JOG"
        return True

    def stop_jog(self) -> bool:
        self.stop_jog_calls += 1
        self.feedback["moving"] = False
        self.feedback["motion_busy"] = False
        self.feedback["motion_status"] = "MOTION_READY"
        return True

    def read_supervisor_diagnostics(self) -> dict:
        return {
            "connected": self.connected,
            "control": {"g_bReqSystemEnable": self.system_enable_calls[-1] if self.system_enable_calls else False},
            "status": {"g_sSupervisorState": self.feedback["supervisor_state"]},
        }

    def read_nc_diagnostics(self) -> dict:
        return dict(self.nc_diagnostics)

    def enable_axis(self) -> bool:
        return True

    def disable_axis(self) -> bool:
        return True

    def set_zero_point(self) -> bool:
        self.feedback["position_mm"] = 0.0
        self.feedback["target_position_mm"] = 0.0
        return True


class RecoverRejectingSimProvider(SimAxisProvider):
    def _recover_backend(self) -> bool:
        return False


class SimAxisProviderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.provider = SimAxisProvider(artifact_root=self.temp_dir.name, auto_connect=False)
        self.provider.connect()

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_validate_requires_homing_before_move(self) -> None:
        result = self.provider.validate_axis_action(
            {
                "axis_id": self.provider.axis_id,
                "action_id": "act-validate",
                "action_type": "move_to",
                "target_position_mm": 10.0,
                "velocity_mm_s": 50.0,
                "accel_mm_s2": 100.0,
                "tolerance_mm": 0.2,
                "timeout_ms": 1000,
                "requires_homed": True,
            },
            request_id="REQ-VALIDATE",
        )
        self.assertFalse(result["validation_result"]["valid"])
        self.assertEqual(result["validation_result"]["errors"][0]["code"], "HOMING_REQUIRED")

    def test_home_then_move_creates_execution_record(self) -> None:
        self.provider.set_system_enable(True)
        home_result = self.provider.home(request_id="REQ-HOME")
        self.assertTrue(home_result["result"]["is_homed"])
        snapshot = self.provider.current_snapshot()
        self.assertTrue(snapshot.controller_homed)
        self.assertTrue(snapshot.drive_ready)
        self.assertEqual(snapshot.home_status, "Home complete")
        self.assertTrue(self.provider.set_motion_enable(True))

        move_result = self.provider.run_axis_action(
            {
                "axis_id": self.provider.axis_id,
                "action_id": "act-move",
                "action_type": "move_to",
                "target_position_mm": 10.0,
                "velocity_mm_s": 100.0,
                "accel_mm_s2": 100.0,
                "tolerance_mm": 0.2,
                "timeout_ms": 2000,
                "requires_homed": True,
            },
            request_id="REQ-MOVE",
            run_id="RUN-MOVE",
            step_id="step.move",
        )

        self.assertEqual(move_result["result"]["outcome"], "SUCCEEDED")
        record_path = Path(self.temp_dir.name) / move_result["result"]["execution_record_ref"]
        self.assertTrue(record_path.exists())
        record_data = json.loads(record_path.read_text(encoding="utf-8"))
        self.assertEqual(record_data["outcome"], "SUCCEEDED")
        self.assertAlmostEqual(record_data["final_position_mm"], 10.0, places=1)

    def test_stop_and_recover_change_provider_state(self) -> None:
        self.provider.stop(request_id="REQ-STOP")
        self.assertEqual(self.provider.current_snapshot().state.value, "STOPPED")

        recover_result = self.provider.recover(request_id="REQ-RECOVER")
        self.assertTrue(recover_result["result"]["fault_cleared"])
        self.assertEqual(self.provider.current_snapshot().state.value, "HOMING_REQUIRED")

    def test_emergency_stop_and_clear_change_provider_state(self) -> None:
        result = self.provider.emergency_stop(request_id="REQ-ESTOP")

        self.assertEqual(result["result"]["state_after"], "FAULTED")
        self.assertTrue(self.provider.clear_emergency_stop())
        self.assertEqual(self.provider.current_snapshot().state.value, "HOMING_REQUIRED")

    def test_round_trip_helper_runs_all_segments(self) -> None:
        self.provider.set_system_enable(True)
        self.provider.home(request_id="REQ-HOME")
        self.provider.set_motion_enable(True)
        result = self.provider.run_round_trip(
            {
                "axis_id": self.provider.axis_id,
                "action_id": "rt-001",
                "start_position_mm": 0.0,
                "end_position_mm": 5.0,
                "cycles": 2,
                "velocity_mm_s": 100.0,
                "accel_mm_s2": 100.0,
                "tolerance_mm": 0.2,
                "timeout_ms": 2000,
                "dwell_ms": 0,
                "requires_homed": True,
            },
            request_id="REQ-ROUND",
            run_id="RUN-ROUND",
            step_id="step.round",
        )
        self.assertEqual(result["result"]["outcome"], "SUCCEEDED")
        self.assertEqual(result["result"]["cycles_completed"], 2)
        self.assertEqual(len(result["result"]["execution_record_refs"]), 4)

    def test_timeout_faults_until_recover(self) -> None:
        self.provider.set_system_enable(True)
        self.provider.home(request_id="REQ-HOME")
        self.provider.set_motion_enable(True)
        result = self.provider.run_axis_action(
            {
                "axis_id": self.provider.axis_id,
                "action_id": "act-timeout",
                "action_type": "move_to",
                "target_position_mm": 100.0,
                "velocity_mm_s": 1.0,
                "accel_mm_s2": 100.0,
                "tolerance_mm": 0.2,
                "timeout_ms": 50,
                "requires_homed": True,
            },
            request_id="REQ-TIMEOUT",
            run_id="RUN-TIMEOUT",
            step_id="step.timeout",
        )
        self.assertEqual(result["result"]["outcome"], "TIMED_OUT")
        self.assertEqual(self.provider.current_snapshot().state.value, "FAULTED")

        self.provider.recover(request_id="REQ-RECOVER")
        self.assertEqual(self.provider.current_snapshot().state.value, "HOMING_REQUIRED")

    def test_system_and_motion_enable_gating(self) -> None:
        self.assertTrue(self.provider.set_system_enable(True))
        self.assertFalse(self.provider.set_motion_enable(True))
        self.assertEqual(self.provider.current_snapshot().state.value, "HOMING_REQUIRED")

        self.provider.home(request_id="REQ-HOME")

        self.assertTrue(self.provider.set_motion_enable(True))
        self.assertEqual(self.provider.current_snapshot().supervisor_state, "MOTION_READY")

    def test_move_rejected_until_motion_enable_is_active(self) -> None:
        self.provider.set_system_enable(True)
        self.provider.home(request_id="REQ-HOME")

        result = self.provider.run_axis_action(
            {
                "axis_id": self.provider.axis_id,
                "action_id": "act-motion-disabled",
                "action_type": "move_to",
                "target_position_mm": 10.0,
                "velocity_mm_s": 1.0,
                "accel_mm_s2": 100.0,
                "tolerance_mm": 0.2,
                "timeout_ms": 15000,
                "requires_homed": True,
            },
            request_id="REQ-MOTION-DISABLED",
            run_id="RUN-MOTION-DISABLED",
            step_id="step.motion_disabled",
        )

        self.assertEqual(result["result"]["outcome"], "REJECTED")
        self.assertEqual(result["result"]["error"]["code"], "MOTION_ENABLE_REQUIRED")

    def test_jog_rejected_until_motion_enable_is_active(self) -> None:
        self.provider.set_system_enable(True)
        self.provider.home(request_id="REQ-HOME")

        result = self.provider.jog_positive(request_id="REQ-JOG-NO-MOTION")

        self.assertEqual(result["result"]["outcome"], "REJECTED")
        self.assertEqual(result["result"]["error"]["code"], "MOTION_ENABLE_REQUIRED")

    def test_jog_direction_and_stop_jog(self) -> None:
        self.provider.set_system_enable(True)
        self.provider.home(request_id="REQ-HOME")
        self.provider.set_motion_enable(True)

        positive = self.provider.jog_positive(request_id="REQ-JOG-P")
        negative = self.provider.jog_negative(request_id="REQ-JOG-N")
        stopped = self.provider.stop_jog(request_id="REQ-JOG-STOP")

        self.assertEqual(positive["result"]["outcome"], "TRIGGERED")
        self.assertEqual(negative["result"]["outcome"], "TRIGGERED")
        self.assertEqual(stopped["result"]["outcome"], "STOPPED")
        self.assertEqual(self.provider.current_snapshot().state.value, "IDLE")
        self.assertTrue(self.provider.current_snapshot().permit_motion_drive_enable)

    def test_motion_axis_inversion_maps_sim_motion_commands_and_feedback(self) -> None:
        self.provider.set_system_enable(True)
        self.provider.home(request_id="REQ-HOME")
        self.provider.set_motion_enable(True)

        self.assertTrue(self.provider.set_motion_axis_inverted(True))
        move_to = self.provider.run_axis_action(
            {
                "axis_id": self.provider.axis_id,
                "action_id": "act-inverted-move",
                "action_type": "move_to",
                "target_position_mm": 10.0,
                "velocity_mm_s": 100.0,
                "accel_mm_s2": 100.0,
                "tolerance_mm": 0.2,
                "timeout_ms": 2000,
                "requires_homed": True,
            },
            request_id="REQ-INVERTED-MOVE",
            run_id="RUN-INVERTED",
            step_id="step.move",
        )
        move_by = self.provider.run_axis_action(
            {
                "axis_id": self.provider.axis_id,
                "action_id": "act-inverted-move-by",
                "action_type": "move_by",
                "target_position_mm": 5.0,
                "velocity_mm_s": 100.0,
                "accel_mm_s2": 100.0,
                "tolerance_mm": 0.2,
                "timeout_ms": 2000,
                "requires_homed": True,
            },
            request_id="REQ-INVERTED-MOVE-BY",
            run_id="RUN-INVERTED",
            step_id="step.move_by",
        )
        snapshot = self.provider.current_snapshot()

        self.assertEqual(move_to["result"]["outcome"], "SUCCEEDED")
        self.assertEqual(move_by["result"]["outcome"], "SUCCEEDED")
        self.assertAlmostEqual(self.provider._position_mm, -15.0, places=1)  # noqa: SLF001 - raw simulated TwinCAT coordinate
        self.assertAlmostEqual(snapshot.position_mm, 15.0, places=1)
        self.assertTrue(snapshot.motion_axis_inverted)

    def test_motion_axis_inversion_maps_sim_jog_and_rejects_switch_while_jogging(self) -> None:
        self.provider.set_system_enable(True)
        self.provider.home(request_id="REQ-HOME")
        self.provider.set_motion_enable(True)
        self.provider.set_motion_profile(10.0, 50.0, 50.0, 1000.0)

        self.assertTrue(self.provider.set_motion_axis_inverted(True))
        jog = self.provider.jog_positive(request_id="REQ-JOG-P")
        snapshot = self.provider.current_snapshot()

        self.assertEqual(jog["result"]["outcome"], "TRIGGERED")
        self.assertEqual(self.provider._jog_direction, -1)  # noqa: SLF001 - raw simulated TwinCAT jog direction
        self.assertGreater(snapshot.velocity_mm_s, 0.0)
        self.assertFalse(self.provider.set_motion_axis_inverted(False))
        self.assertTrue(self.provider.current_snapshot().motion_axis_inverted)

    def test_supervisor_diagnostics_are_separate_from_snapshot(self) -> None:
        self.provider.set_system_enable(True)
        self.provider.home(request_id="REQ-HOME")

        snapshot = self.provider.snapshot(request_id="REQ-SNAPSHOT")["snapshot"]
        diagnostics = self.provider.capture_supervisor_diagnostics(request_id="REQ-DIAG")

        self.assertIn("supervisor_state", snapshot)
        self.assertNotIn("control", snapshot)
        self.assertIn("control", diagnostics["diagnostics"])
        self.assertIn("status", diagnostics["diagnostics"])

    def test_recover_reports_when_fault_is_not_cleared(self) -> None:
        temp_dir = tempfile.TemporaryDirectory()
        try:
            provider = RecoverRejectingSimProvider(artifact_root=temp_dir.name, auto_connect=False)
            provider.connect()
            provider.inject_fault(code="SIM_FAULT", message="Injected recover failure")

            result = provider.recover(request_id="REQ-RECOVER")

            self.assertFalse(result["result"]["fault_cleared"])
            self.assertEqual(result["result"]["error"]["code"], "RECOVER_REJECTED")
            self.assertEqual(provider.current_snapshot().state.value, "FAULTED")
        finally:
            temp_dir.cleanup()


class LiveAxisProvider17510RecoveryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.controller = FakeLiveController()
        self.provider = LiveAxisProvider(controller=self.controller, artifact_root=self.temp_dir.name, auto_connect=False)
        self.provider.connect()

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_17510_recover_clears_fault_but_requires_rehome_and_blocks_resume(self) -> None:
        self.controller.feedback.update(
            {
                "connected": True,
                "fault_present": True,
                "fault_message": "NC encoder I/O error 17510",
                "fault_details": {"motion_error_id": 17510, "axis_error_id": 17510},
                "motion_error": True,
                "motion_error_id": 17510,
                "controller_homed": True,
                "home_done_latched": True,
                "motion_position_adopted": True,
                "supervisor_state": "MOTION_READY",
            }
        )
        self.controller.nc_diagnostics = {
            "available": True,
            "state_dword": 0xC0000007,
            "axis_error_id": 17510,
            "axis_state": 0,
            "homing_state": 0,
            "state_flags": {"homed": True, "not_moving": True, "io_data_invalid": True, "error": True},
        }

        result = self.provider.recover(request_id="REQ-17510")

        self.assertTrue(result["result"]["fault_cleared"])
        self.assertEqual(result["result"]["recovery_strategy"], "NC_ENCODER_IO_ERROR_17510")
        self.assertTrue(result["result"]["requires_rehome"])
        self.assertFalse(result["result"]["resume_allowed"])
        self.assertFalse(result["result"]["position_trusted"])
        self.assertEqual(result["result"]["state_after"], "HOMING_REQUIRED")
        self.assertEqual(self.provider.current_snapshot().state.value, "HOMING_REQUIRED")

    def test_effective_timeout_scales_for_default_timeout(self) -> None:
        action = {
            "axis_id": self.provider.axis_id,
            "action_id": "act-long",
            "action_type": "move_to",
            "target_position_mm": 100.0,
            "velocity_mm_s": 3.0,
            "accel_mm_s2": 100.0,
            "tolerance_mm": 0.2,
            "timeout_ms": 15000,
            "requires_homed": True,
        }

        scaled_timeout = self.provider._effective_timeout_ms(  # noqa: SLF001 - validate provider timeout policy
            self.provider._coerce_action(action),  # noqa: SLF001 - validate provider timeout policy
            current_position_mm=0.0,
            expected_target=100.0,
        )

        self.assertGreater(scaled_timeout, 15000)

    def test_home_effective_timeout_does_not_scale_from_position_distance(self) -> None:
        action = {
            "axis_id": self.provider.axis_id,
            "action_id": "act-home",
            "action_type": "home",
            "target_position_mm": 0.0,
            "velocity_mm_s": 1.0,
            "accel_mm_s2": 100.0,
            "tolerance_mm": 0.2,
            "timeout_ms": 15000,
            "requires_homed": False,
        }

        effective_timeout = self.provider._effective_timeout_ms(  # noqa: SLF001 - validate provider timeout policy
            self.provider._coerce_action(action),  # noqa: SLF001 - validate provider timeout policy
            current_position_mm=-445.0,
            expected_target=0.0,
        )

        self.assertEqual(effective_timeout, 15000)


class LiveAxisProviderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.controller = FakeLiveController()
        self.provider = LiveAxisProvider(controller=self.controller, artifact_root=self.temp_dir.name, auto_connect=False)
        self.provider.connect()

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_stop_uses_normal_stop_backend_only(self) -> None:
        result = self.provider.stop(request_id="REQ-STOP")

        self.assertEqual(self.controller.stop_calls, 1)
        self.assertEqual(self.controller.emergency_stop_calls, 0)
        self.assertEqual(result["result"]["state_after"], "STOPPED")

    def test_live_snapshot_treats_disabled_stop_busy_as_not_moving(self) -> None:
        self.controller.feedback.update(
            {
                "moving": True,
                "motion_busy": True,
                "velocity_mm_s": 0.0,
                "drive_ready": False,
                "controller_homed": False,
                "home_done_latched": False,
                "motion_position_adopted": False,
                "permit_motion_drive_enable": False,
                "motion_status": "",
                "supervisor_state": "",
                "status_message": "",
            }
        )
        self.provider._is_homed = False  # noqa: SLF001 - seed live field state for regression coverage

        snapshot = self.provider.current_snapshot()

        self.assertEqual(snapshot.state.value, "HOMING_REQUIRED")
        self.assertTrue(snapshot.motion_busy)

    def test_live_snapshot_treats_ready_zero_velocity_busy_as_idle(self) -> None:
        self.controller.feedback.update(
            {
                "moving": True,
                "motion_busy": True,
                "velocity_mm_s": 0.0,
                "drive_ready": True,
                "controller_homed": True,
                "home_done_latched": True,
                "motion_position_adopted": True,
                "permit_motion_drive_enable": True,
                "motion_status": "MOTION_READY",
                "supervisor_state": "MOTION_READY",
                "status_message": "MOTION_READY",
            }
        )
        self.provider._is_homed = True  # noqa: SLF001 - seed live field state for regression coverage
        self.provider._force_homing_required = False  # noqa: SLF001 - seed live field state for regression coverage

        snapshot = self.provider.current_snapshot()

        self.assertEqual(snapshot.state.value, "IDLE")
        self.assertTrue(snapshot.motion_busy)

    def test_live_snapshot_treats_ready_low_velocity_busy_as_idle(self) -> None:
        self.controller.feedback.update(
            {
                "moving": True,
                "motion_busy": True,
                "velocity_mm_s": 0.05,
                "drive_ready": True,
                "controller_homed": True,
                "home_done_latched": True,
                "motion_position_adopted": True,
                "permit_motion_drive_enable": True,
                "motion_status": "MOTION_READY",
                "supervisor_state": "MOTION_READY",
                "status_message": "MOTION_READY",
            }
        )
        self.provider._is_homed = True  # noqa: SLF001 - seed live field state for regression coverage
        self.provider._force_homing_required = False  # noqa: SLF001 - seed live field state for regression coverage

        snapshot = self.provider.current_snapshot()

        self.assertEqual(snapshot.state.value, "IDLE")
        self.assertTrue(snapshot.motion_busy)

    def test_live_snapshot_restores_homed_state_from_controller_latch_after_timeout(self) -> None:
        self.controller.feedback.update(
            {
                "moving": False,
                "motion_busy": False,
                "velocity_mm_s": 0.0,
                "drive_ready": True,
                "controller_homed": True,
                "home_done_latched": True,
                "motion_position_adopted": True,
                "permit_motion_drive_enable": True,
                "motion_status": "MOTION_READY",
                "supervisor_state": "MOTION_READY",
                "status_message": "MOTION_READY",
            }
        )
        self.provider._is_homed = False  # noqa: SLF001 - simulate provider-local timeout state
        self.provider._force_homing_required = True  # noqa: SLF001 - simulate provider-local timeout state

        snapshot = self.provider.current_snapshot()

        self.assertEqual(snapshot.state.value, "IDLE")
        self.assertTrue(snapshot.is_homed)

    def test_configure_live_connection_delegates_target_ip(self) -> None:
        self.provider.configure_live_connection("5.6.7.8.1.1", 851, target_ip="192.168.31.222")

        self.assertEqual(self.controller.configure_calls[-1], ("5.6.7.8.1.1", 851, "192.168.31.222"))

    def test_emergency_stop_and_clear_use_dedicated_backend(self) -> None:
        result = self.provider.emergency_stop(request_id="REQ-ESTOP")

        self.assertEqual(self.controller.stop_calls, 0)
        self.assertEqual(self.controller.emergency_stop_calls, 1)
        self.assertEqual(result["result"]["state_after"], "FAULTED")

        self.assertTrue(self.provider.clear_emergency_stop())
        self.assertEqual(self.controller.clear_estop_calls, 1)
        self.assertEqual(self.provider.current_snapshot().state.value, "HOMING_REQUIRED")

    def test_live_provider_delegates_supervisor_commands(self) -> None:
        self.assertTrue(self.provider.set_system_enable(True))
        self.assertTrue(self.provider.set_motion_enable(True))
        self.assertTrue(self.provider.set_home_adopt_position(1.5))

        self.assertEqual(self.controller.system_enable_calls, [True])
        self.assertEqual(self.controller.motion_enable_calls, [True])
        self.assertEqual(self.controller.home_adopt_positions, [1.5])

    def test_live_provider_jog_and_diagnostics(self) -> None:
        positive = self.provider.jog_positive(request_id="REQ-JOG-P")
        stopped = self.provider.stop_jog(request_id="REQ-JOG-STOP")
        diagnostics = self.provider.capture_supervisor_diagnostics(request_id="REQ-DIAG")

        self.assertEqual(positive["result"]["outcome"], "TRIGGERED")
        self.assertEqual(stopped["result"]["outcome"], "STOPPED")
        self.assertEqual(self.controller.jog_positive_calls, 1)
        self.assertEqual(self.controller.stop_jog_calls, 1)
        self.assertEqual(diagnostics["diagnostics"]["status"]["g_sSupervisorState"], "MOTION_READY")

    def test_live_provider_motion_axis_inversion_maps_controller_boundary(self) -> None:
        self.controller.feedback["moving"] = False
        self.controller.feedback["motion_busy"] = False

        self.assertTrue(self.provider.set_motion_enable(True))
        self.assertTrue(self.provider.set_motion_axis_inverted(True))
        self.assertTrue(self.provider.set_home_adopt_position(1.5))
        move = self.provider.run_axis_action(
            {
                "axis_id": self.provider.axis_id,
                "action_id": "act-live-inverted",
                "action_type": "move_to",
                "target_position_mm": 8.0,
                "velocity_mm_s": 100.0,
                "accel_mm_s2": 100.0,
                "tolerance_mm": 0.2,
                "timeout_ms": 2000,
                "requires_homed": True,
            },
            request_id="REQ-LIVE-INVERTED",
            run_id="RUN-LIVE",
            step_id="step.live",
        )
        self.provider.jog_positive(request_id="REQ-JOG-P")

        snapshot = self.provider.current_snapshot()
        self.assertEqual(move["result"]["outcome"], "SUCCEEDED")
        self.assertEqual(self.controller.home_adopt_positions, [-1.5])
        self.assertEqual(self.controller.move_to_targets, [-8.0])
        self.assertEqual(self.controller.jog_negative_calls, 1)
        self.assertAlmostEqual(snapshot.position_mm, 8.0, places=1)
        self.assertTrue(snapshot.motion_axis_inverted)


if __name__ == "__main__":
    unittest.main()
