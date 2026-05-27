# -*- coding: utf-8 -*-
"""API tests for the linear motor provider service."""

from __future__ import annotations

import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from api_server import create_app, resolve_server_config
from axis_provider import SimAxisProvider


class ApiServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        provider = SimAxisProvider(artifact_root=self.temp_dir.name, auto_connect=True)
        self.client = TestClient(create_app(provider=provider))

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_capabilities_and_snapshot(self) -> None:
        capabilities = self.client.get("/api/v1/capabilities")
        self.assertEqual(capabilities.status_code, 200)
        self.assertIn("run_axis_action", capabilities.json()["commands_supported"])
        self.assertIn("emergency_stop", capabilities.json()["commands_supported"])
        self.assertIn("set_motion_polarity", capabilities.json()["commands_supported"])

        snapshot = self.client.get("/api/v1/snapshot")
        self.assertEqual(snapshot.status_code, 200)
        self.assertEqual(snapshot.json()["snapshot"]["state"], "HOMING_REQUIRED")
        self.assertFalse(snapshot.json()["snapshot"]["motion_axis_inverted"])

    def test_connect_and_disconnect_endpoints(self) -> None:
        disconnected = self.client.post("/api/v1/disconnect", json={"request_id": "REQ-DISCONNECT"})
        self.assertEqual(disconnected.status_code, 200)
        self.assertTrue(disconnected.json()["result"]["disconnected"])
        self.assertEqual(disconnected.json()["result"]["snapshot"]["state"], "DISCONNECTED")

        snapshot_after_disconnect = self.client.get("/api/v1/snapshot")
        self.assertEqual(snapshot_after_disconnect.status_code, 200)
        self.assertEqual(snapshot_after_disconnect.json()["snapshot"]["state"], "DISCONNECTED")

        connected = self.client.post(
            "/api/v1/connect",
            json={
                "request_id": "REQ-CONNECT",
                "mode": "sim",
                "ams_netid": "1.2.3.4.5.6",
                "target_ip": "192.168.31.222",
                "port": 851,
            },
        )
        self.assertEqual(connected.status_code, 200)
        self.assertTrue(connected.json()["result"]["connected"])
        self.assertEqual(connected.json()["result"]["snapshot"]["provider_mode"], "sim")

    def test_validate_and_run_axis_action(self) -> None:
        system_response = self.client.post("/api/v1/system-enable", json={"request_id": "REQ-SYS", "enabled": True})
        self.assertEqual(system_response.status_code, 200)
        self.assertTrue(system_response.json()["result"]["actual_enabled"])
        home_response = self.client.post("/api/v1/home", json={"request_id": "REQ-HOME"})
        self.assertEqual(home_response.status_code, 200)
        self.assertTrue(home_response.json()["result"]["is_homed"])
        motion_response = self.client.post("/api/v1/motion-enable", json={"request_id": "REQ-MOTION", "enabled": True})
        self.assertEqual(motion_response.status_code, 200)
        self.assertTrue(motion_response.json()["result"]["actual_enabled"])

        response = self.client.post(
            "/api/v1/run-axis-action",
            json={
                "request_id": "REQ-RUN",
                "run_id": "RUN-001",
                "step_id": "step.move",
                "axis_action": {
                    "axis_id": "linear-axis-01",
                    "action_id": "act-001",
                    "action_type": "move_to",
                    "target_position_mm": 8.0,
                    "velocity_mm_s": 100.0,
                    "accel_mm_s2": 100.0,
                    "tolerance_mm": 0.2,
                    "timeout_ms": 2000,
                    "requires_homed": True,
                },
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["result"]["outcome"], "SUCCEEDED")

    def test_sim_fault_endpoint(self) -> None:
        response = self.client.post(
            "/api/v1/sim/faults",
            json={"request_id": "REQ-FAULT", "code": "AXIS_FAULTED", "message": "Injected"},
        )
        self.assertEqual(response.status_code, 200)

        health = self.client.get("/api/v1/health")
        self.assertEqual(health.json()["axis_state"], "FAULTED")

    def test_emergency_stop_and_clear_endpoint(self) -> None:
        response = self.client.post("/api/v1/emergency-stop", json={"request_id": "REQ-ESTOP"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["result"]["state_after"], "FAULTED")

        cleared = self.client.post("/api/v1/clear-emergency-stop", json={"request_id": "REQ-CLEAR"})
        self.assertEqual(cleared.status_code, 200)
        self.assertTrue(cleared.json()["result"]["cleared"])
        self.assertEqual(cleared.json()["result"]["state_after"], "HOMING_REQUIRED")

    def test_supervisor_control_and_jog_endpoints(self) -> None:
        system_enabled = self.client.post("/api/v1/system-enable", json={"request_id": "REQ-SYS", "enabled": True})
        self.assertEqual(system_enabled.status_code, 200)
        self.assertTrue(system_enabled.json()["result"]["enabled"])
        self.assertTrue(system_enabled.json()["result"]["actual_enabled"])
        self.assertTrue(system_enabled.json()["result"]["verified"])

        rejected_motion = self.client.post("/api/v1/motion-enable", json={"request_id": "REQ-MOTION-1", "enabled": True})
        self.assertEqual(rejected_motion.status_code, 200)
        self.assertFalse(rejected_motion.json()["result"]["enabled"])
        self.assertFalse(rejected_motion.json()["result"]["actual_enabled"])
        self.assertFalse(rejected_motion.json()["result"]["verified"])

        self.client.post("/api/v1/home", json={"request_id": "REQ-HOME"})
        motion_enabled = self.client.post("/api/v1/motion-enable", json={"request_id": "REQ-MOTION-2", "enabled": True})
        self.assertEqual(motion_enabled.status_code, 200)
        self.assertTrue(motion_enabled.json()["result"]["enabled"])
        self.assertTrue(motion_enabled.json()["result"]["actual_enabled"])
        self.assertTrue(motion_enabled.json()["result"]["permit_motion_drive_enable"])

        profile = self.client.post(
            "/api/v1/set-motion-profile",
            json={
                "request_id": "REQ-PROFILE",
                "velocity_mm_s": 25.0,
                "accel_mm_s2": 50.0,
                "decel_mm_s2": 60.0,
                "stop_decel_mm_s2": 70.0,
            },
        )
        self.assertEqual(profile.status_code, 200)
        self.assertTrue(profile.json()["result"]["applied"])
        self.assertEqual(profile.json()["result"]["actual_move_velocity_mm_s"], 25.0)
        self.assertEqual(profile.json()["result"]["actual_jog_velocity_mm_s"], 25.0)
        self.assertTrue(profile.json()["result"]["verified"])

        home_adopt = self.client.post(
            "/api/v1/set-home-adopt-position",
            json={"request_id": "REQ-HOME-ADOPT", "position_mm": 1.5},
        )
        self.assertEqual(home_adopt.status_code, 200)
        self.assertTrue(home_adopt.json()["result"]["applied"])

        jog_positive = self.client.post("/api/v1/jog-positive", json={"request_id": "REQ-JOG-P"})
        self.assertEqual(jog_positive.status_code, 200)
        self.assertEqual(jog_positive.json()["result"]["outcome"], "TRIGGERED")

        jog_negative = self.client.post("/api/v1/jog-negative", json={"request_id": "REQ-JOG-N"})
        self.assertEqual(jog_negative.status_code, 200)
        self.assertEqual(jog_negative.json()["result"]["outcome"], "TRIGGERED")

        stop_jog = self.client.post("/api/v1/stop-jog", json={"request_id": "REQ-JOG-STOP"})
        self.assertEqual(stop_jog.status_code, 200)
        self.assertEqual(stop_jog.json()["result"]["outcome"], "STOPPED")

    def test_motion_polarity_endpoint_updates_snapshot_and_rejects_switch_while_jogging(self) -> None:
        enabled = self.client.post("/api/v1/motion-polarity", json={"request_id": "REQ-POLARITY", "inverted": True})
        self.assertEqual(enabled.status_code, 200)
        self.assertTrue(enabled.json()["result"]["inverted"])
        self.assertTrue(enabled.json()["result"]["snapshot"]["motion_axis_inverted"])

        self.client.post("/api/v1/system-enable", json={"request_id": "REQ-SYS", "enabled": True})
        self.client.post("/api/v1/home", json={"request_id": "REQ-HOME"})
        self.client.post("/api/v1/motion-enable", json={"request_id": "REQ-MOTION", "enabled": True})
        self.client.post("/api/v1/jog-positive", json={"request_id": "REQ-JOG"})

        rejected = self.client.post("/api/v1/motion-polarity", json={"request_id": "REQ-POLARITY-2", "inverted": False})

        self.assertEqual(rejected.status_code, 200)
        self.assertFalse(rejected.json()["result"]["applied"])
        self.assertEqual(rejected.json()["result"]["error"]["code"], "MOTION_AXIS_POLARITY_SWITCH_REJECTED")
        self.assertTrue(rejected.json()["result"]["snapshot"]["motion_axis_inverted"])

    def test_supervisor_diagnostics_endpoint(self) -> None:
        response = self.client.get("/api/v1/supervisor-diagnostics", params={"request_id": "REQ-DIAG"})

        self.assertEqual(response.status_code, 200)
        self.assertIn("control", response.json()["diagnostics"])
        self.assertIn("status", response.json()["diagnostics"])

    def test_nc_diagnostics_endpoint_is_additive(self) -> None:
        response = self.client.get("/api/v1/nc-diagnostics", params={"request_id": "REQ-NC-DIAG"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["request_id"], "REQ-NC-DIAG")
        self.assertIn("nc_diagnostics", response.json())
        self.assertIn("available", response.json()["nc_diagnostics"])

    def test_web_ui_route(self) -> None:
        response = self.client.get("/ui")

        self.assertEqual(response.status_code, 200)
        self.assertIn("Linear Motor Provider", response.text)
        self.assertIn("commandFeedback", response.text)
        self.assertIn("Invert Motion Axis", response.text)

    def test_root_and_trailing_slash_routes_open_web_ui(self) -> None:
        root = self.client.get("/", follow_redirects=False)
        ui_with_slash = self.client.get("/ui/")
        bilingual_with_slash = self.client.get("/ui-bilingual/")

        self.assertEqual(root.status_code, 307)
        self.assertEqual(root.headers["location"], "/ui-bilingual")
        self.assertEqual(ui_with_slash.status_code, 200)
        self.assertIn("Linear Motor Provider", ui_with_slash.text)
        self.assertEqual(bilingual_with_slash.status_code, 200)
        self.assertIn("Linear Motor Provider", bilingual_with_slash.text)

    def test_bilingual_web_ui_route(self) -> None:
        response = self.client.get("/ui-bilingual")
        script = self.client.get("/ui-bilingual/assets/app.js")

        self.assertEqual(response.status_code, 200)
        self.assertIn("Linear Motor Provider", response.text)
        self.assertIn("语言", response.text)
        self.assertIn("Language", response.text)
        self.assertEqual(script.status_code, 200)
        self.assertIn("renderCommandFeedback", script.text)
        self.assertIn("const canMove = connected && homed && motionPermit", script.text)
        self.assertIn("const canJog = connected && homed && motionPermit", script.text)
        self.assertIn("scheduleSnapshotRefresh", script.text)
        self.assertIn("UI_CONNECTED_STATUS_INTERVAL_MS", script.text)
        self.assertIn("系统使能", script.text)
        self.assertIn("System Enable", script.text)
        self.assertIn("\u53cd\u8f6c\u8fd0\u52a8\u8f74", script.text)
        self.assertIn("Invert Motion Axis", script.text)

    def test_server_config_uses_defaults_and_environment_overrides(self) -> None:
        with patch.dict("os.environ", {}, clear=True):
            default_config = resolve_server_config()

        self.assertEqual(default_config["host"], "0.0.0.0")
        self.assertEqual(default_config["port"], 8000)
        self.assertEqual(default_config["log_level"], "info")

        with patch.dict(
            "os.environ",
            {
                "LINEAR_AXIS_API_HOST": "127.0.0.1",
                "LINEAR_AXIS_API_PORT": "8010",
                "LINEAR_AXIS_API_LOG_LEVEL": "warning",
            },
            clear=True,
        ):
            overridden_config = resolve_server_config()

        self.assertEqual(overridden_config["host"], "127.0.0.1")
        self.assertEqual(overridden_config["port"], 8010)
        self.assertEqual(overridden_config["log_level"], "warning")


if __name__ == "__main__":
    unittest.main()
