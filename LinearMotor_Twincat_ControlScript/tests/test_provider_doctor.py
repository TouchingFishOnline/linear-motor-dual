# -*- coding: utf-8 -*-
"""Tests for the CLI doctor diagnostics."""

from __future__ import annotations

import io
import importlib.machinery
import json
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from provider_doctor import (
    CheckStatus,
    DoctorCheck,
    DoctorReport,
    _default_command_runner,
    render_text_report,
    run_doctor,
)
from provider_cli import main as cli_main


class ProviderDoctorTests(unittest.TestCase):
    def test_doctor_collects_cli_checkable_ads_prerequisites_without_ads_probe(self) -> None:
        report = run_doctor(
            ads_probe=False,
            api_url="http://127.0.0.1:65535",
            timeout_s=0.01,
            tcp_probe=lambda host, port, timeout_s: (False, "connection refused"),
            command_runner=lambda command, timeout_s: (1, "", "firewall command unavailable"),
            url_fetcher=lambda url, timeout_s: (False, 0, "api unavailable"),
            environ={"LINEAR_AXIS_MODE": "live"},
        )

        checks = {check.id: check for check in report.checks}

        self.assertEqual(checks["python.version"].status, CheckStatus.PASS)
        self.assertEqual(checks["dependency.pyads"].status, CheckStatus.PASS)
        self.assertEqual(checks["config.ams_netid"].status, CheckStatus.PASS)
        self.assertEqual(checks["config.ads_port"].status, CheckStatus.PASS)
        self.assertEqual(checks["network.target_ip"].details["target_ip"], "192.168.31.222")
        self.assertEqual(checks["network.ads_tcp_48898"].status, CheckStatus.WARN)
        self.assertEqual(checks["network.secure_ads_tcp_8016"].status, CheckStatus.WARN)
        self.assertEqual(checks["firewall.local_ads_ports"].status, CheckStatus.WARN)
        self.assertEqual(checks["api.health"].status, CheckStatus.WARN)
        self.assertEqual(checks["ads.probe"].status, CheckStatus.SKIP)
        self.assertEqual(checks["safety.remote_watchdog"].status, CheckStatus.WARN)
        self.assertEqual(report.overall_status, CheckStatus.WARN)

    def test_text_report_includes_actions_for_operator(self) -> None:
        report = DoctorReport(
            overall_status=CheckStatus.WARN,
            checks=[
                DoctorCheck(
                    id="network.ads_tcp_48898",
                    label="ADS TCP port",
                    status=CheckStatus.WARN,
                    message="TCP 48898 is not reachable.",
                    remediation=["Open TCP 48898 on the TwinCAT runtime PC firewall."],
                )
            ],
        )

        text = render_text_report(report)

        self.assertIn("Linear Motor Provider Doctor", text)
        self.assertIn("[WARN] ADS TCP port", text)
        self.assertIn("Open TCP 48898", text)

    def test_doctor_reports_invalid_ads_port_without_crashing(self) -> None:
        report = run_doctor(
            ads_probe=False,
            tcp_probe=lambda host, port, timeout_s: (False, "not called"),
            command_runner=lambda command, timeout_s: (0, "", ""),
            url_fetcher=lambda url, timeout_s: (False, 0, "not called"),
            environ={"LINEAR_AXIS_AMS_PORT": "not-a-number"},
        )

        checks = {check.id: check for check in report.checks}

        self.assertEqual(checks["config.ads_port"].status, CheckStatus.FAIL)
        self.assertIn("not-a-number", checks["config.ads_port"].message)
        self.assertEqual(report.overall_status, CheckStatus.FAIL)

    def test_default_command_runner_tolerates_non_utf8_command_output(self) -> None:
        code, stdout, stderr = _default_command_runner(
            [
                "python",
                "-c",
                "import sys; sys.stdout.buffer.write(bytes([0xad]) + b'48898')",
            ],
            timeout_s=2.0,
        )

        self.assertEqual(code, 0)
        self.assertIn("48898", stdout)
        self.assertEqual(stderr, "")

    def test_cli_doctor_json_output(self) -> None:
        output = io.StringIO()
        report = DoctorReport(
            overall_status=CheckStatus.PASS,
            checks=[
                DoctorCheck(
                    id="python.version",
                    label="Python",
                    status=CheckStatus.PASS,
                    message="Python is supported.",
                )
            ],
        )

        exit_code = cli_main(
            ["doctor", "--json"],
            stdout=output,
            doctor_runner=lambda **kwargs: report,
        )

        self.assertEqual(exit_code, 0)
        payload = json.loads(output.getvalue())
        self.assertEqual(payload["overall_status"], "pass")
        self.assertEqual(payload["checks"][0]["id"], "python.version")

    def test_ads_probe_reports_secure_ads_error_text_and_action(self) -> None:
        class FakeADSError(Exception):
            err_code = 29

            def __repr__(self) -> str:
                return "ADSError(29)"

            def __str__(self) -> str:
                return "ADSError: TLS send error, secure ADS connection failed (29). "

        class FakeConnection:
            def __init__(self, ams_netid: str, port: int, target_ip: str | None = None) -> None:
                self.ams_netid = ams_netid
                self.port = port
                self.target_ip = target_ip

            def open(self) -> None:
                pass

            def read_state(self) -> object:
                raise FakeADSError()

            def close(self) -> None:
                pass

        fake_pyads = SimpleNamespace(
            Connection=FakeConnection,
            __spec__=importlib.machinery.ModuleSpec("pyads", loader=None),
        )

        with patch.dict(sys.modules, {"pyads": fake_pyads}):
            report = run_doctor(
                ads_probe=True,
                tcp_probe=lambda host, port, timeout_s: (True, "ok"),
                command_runner=lambda command, timeout_s: (0, "", ""),
                url_fetcher=lambda url, timeout_s: (True, 200, "ok"),
                environ={"LINEAR_AXIS_AMS_NETID": "192.168.31.222.1.1"},
            )

        check = {check.id: check for check in report.checks}["ads.probe"]

        self.assertEqual(check.status, CheckStatus.WARN)
        self.assertIn("TLS send error", check.message)
        self.assertIn("Secure ADS", "\n".join(check.remediation))

    def test_ads_probe_uses_configured_target_ip_when_netid_differs(self) -> None:
        calls: list[tuple[str, int, str | None]] = []

        class FakeConnection:
            def __init__(self, ams_netid: str, port: int, target_ip: str | None = None) -> None:
                calls.append((ams_netid, port, target_ip))

            def open(self) -> None:
                pass

            def read_state(self) -> object:
                return ("RUN", "RUN")

            def close(self) -> None:
                pass

        fake_pyads = SimpleNamespace(
            Connection=FakeConnection,
            __spec__=importlib.machinery.ModuleSpec("pyads", loader=None),
        )

        with patch.dict(sys.modules, {"pyads": fake_pyads}):
            report = run_doctor(
                ads_probe=True,
                tcp_probe=lambda host, port, timeout_s: (True, "ok"),
                command_runner=lambda command, timeout_s: (0, "", ""),
                url_fetcher=lambda url, timeout_s: (True, 200, "ok"),
                environ={
                    "LINEAR_AXIS_AMS_NETID": "5.6.7.8.1.1",
                    "LINEAR_AXIS_TARGET_IP": "192.168.31.222",
                },
            )

        checks = {check.id: check for check in report.checks}

        self.assertEqual(checks["network.target_ip"].details["target_ip"], "192.168.31.222")
        self.assertEqual(calls[0], ("5.6.7.8.1.1", 851, "192.168.31.222"))


if __name__ == "__main__":
    unittest.main()
