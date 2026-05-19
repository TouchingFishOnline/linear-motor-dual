# -*- coding: utf-8 -*-
"""Read-only probe for the exact ADS symbols used by the live provider."""

from __future__ import annotations

import argparse
import json
import os
import time
from typing import Any, Optional, Sequence

import config
from twincat_supervisor_controller import TwinCatSupervisorController


def collect_contract_probe(
    *,
    ams_netid: str,
    ads_port: int,
    target_ip: Optional[str] = None,
) -> dict[str, Any]:
    import pyads

    plc = pyads.Connection(ams_netid, ads_port, target_ip) if target_ip else pyads.Connection(ams_netid, ads_port)
    opened = False
    started = time.perf_counter()
    report: dict[str, Any] = {
        "target": {"ams_netid": ams_netid, "target_ip": target_ip, "ads_port": ads_port},
        "read_only": True,
        "state": None,
        "symbols": [],
        "ok": False,
        "elapsed_ms": 0,
    }
    try:
        plc.open()
        opened = True
        report["state"] = repr(plc.read_state())
        report["symbols"] = _probe_symbols(plc, pyads)
        report["ok"] = all(item["ok"] for item in report["symbols"])
    except Exception as exc:
        report["error"] = _exception_payload(exc)
    finally:
        report["elapsed_ms"] = int((time.perf_counter() - started) * 1000)
        if opened:
            try:
                plc.close()
            except Exception:
                pass
    report["summary"] = _summary(report)
    return report


def render_text_report(report: dict[str, Any]) -> str:
    lines = [
        "ADS Provider Contract Probe (READ-ONLY)",
        f"Target: {report['target']}",
        f"State: {report.get('state')}",
        f"Overall: {'PASS' if report.get('ok') else 'WARN'}",
        "",
    ]
    for item in report.get("symbols", []):
        status = "PASS" if item["ok"] else "FAIL"
        detail = item.get("value_repr", item.get("error", ""))
        lines.append(f"[{status}] {item['symbol']} as {item['type_name']}: {detail}")
    if report.get("error"):
        lines.extend(["", f"Probe error: {report['error']}"])
    lines.extend(["", "Summary"])
    for item in report.get("summary", []):
        lines.append(f"  - {item}")
    return "\n".join(lines).rstrip() + "\n"


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only probe for live provider ADS symbol contract.")
    parser.add_argument("--ams-netid", default=os.getenv("LINEAR_AXIS_AMS_NETID", config.PLC_AMS_NETID))
    parser.add_argument("--target-ip", default=os.getenv("LINEAR_AXIS_TARGET_IP", config.PLC_TARGET_IP) or None)
    parser.add_argument("--port", type=int, default=int(os.getenv("LINEAR_AXIS_AMS_PORT", str(config.PLC_PORT))))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    report = collect_contract_probe(ams_netid=args.ams_netid, ads_port=args.port, target_ip=args.target_ip)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_text_report(report), end="")
    return 0 if report.get("ok") else 1


def _probe_symbols(plc: Any, pyads: Any) -> list[dict[str, Any]]:
    probes: list[tuple[str, str, Any]] = []
    for var_name, type_name in TwinCatSupervisorController.STATUS_TYPES.items():
        probes.append((f"GVL_Status.{var_name}", type_name, _plc_type(pyads, type_name)))
    for var_name in TwinCatSupervisorController.CONTROL_LREAL_VARS:
        probes.append((f"GVL_Control.{var_name}", "lreal", pyads.PLCTYPE_LREAL))
    for var_name in TwinCatSupervisorController.CONTROL_BOOL_VARS:
        probes.append((f"GVL_Control.{var_name}", "bool", pyads.PLCTYPE_BOOL))

    results: list[dict[str, Any]] = []
    for symbol, type_name, plc_type in probes:
        try:
            value = plc.read_by_name(symbol, plc_type)
            results.append({"symbol": symbol, "type_name": type_name, "ok": True, "value_repr": repr(value)})
        except Exception as exc:
            results.append({"symbol": symbol, "type_name": type_name, "ok": False, "error": _exception_payload(exc)})
    return results


def _plc_type(pyads: Any, type_name: str) -> Any:
    if type_name == "bool":
        return pyads.PLCTYPE_BOOL
    if type_name == "lreal":
        return pyads.PLCTYPE_LREAL
    if type_name == "udint":
        return pyads.PLCTYPE_UDINT
    if type_name == "uint":
        return pyads.PLCTYPE_UINT
    if type_name == "dint":
        return pyads.PLCTYPE_DINT
    if type_name == "sint":
        return pyads.PLCTYPE_SINT
    if type_name == "string80":
        return pyads.PLCTYPE_STRING(80)
    if type_name == "string100":
        return pyads.PLCTYPE_STRING(100)
    raise ValueError(f"Unsupported type: {type_name}")


def _exception_payload(exc: Exception) -> dict[str, Any]:
    payload: dict[str, Any] = {"message": str(exc), "repr": repr(exc)}
    err_code = getattr(exc, "err_code", None)
    if err_code is not None:
        payload["error_code"] = err_code
    return payload


def _summary(report: dict[str, Any]) -> list[str]:
    if report.get("error"):
        return ["ADS connection/read_state failed before provider contract symbols were checked."]
    failed = [item for item in report.get("symbols", []) if not item.get("ok")]
    if not failed:
        return ["All provider contract symbols were readable with the configured pyads types."]
    return [f"{len(failed)} provider contract symbols failed. First failure: {failed[0]['symbol']}"]


if __name__ == "__main__":
    raise SystemExit(main())
