# -*- coding: utf-8 -*-
"""Pure-function tests for the Tkinter motor UI helpers."""

from __future__ import annotations

import unittest

from axis_models import AxisProviderMode, AxisSnapshot, AxisState, LimitState
from motor_ui import compute_button_states, preferred_window_size, recommend_next_step, summarize_provider_result


def make_snapshot(
    *,
    state: AxisState,
    is_homed: bool = False,
    drive_ready: bool = False,
    fault_code: str | None = None,
) -> AxisSnapshot:
    return AxisSnapshot(
        axis_id="linear-axis-01",
        provider_mode=AxisProviderMode.SIM,
        state=state,
        is_homed=is_homed,
        controller_homed=is_homed,
        drive_ready=drive_ready,
        position_mm=0.0,
        target_position_mm=0.0,
        velocity_mm_s=0.0,
        fault_code=fault_code,
        limit_state=LimitState(),
        status_message="test",
        home_status="Home complete" if is_homed else "Home required",
    )


class MotorUiHelperTests(unittest.TestCase):
    def test_preferred_window_size_keeps_default_on_large_screen(self) -> None:
        width, height = preferred_window_size(1920, 1080)

        self.assertEqual((width, height), (860, 980))

    def test_preferred_window_size_shrinks_to_fit_smaller_screen(self) -> None:
        width, height = preferred_window_size(800, 760)

        self.assertEqual((width, height), (760, 680))

    def test_preferred_window_size_does_not_exceed_tiny_screen(self) -> None:
        width, height = preferred_window_size(700, 580)

        self.assertEqual((width, height), (700, 580))

    def test_recommend_next_step_mentions_home_axis(self) -> None:
        snapshot = make_snapshot(state=AxisState.HOMING_REQUIRED)

        message = recommend_next_step(snapshot)

        self.assertIn("回零", message)
        self.assertIn("移动到 0", message)

    def test_button_states_lock_motion_when_faulted(self) -> None:
        snapshot = make_snapshot(state=AxisState.FAULTED, is_homed=False, drive_ready=False, fault_code="EMERGENCY_STOP_ACTIVE")

        states = compute_button_states(snapshot, connected=True, busy=False)

        self.assertTrue(states["recover"])
        self.assertTrue(states["reset_fault"])
        self.assertTrue(states["clear_emergency_stop"])
        self.assertFalse(states["move_absolute"])
        self.assertFalse(states["round_trip"])

    def test_button_states_allow_stop_and_estop_when_moving(self) -> None:
        snapshot = make_snapshot(state=AxisState.MOVING, is_homed=True, drive_ready=True)

        states = compute_button_states(snapshot, connected=True, busy=True)

        self.assertTrue(states["stop"])
        self.assertTrue(states["emergency_stop"])
        self.assertFalse(states["move_absolute"])

    def test_summarize_provider_result_formats_error(self) -> None:
        result = {
            "request_id": "REQ-123",
            "result": {
                "error": {
                    "code": "HOMING_REQUIRED",
                    "message": "Axis must be homed before motion",
                }
            },
        }

        summary = summarize_provider_result("Move To", result)

        self.assertFalse(summary["ok"])
        self.assertIn("HOMING_REQUIRED", summary["log_line"])
        self.assertIn("运动前必须先回零", summary["dialog_message"])


if __name__ == "__main__":
    unittest.main()
