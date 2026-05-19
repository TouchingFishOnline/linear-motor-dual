# -*- coding: utf-8 -*-
"""Read-only ADS routing and network diagnostics explorer.

This script is intentionally observational: it does not modify routes,
network metrics, firewall rules, TwinCAT projects, or PLC variables.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

import config


CommandRunner = Callable[[Sequence[str], float], tuple[int, str, str]]
TcpProbe = Callable[[str, int, float], tuple[bool, str]]
BoundTcpProbe = Callable[[str, str, int, float], tuple[bool, str]]

SUPERVISOR_REQUIRED_SYMBOLS = {
    "GVL_Control.g_bReqSystemEnable",
    "GVL_Control.g_bReqHome",
    "GVL_Control.g_bReqMoveAbs",
    "GVL_Status.g_wHomeStatuswordRaw",
    "GVL_Status.g_bHomeDoneLatched",
    "GVL_Status.g_rMotionActualPosition",
    "GVL_Status.g_sSupervisorState",
}

LEGACY_REQUIRED_SYMBOLS = {
    "GVL_Control.g_bEnableAxis",
    "GVL_Control.g_bExecuteMoveAbsolute",
    "GVL_Control.g_bHomeStart",
    "GVL_Status.g_rActualPosition",
    "GVL_Status.g_bDriveReady",
    "GVL_Status.g_bHomeDone",
}


DEFAULT_STATIC_ROUTE_PATHS = (
    Path(r"C:\TwinCAT\3.1\Target\StaticRoutes.xml"),
    Path(r"C:\ProgramData\Beckhoff\TwinCAT\3.1\Target\StaticRoutes.xml"),
    Path(r"C:\ProgramData\Beckhoff\TwinCAT\3.1\Boot\StaticRoutes.xml"),
)


def collect_report(
    *,
    ams_netid: str,
    target_ip: Optional[str],
    ads_port: int,
    timeout_s: float = 1.0,
    local_ipv4_reader: Optional[Callable[[], list[dict[str, Any]]]] = None,
    route_reader: Optional[Callable[[str], dict[str, Any]]] = None,
    local_ads_reader: Optional[Callable[[], dict[str, Any]]] = None,
    tcp_probe: Optional[TcpProbe] = None,
    bound_tcp_probe: Optional[BoundTcpProbe] = None,
    ads_probe_runner: Optional[Callable[[str, int, Optional[str], int], dict[str, Any]]] = None,
    symbol_probe_runner: Optional[Callable[[str, int, Optional[str], int], dict[str, Any]]] = None,
    registry_reader: Optional[Callable[[], list[dict[str, Any]]]] = None,
    static_route_paths: Optional[Sequence[Path]] = None,
    run_ads_probe: bool = True,
    run_symbol_probe: bool = True,
) -> dict[str, Any]:
    resolved_target_ip = target_ip or _target_ip_from_ams_netid(ams_netid)
    local_ipv4_reader = local_ipv4_reader or _read_local_ipv4
    route_reader = route_reader or _read_route_to_target
    local_ads_reader = local_ads_reader or _read_local_ads_address
    tcp_probe = tcp_probe or _tcp_probe
    bound_tcp_probe = bound_tcp_probe or _bound_tcp_probe
    ads_probe_runner = ads_probe_runner or _run_ads_probe
    symbol_probe_runner = symbol_probe_runner or _run_symbol_probe
    registry_reader = registry_reader or _read_twincat_registry
    route_paths = tuple(static_route_paths) if static_route_paths is not None else DEFAULT_STATIC_ROUTE_PATHS

    local_ipv4 = local_ipv4_reader()
    route_to_target = route_reader(resolved_target_ip) if resolved_target_ip else {"error": "No target IP available"}
    local_ads = local_ads_reader()

    tcp_ports: dict[str, dict[str, Any]] = {}
    bound_matrix: list[dict[str, Any]] = []
    if resolved_target_ip:
        for port in (48898, 8016):
            ok, detail = tcp_probe(resolved_target_ip, port, timeout_s)
            tcp_ports[str(port)] = {"status": "pass" if ok else "warn", "detail": detail}
        for item in local_ipv4:
            source_ip = item.get("ip_address")
            if not source_ip:
                continue
            for port in (48898, 8016):
                ok, detail = bound_tcp_probe(str(source_ip), resolved_target_ip, port, timeout_s)
                bound_matrix.append(
                    {
                        "source_ip": source_ip,
                        "source_interface": item.get("interface_alias"),
                        "target_ip": resolved_target_ip,
                        "port": port,
                        "ok": ok,
                        "detail": detail,
                    }
                )

    ads_probes: list[dict[str, Any]] = []
    if run_ads_probe and resolved_target_ip:
        timeout_ms = max(100, int(timeout_s * 1000))
        ads_probes.append(ads_probe_runner(ams_netid, ads_port, resolved_target_ip, timeout_ms))

    symbol_probe: dict[str, Any] = {"skipped": True}
    if run_symbol_probe and resolved_target_ip:
        timeout_ms = max(100, int(timeout_s * 1000))
        symbol_probe = symbol_probe_runner(ams_netid, ads_port, resolved_target_ip, timeout_ms)
        symbol_probe.update(_classify_symbol_contract(symbol_probe.get("sample_symbols", [])))

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "read_only": True,
        "target": {"ams_netid": ams_netid, "ip": resolved_target_ip, "ads_port": ads_port},
        "local_ads": local_ads,
        "local_ipv4": local_ipv4,
        "route_to_target": route_to_target,
        "tcp_ports": tcp_ports,
        "bound_tcp_matrix": bound_matrix,
        "registry": registry_reader(),
        "static_routes": _read_static_routes(route_paths, ams_netid, resolved_target_ip),
        "ads_probes": ads_probes,
        "symbol_probe": symbol_probe,
    }
    report["conclusions"] = _build_conclusions(report)
    return report


def render_text_report(report: dict[str, Any]) -> str:
    target = report["target"]
    lines = [
        "ADS Diagnostics Explorer (READ-ONLY)",
        f"Generated: {report.get('generated_at', '')}",
        f"Target AMS NetId: {target.get('ams_netid')}",
        f"Target IP: {target.get('ip')}",
        f"PLC ADS port: {target.get('ads_port')}",
        "",
        "Local ADS",
        f"  {report.get('local_ads')}",
        "",
        "Route To Target",
        f"  {report.get('route_to_target')}",
        "",
        "TCP Ports",
    ]
    for port, result in report.get("tcp_ports", {}).items():
        lines.append(f"  {port}: {result.get('status')} - {result.get('detail')}")

    lines.extend(["", "Local IPv4 Interfaces"])
    for item in report.get("local_ipv4", []):
        lines.append(
            "  {interface_alias} ip={ip_address} metric={interface_metric}".format(
                interface_alias=item.get("interface_alias"),
                ip_address=item.get("ip_address"),
                interface_metric=item.get("interface_metric", ""),
            )
        )

    lines.extend(["", "Bound TCP Matrix"])
    for item in report.get("bound_tcp_matrix", []):
        lines.append(
            "  {source_ip} -> {target_ip}:{port} ok={ok} {detail}".format(
                source_ip=item.get("source_ip"),
                target_ip=item.get("target_ip"),
                port=item.get("port"),
                ok=item.get("ok"),
                detail=item.get("detail"),
            )
        )

    lines.extend(["", "ADS Probes"])
    for item in report.get("ads_probes", []):
        lines.append(
            "  {label}: ok={ok} elapsed_ms={elapsed_ms} error_code={error_code} error={error}".format(
                label=item.get("label"),
                ok=item.get("ok"),
                elapsed_ms=item.get("elapsed_ms"),
                error_code=item.get("error_code", ""),
                error=item.get("error", ""),
            )
        )

    lines.extend(["", "Symbol Contract"])
    lines.append(f"  {report.get('symbol_probe')}")

    lines.extend(["", "Conclusions"])
    for conclusion in report.get("conclusions", []):
        lines.append(f"  - {conclusion}")
    return "\n".join(lines).rstrip() + "\n"


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only ADS routing and network diagnostics explorer.")
    parser.add_argument("--ams-netid", default=os.getenv("LINEAR_AXIS_AMS_NETID", config.PLC_AMS_NETID))
    parser.add_argument("--target-ip", default=os.getenv("LINEAR_AXIS_TARGET_IP", config.PLC_TARGET_IP) or None)
    parser.add_argument("--port", type=int, default=int(os.getenv("LINEAR_AXIS_AMS_PORT", str(config.PLC_PORT))))
    parser.add_argument("--timeout-s", type=float, default=1.0)
    parser.add_argument("--json", action="store_true", help="Emit JSON instead of text.")
    parser.add_argument("--skip-ads-probe", action="store_true", help="Skip pyads read_state probes.")
    parser.add_argument("--skip-symbol-probe", action="store_true", help="Skip pyads get_all_symbols probe.")
    args = parser.parse_args(argv)

    report = collect_report(
        ams_netid=args.ams_netid,
        target_ip=args.target_ip,
        ads_port=args.port,
        timeout_s=args.timeout_s,
        run_ads_probe=not args.skip_ads_probe,
        run_symbol_probe=not args.skip_symbol_probe,
    )
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_text_report(report), end="")
    return 0


def _target_ip_from_ams_netid(ams_netid: str) -> Optional[str]:
    parts = ams_netid.split(".")
    if len(parts) != 6:
        return None
    try:
        octets = [int(part) for part in parts[:4]]
    except ValueError:
        return None
    if not all(0 <= octet <= 255 for octet in octets):
        return None
    return ".".join(str(octet) for octet in octets)


def _read_local_ipv4() -> list[dict[str, Any]]:
    ip_rows = _powershell_json(
        "Get-NetIPAddress -AddressFamily IPv4 | "
        "Where-Object {$_.IPAddress -ne '127.0.0.1'} | "
        "Select-Object InterfaceIndex,InterfaceAlias,IPAddress,PrefixLength"
    )
    interface_rows = _powershell_json(
        "Get-NetIPInterface -AddressFamily IPv4 | "
        "Select-Object InterfaceIndex,InterfaceAlias,InterfaceMetric,AutomaticMetric,ConnectionState,Dhcp"
    )
    metrics = {str(row.get("InterfaceIndex")): row for row in _as_list(interface_rows)}
    result: list[dict[str, Any]] = []
    for row in _as_list(ip_rows):
        metric = metrics.get(str(row.get("InterfaceIndex")), {})
        result.append(
            {
                "interface_index": row.get("InterfaceIndex"),
                "interface_alias": row.get("InterfaceAlias"),
                "ip_address": row.get("IPAddress"),
                "prefix_length": row.get("PrefixLength"),
                "interface_metric": metric.get("InterfaceMetric"),
                "automatic_metric": metric.get("AutomaticMetric"),
                "connection_state": metric.get("ConnectionState"),
                "dhcp": metric.get("Dhcp"),
            }
        )
    return result


def _read_route_to_target(target_ip: str) -> dict[str, Any]:
    rows = _powershell_json(
        f"Find-NetRoute -RemoteIPAddress {target_ip} | "
        "Select-Object InterfaceIndex,InterfaceAlias,NextHop,RouteMetric,DestinationPrefix"
    )
    items = _as_list(rows)
    if not items:
        return {"target_ip": target_ip, "error": "No route returned by Find-NetRoute"}
    first = items[0]
    return {
        "target_ip": target_ip,
        "interface_index": first.get("InterfaceIndex"),
        "interface_alias": first.get("InterfaceAlias"),
        "next_hop": first.get("NextHop"),
        "route_metric": first.get("RouteMetric"),
        "destination_prefix": first.get("DestinationPrefix"),
    }


def _read_local_ads_address() -> dict[str, Any]:
    for entry in _read_twincat_registry():
        ams_hex = entry.get("values", {}).get("AmsNetId")
        if ams_hex:
            dotted = _ams_hex_to_dotted(str(ams_hex))
            if dotted:
                return {"ok": True, "source": "registry", "address": dotted}
    return {
        "ok": False,
        "source": "registry",
        "error": "TwinCAT local AmsNetId was not found in the inspected registry paths.",
    }


def _ams_hex_to_dotted(value: str) -> Optional[str]:
    text = value.strip()
    if text.lower().startswith("0x"):
        text = text[2:]
    if len(text) != 12:
        return None
    try:
        parts = [int(text[index : index + 2], 16) for index in range(0, 12, 2)]
    except ValueError:
        return None
    return ".".join(str(part) for part in parts)


def _run_ads_probe(ams_netid: str, ads_port: int, target_ip: Optional[str], timeout_ms: int) -> dict[str, Any]:
    label = "explicit_target_ip" if target_ip else "inferred_target_ip"
    started = time.perf_counter()
    plc = None
    try:
        import pyads

        if hasattr(pyads, "set_timeout"):
            pyads.set_timeout(timeout_ms)
        plc = pyads.Connection(ams_netid, ads_port, target_ip) if target_ip else pyads.Connection(ams_netid, ads_port)
        plc.open()
        state = plc.read_state()
        return {
            "label": label,
            "ams_netid": ams_netid,
            "ads_port": ads_port,
            "target_ip": target_ip,
            "ok": True,
            "elapsed_ms": _elapsed_ms(started),
            "state": repr(state),
        }
    except Exception as exc:
        result = {
            "label": label,
            "ams_netid": ams_netid,
            "ads_port": ads_port,
            "target_ip": target_ip,
            "ok": False,
            "elapsed_ms": _elapsed_ms(started),
            "error": _format_exception(exc),
            "exception": repr(exc),
        }
        err_code = getattr(exc, "err_code", None)
        if err_code is not None:
            result["error_code"] = err_code
        return result
    finally:
        if plc is not None:
            try:
                plc.close()
            except Exception:
                pass


def _run_symbol_probe(ams_netid: str, ads_port: int, target_ip: Optional[str], timeout_ms: int) -> dict[str, Any]:
    started = time.perf_counter()
    plc = None
    try:
        import pyads

        if hasattr(pyads, "set_timeout"):
            pyads.set_timeout(timeout_ms)
        plc = pyads.Connection(ams_netid, ads_port, target_ip) if target_ip else pyads.Connection(ams_netid, ads_port)
        plc.open()
        symbols = plc.get_all_symbols()
        names = sorted(str(symbol.name) for symbol in symbols)
        return {
            "ok": True,
            "elapsed_ms": _elapsed_ms(started),
            "symbol_count": len(names),
            "sample_symbols": names,
        }
    except Exception as exc:
        result = {
            "ok": False,
            "elapsed_ms": _elapsed_ms(started),
            "error": _format_exception(exc),
            "exception": repr(exc),
            "sample_symbols": [],
        }
        err_code = getattr(exc, "err_code", None)
        if err_code is not None:
            result["error_code"] = err_code
        return result
    finally:
        if plc is not None:
            try:
                plc.close()
            except Exception:
                pass


def _classify_symbol_contract(symbol_names: Sequence[str]) -> dict[str, Any]:
    symbols = set(symbol_names)
    supervisor_missing = sorted(SUPERVISOR_REQUIRED_SYMBOLS - symbols)
    legacy_missing = sorted(LEGACY_REQUIRED_SYMBOLS - symbols)
    supervisor_present = len(SUPERVISOR_REQUIRED_SYMBOLS) - len(supervisor_missing)
    legacy_present = len(LEGACY_REQUIRED_SYMBOLS) - len(legacy_missing)
    if supervisor_present == len(SUPERVISOR_REQUIRED_SYMBOLS):
        contract = "supervisor_dual_drive"
    elif legacy_present >= 4 and supervisor_present < len(SUPERVISOR_REQUIRED_SYMBOLS):
        contract = "legacy_single_axis"
    else:
        contract = "mixed_or_unknown"
    return {
        "contract": contract,
        "supervisor_present": supervisor_present,
        "supervisor_expected": len(SUPERVISOR_REQUIRED_SYMBOLS),
        "supervisor_missing": supervisor_missing,
        "legacy_present": legacy_present,
        "legacy_expected": len(LEGACY_REQUIRED_SYMBOLS),
        "legacy_missing": legacy_missing,
    }


def _read_twincat_registry() -> list[dict[str, Any]]:
    paths = [
        r"HKLM\SOFTWARE\WOW6432Node\Beckhoff\TwinCAT3\System",
        r"HKLM\SOFTWARE\Beckhoff\TwinCAT3\System",
    ]
    entries: list[dict[str, Any]] = []
    for path in paths:
        code, stdout, stderr = _run_command(["reg", "query", path], 2.0)
        entries.append(
            {
                "path": path,
                "ok": code == 0,
                "values": _parse_reg_query(stdout) if code == 0 else {},
                "error": stderr.strip() if code != 0 else "",
            }
        )
    return entries


def _read_static_routes(paths: Sequence[Path], ams_netid: str, target_ip: Optional[str]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for path in paths:
        entry: dict[str, Any] = {"path": str(path), "exists": path.exists()}
        if path.exists():
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
                entry.update(
                    {
                        "contains_target_ams_netid": ams_netid in text,
                        "contains_target_ip": bool(target_ip and target_ip in text),
                        "contains_secure_only": 'SecureOnly="True"' in text or "SecureOnly='True'" in text,
                    }
                )
            except Exception as exc:
                entry["error"] = _format_exception(exc)
        entries.append(entry)
    return entries


def _tcp_probe(host: str, port: int, timeout_s: float) -> tuple[bool, str]:
    try:
        with socket.create_connection((host, port), timeout=timeout_s):
            return True, "connected"
    except OSError as exc:
        return False, str(exc)


def _bound_tcp_probe(source_ip: str, target_ip: str, port: int, timeout_s: float) -> tuple[bool, str]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout_s)
    try:
        sock.bind((source_ip, 0))
        sock.connect((target_ip, port))
        return True, "connected"
    except OSError as exc:
        return False, str(exc)
    finally:
        sock.close()


def _build_conclusions(report: dict[str, Any]) -> list[str]:
    conclusions: list[str] = []
    ads_probes = report.get("ads_probes", [])
    tcp_ports = report.get("tcp_ports", {})
    bound_matrix = report.get("bound_tcp_matrix", [])
    local_ipv4 = report.get("local_ipv4", [])
    route_to_target = report.get("route_to_target", {})
    local_ads_ip = _extract_local_ads_ip(report.get("local_ads", {}))
    symbol_probe = report.get("symbol_probe", {})

    if symbol_probe.get("contract") == "legacy_single_axis":
        conclusions.append(
            "PLC symbols match the legacy single-axis GVL contract, but the current live provider expects the supervisor dual-drive contract."
        )
    elif symbol_probe.get("contract") == "mixed_or_unknown" and symbol_probe.get("ok"):
        conclusions.append(
            "PLC symbols do not fully match the provider's expected supervisor contract. Check missing supervisor symbols in symbol_probe."
        )
    if any(item.get("error_code") == 29 for item in ads_probes):
        conclusions.append(
            "Secure ADS/TLS negotiation failed. Check Secure ADS route trust/certificates or a SecureOnly route setting."
        )
    if any(item.get("error_code") == 30 for item in ads_probes):
        conclusions.append("Secure ADS access was denied. Check route credentials and trust settings on the runtime PC.")
    if all(tcp_ports.get(str(port), {}).get("status") == "pass" for port in (48898, 8016)) and any(
        not item.get("ok") for item in ads_probes
    ):
        conclusions.append(
            "ADS TCP ports are reachable but read_state failed. Route/backroute, Secure ADS, or TwinCAT runtime state is more likely than basic IP reachability."
        )
    if any(str(item.get("error_code")) == "1861" or "timeout" in str(item.get("error", "")).lower() for item in ads_probes):
        conclusions.append(
            "ADS timed out after TCP connectivity. Verify the runtime PC backroute points to this PC's correct NIC/IP and review interface metrics."
        )

    reachable_sources = {item.get("source_ip") for item in bound_matrix if item.get("ok")}
    if len(reachable_sources) > 1:
        conclusions.append(
            "Multiple local source IPs can reach the runtime TCP ports. Confirm the TwinCAT backroute uses the intended control-side NIC."
        )
    local_ips = {str(item.get("ip_address")) for item in local_ipv4 if item.get("ip_address")}
    if local_ads_ip and local_ads_ip not in local_ips:
        conclusions.append(
            f"Local ADS address {local_ads_ip} is not present in the current local IPv4 list. Recheck the local AMS NetId/backroute and active NIC configuration."
        )
    route_alias = str(route_to_target.get("interface_alias") or "")
    suspicious_aliases = ("clash", "vpn", "wsl", "virtual", "vethernet", "vmware", "virtualbox")
    if route_alias and any(token in route_alias.lower() for token in suspicious_aliases):
        conclusions.append(
            f"Windows route to the runtime currently uses interface {route_alias!r}. If this is not the physical ADS control NIC, adjust interface metrics or routes."
        )
    if not conclusions:
        conclusions.append("No specific ADS routing conclusion was detected from the collected read-only probes.")
    return conclusions


def _extract_local_ads_ip(local_ads: dict[str, Any]) -> Optional[str]:
    address = str(local_ads.get("address", ""))
    parts = address.replace("<", " ").replace(">", " ").replace(":", " ").split()
    for part in parts:
        octets = part.split(".")
        if len(octets) >= 4:
            try:
                first_four = [int(item) for item in octets[:4]]
            except ValueError:
                continue
            if all(0 <= item <= 255 for item in first_four):
                return ".".join(str(item) for item in first_four)
    return None


def _powershell_json(script: str) -> Any:
    command = [
        "powershell",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-Command",
        f"{script} | ConvertTo-Json -Depth 5",
    ]
    code, stdout, stderr = _run_command(command, 5.0)
    if code != 0 or not stdout.strip():
        return []
    try:
        return json.loads(stdout)
    except json.JSONDecodeError:
        return [{"error": "Could not parse PowerShell JSON", "stdout": stdout, "stderr": stderr}]


def _run_command(command: Sequence[str], timeout_s: float) -> tuple[int, str, str]:
    try:
        completed = subprocess.run(
            list(command),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            check=False,
        )
    except Exception as exc:
        return 1, "", _format_exception(exc)
    return completed.returncode, completed.stdout, completed.stderr


def _parse_reg_query(stdout: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in stdout.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[1].startswith("REG_"):
            values[parts[0]] = " ".join(parts[2:])
    return values


def _as_list(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    if isinstance(value, dict):
        return [value]
    return []


def _elapsed_ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def _format_exception(exc: Exception) -> str:
    message = str(exc).strip()
    if message:
        return message
    return repr(exc)


if __name__ == "__main__":
    raise SystemExit(main())
