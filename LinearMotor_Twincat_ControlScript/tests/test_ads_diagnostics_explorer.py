# -*- coding: utf-8 -*-
"""Tests for the read-only ADS diagnostics explorer."""

from __future__ import annotations

import unittest

from ads_diagnostics_explorer import _ams_hex_to_dotted, collect_report, render_text_report


class AdsDiagnosticsExplorerTests(unittest.TestCase):
    def test_collect_report_flags_secure_ads_error_and_records_bound_tcp_paths(self) -> None:
        def tcp_probe(host: str, port: int, timeout_s: float) -> tuple[bool, str]:
            return True, "connected"

        def bound_tcp_probe(source_ip: str, target_ip: str, port: int, timeout_s: float) -> tuple[bool, str]:
            if source_ip == "192.168.31.150":
                return True, "connected"
            return False, "source address cannot reach target"

        def ads_probe_runner(ams_netid: str, ads_port: int, target_ip: str | None, timeout_ms: int) -> dict:
            return {
                "label": "explicit_target_ip" if target_ip else "inferred_target_ip",
                "ams_netid": ams_netid,
                "ads_port": ads_port,
                "target_ip": target_ip,
                "ok": False,
                "elapsed_ms": 12,
                "error": "ADSError: TLS send error, secure ADS connection failed (29).",
                "error_code": 29,
            }

        report = collect_report(
            ams_netid="192.168.31.222.1.1",
            target_ip=None,
            ads_port=851,
            timeout_s=0.1,
            local_ipv4_reader=lambda: [
                {"interface_alias": "Ethernet", "ip_address": "192.168.31.150", "interface_metric": 5},
                {"interface_alias": "Wi-Fi", "ip_address": "10.10.1.5", "interface_metric": 50},
            ],
            route_reader=lambda target_ip: {
                "target_ip": target_ip,
                "interface_alias": "Ethernet",
                "next_hop": "0.0.0.0",
                "route_metric": 256,
            },
            local_ads_reader=lambda: {"ok": True, "address": "192.168.31.150.1.1:32778"},
            tcp_probe=tcp_probe,
            bound_tcp_probe=bound_tcp_probe,
            ads_probe_runner=ads_probe_runner,
            registry_reader=lambda: [{"path": "HKLM\\...", "values": {"DisableAdsTlsListening": "0"}}],
            static_route_paths=[],
        )

        self.assertTrue(report["read_only"])
        self.assertEqual(report["target"]["ip"], "192.168.31.222")
        self.assertEqual(report["tcp_ports"]["48898"]["status"], "pass")
        self.assertEqual(report["tcp_ports"]["8016"]["status"], "pass")
        self.assertEqual(report["bound_tcp_matrix"][0]["source_ip"], "192.168.31.150")
        self.assertEqual(report["ads_probes"][0]["error_code"], 29)
        self.assertIn("Secure ADS/TLS", "\n".join(report["conclusions"]))

    def test_render_text_report_includes_route_and_next_actions(self) -> None:
        report = {
            "read_only": True,
            "target": {"ams_netid": "192.168.31.222.1.1", "ip": "192.168.31.222", "ads_port": 851},
            "local_ads": {"ok": True, "address": "192.168.31.150.1.1:32778"},
            "route_to_target": {"interface_alias": "Ethernet", "next_hop": "0.0.0.0"},
            "tcp_ports": {
                "48898": {"status": "pass", "detail": "connected"},
                "8016": {"status": "pass", "detail": "connected"},
            },
            "local_ipv4": [
                {"interface_alias": "Ethernet", "ip_address": "192.168.31.150", "interface_metric": 5},
            ],
            "bound_tcp_matrix": [
                {"source_ip": "192.168.31.150", "target_ip": "192.168.31.222", "port": 48898, "ok": True, "detail": "connected"},
            ],
            "ads_probes": [
                {"label": "explicit_target_ip", "ok": False, "error": "timeout elapsed", "error_code": 1861},
            ],
            "registry": [],
            "static_routes": [],
            "conclusions": ["Backroute/interface metric is a likely suspect."],
        }

        text = render_text_report(report)

        self.assertIn("READ-ONLY", text)
        self.assertIn("192.168.31.222.1.1", text)
        self.assertIn("Ethernet", text)
        self.assertIn("Backroute/interface metric", text)

    def test_collect_report_flags_local_ads_address_missing_from_local_ipv4(self) -> None:
        report = collect_report(
            ams_netid="192.168.31.222.1.1",
            target_ip="192.168.31.222",
            ads_port=851,
            timeout_s=0.1,
            local_ipv4_reader=lambda: [
                {"interface_alias": "Clash", "ip_address": "198.18.0.1", "interface_metric": None},
                {"interface_alias": "Wi-Fi", "ip_address": "192.168.3.132", "interface_metric": 50},
            ],
            route_reader=lambda target_ip: {"target_ip": target_ip, "interface_alias": "Clash"},
            local_ads_reader=lambda: {"ok": True, "address": "<AmsAddress 192.168.31.150.1.1:32778>"},
            tcp_probe=lambda host, port, timeout_s: (True, "connected"),
            bound_tcp_probe=lambda source_ip, target_ip, port, timeout_s: (source_ip == "198.18.0.1", "connected"),
            ads_probe_runner=lambda ams_netid, ads_port, target_ip, timeout_ms: {"label": "probe", "ok": True},
            registry_reader=lambda: [],
            static_route_paths=[],
            run_ads_probe=False,
        )

        conclusions = "\n".join(report["conclusions"])

        self.assertIn("Local ADS address", conclusions)
        self.assertIn("Clash", conclusions)

    def test_collect_report_classifies_legacy_symbol_contract(self) -> None:
        report = collect_report(
            ams_netid="192.168.31.222.1.1",
            target_ip="192.168.31.222",
            ads_port=851,
            timeout_s=0.1,
            local_ipv4_reader=lambda: [],
            route_reader=lambda target_ip: {"target_ip": target_ip, "interface_alias": "Ethernet"},
            local_ads_reader=lambda: {"ok": True, "address": "192.168.100.5.1.1:32778"},
            tcp_probe=lambda host, port, timeout_s: (True, "connected"),
            bound_tcp_probe=lambda source_ip, target_ip, port, timeout_s: (False, "not used"),
            ads_probe_runner=lambda ams_netid, ads_port, target_ip, timeout_ms: {"label": "probe", "ok": True},
            symbol_probe_runner=lambda ams_netid, ads_port, target_ip, timeout_ms: {
                "ok": True,
                "symbol_count": 4,
                "sample_symbols": [
                    "GVL_Control.g_bEnableAxis",
                    "GVL_Control.g_bExecuteMoveAbsolute",
                    "GVL_Status.g_rActualPosition",
                    "GVL_Status.g_bDriveReady",
                ],
            },
            registry_reader=lambda: [],
            static_route_paths=[],
        )

        self.assertEqual(report["symbol_probe"]["contract"], "legacy_single_axis")
        self.assertIn("legacy single-axis", "\n".join(report["conclusions"]))

    def test_ams_hex_to_dotted_converts_twincat_registry_value(self) -> None:
        self.assertEqual(_ams_hex_to_dotted("C0A81F230101"), "192.168.31.35.1.1")


if __name__ == "__main__":
    unittest.main()
