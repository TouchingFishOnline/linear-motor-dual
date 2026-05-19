# -*- coding: utf-8 -*-
"""Tests for the reversible ADS route experiment script."""

from __future__ import annotations

import unittest
from pathlib import Path

from ads_route_experiment import build_experiment_plan, run_experiment


class AdsRouteExperimentTests(unittest.TestCase):
    def _snapshot(self, route_alias: str = "Clash") -> dict:
        return {
            "target": {"ams_netid": "192.168.31.222.1.1", "ip": "192.168.31.222", "ads_port": 851},
            "route_to_target": {"interface_alias": route_alias, "interface_index": 7},
            "local_ipv4": [
                {
                    "interface_index": 11,
                    "interface_alias": "Ethernet",
                    "ip_address": "192.168.31.150",
                    "interface_metric": 75,
                    "automatic_metric": True,
                },
                {
                    "interface_index": 7,
                    "interface_alias": "Clash",
                    "ip_address": "198.18.0.1",
                    "interface_metric": 50,
                    "automatic_metric": False,
                },
            ],
            "ads_probes": [],
            "conclusions": [],
        }

    def test_build_plan_changes_preferred_and_suspicious_interface_metrics(self) -> None:
        plan = build_experiment_plan(
            initial_snapshot=self._snapshot(),
            preferred_interface="Ethernet",
            preferred_source_ip="192.168.31.150",
            preferred_metric=5,
            suspicious_metric=5000,
            add_host_route=True,
        )

        commands = [" ".join(step["command"]) for step in plan["apply_steps"]]
        restore = [" ".join(step["command"]) for step in plan["restore_steps"]]

        self.assertTrue(any("Ethernet" in command and "InterfaceMetric 5" in command for command in commands))
        self.assertTrue(any("Clash" in command and "InterfaceMetric 5000" in command for command in commands))
        self.assertTrue(any("New-NetRoute" in command and "192.168.31.222/32" in command for command in commands))
        self.assertTrue(any("Remove-NetRoute" in command and "192.168.31.222/32" in command for command in restore))
        self.assertTrue(any("AutomaticMetric Enabled" in command for command in restore))

    def test_numeric_automatic_metric_one_restores_to_enabled(self) -> None:
        snapshot = self._snapshot()
        snapshot["local_ipv4"][0]["automatic_metric"] = 1

        plan = build_experiment_plan(
            initial_snapshot=snapshot,
            preferred_interface="Ethernet",
            preferred_source_ip="192.168.31.150",
            preferred_metric=5,
            suspicious_metric=5000,
            add_host_route=False,
        )

        restore = [" ".join(step["command"]) for step in plan["restore_steps"]]

        self.assertTrue(any("Ethernet" in command and "AutomaticMetric Enabled" in command for command in restore))

    def test_build_plan_skips_unrestorable_suspicious_interface(self) -> None:
        snapshot = self._snapshot()
        snapshot["local_ipv4"][1]["interface_metric"] = None
        snapshot["local_ipv4"][1]["automatic_metric"] = "Disabled"

        plan = build_experiment_plan(
            initial_snapshot=snapshot,
            preferred_interface="Ethernet",
            preferred_source_ip="192.168.31.150",
            preferred_metric=5,
            suspicious_metric=5000,
            add_host_route=False,
        )

        commands = [" ".join(step["command"]) for step in plan["apply_steps"]]

        self.assertFalse(any("Clash" in command for command in commands))
        self.assertIn("Clash", plan["skipped_steps"][0]["description"])

    def test_dry_run_does_not_execute_commands(self) -> None:
        executed: list[list[str]] = []

        report = run_experiment(
            ams_netid="192.168.31.222.1.1",
            target_ip="192.168.31.222",
            ads_port=851,
            preferred_interface="Ethernet",
            preferred_source_ip="192.168.31.150",
            apply=False,
            snapshot_reader=lambda **kwargs: self._snapshot(),
            command_runner=lambda command, timeout_s: executed.append(list(command)) or (0, "", ""),
            artifact_writer=lambda payload, root: Path("experiment.json"),
        )

        self.assertEqual(executed, [])
        self.assertEqual(report["status"], "dry_run")
        self.assertIn("initial_snapshot", report)
        self.assertNotIn("restore_snapshot", report)

    def test_preferred_source_ip_must_belong_to_preferred_interface(self) -> None:
        with self.assertRaises(ValueError):
            build_experiment_plan(
                initial_snapshot=self._snapshot(),
                preferred_interface="Ethernet",
                preferred_source_ip="192.168.99.99",
                preferred_metric=5,
                suspicious_metric=5000,
                add_host_route=False,
            )

    def test_run_experiment_reports_plan_failure_without_traceback(self) -> None:
        report = run_experiment(
            ams_netid="192.168.31.222.1.1",
            target_ip="192.168.31.222",
            ads_port=851,
            preferred_interface="Ethernet",
            preferred_source_ip="192.168.99.99",
            apply=False,
            snapshot_reader=lambda **kwargs: self._snapshot(),
            command_runner=lambda command, timeout_s: (0, "", ""),
            artifact_writer=lambda payload, root: Path("experiment.json"),
        )

        self.assertEqual(report["status"], "plan_failed")
        self.assertIn("Preferred interface/source IP", report["error"])

    def test_apply_restores_metrics_after_probe_failure(self) -> None:
        executed: list[str] = []
        calls = {"snapshot": 0}

        def snapshot_reader(**kwargs) -> dict:
            calls["snapshot"] += 1
            if calls["snapshot"] == 2:
                raise RuntimeError("ADS probe failed during experiment")
            return self._snapshot(route_alias="Ethernet" if calls["snapshot"] > 1 else "Clash")

        def command_runner(command: list[str], timeout_s: float) -> tuple[int, str, str]:
            executed.append(" ".join(command))
            return 0, "", ""

        report = run_experiment(
            ams_netid="192.168.31.222.1.1",
            target_ip="192.168.31.222",
            ads_port=851,
            preferred_interface="Ethernet",
            preferred_source_ip="192.168.31.150",
            apply=True,
            snapshot_reader=snapshot_reader,
            command_runner=command_runner,
            artifact_writer=lambda payload, root: Path("experiment.json"),
        )

        self.assertEqual(report["status"], "failed_restored")
        self.assertIn("ADS probe failed", report["error"])
        self.assertTrue(any("InterfaceMetric 5" in command for command in executed))
        self.assertTrue(any("AutomaticMetric Enabled" in command for command in executed))
        self.assertIn("restore_snapshot", report)


if __name__ == "__main__":
    unittest.main()
