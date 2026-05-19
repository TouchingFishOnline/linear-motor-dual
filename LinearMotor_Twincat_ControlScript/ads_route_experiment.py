# -*- coding: utf-8 -*-
"""Reversible ADS network route experiment.

The script can temporarily adjust Windows IPv4 interface metrics and an
optional host route, run ADS diagnostics, and restore the original settings.
It never writes PLC symbols or TwinCAT route/certificate files.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

import config
from ads_diagnostics_explorer import collect_report, render_text_report


CommandRunner = Callable[[list[str], float], tuple[int, str, str]]
SnapshotReader = Callable[..., dict[str, Any]]
ArtifactWriter = Callable[[dict[str, Any], Path], Path]

SUSPICIOUS_INTERFACE_TOKENS = ("clash", "vpn", "wsl", "virtual", "vethernet", "vmware", "virtualbox")


def build_experiment_plan(
    *,
    initial_snapshot: dict[str, Any],
    preferred_interface: str,
    preferred_source_ip: Optional[str],
    preferred_metric: int,
    suspicious_metric: int,
    add_host_route: bool,
) -> dict[str, Any]:
    local_rows = initial_snapshot.get("local_ipv4", [])
    interfaces = _dedupe_interfaces(local_rows)
    target_ip = initial_snapshot.get("target", {}).get("ip")
    preferred = _find_preferred_interface(local_rows, preferred_interface, preferred_source_ip)
    if preferred is None:
        raise ValueError(f"Preferred interface/source IP was not found: {preferred_interface!r} {preferred_source_ip!r}")

    apply_steps: list[dict[str, Any]] = []
    restore_steps: list[dict[str, Any]] = []
    skipped_steps: list[dict[str, Any]] = []
    touched_aliases: set[str] = set()

    if not _has_restorable_metric(preferred):
        raise ValueError(f"Preferred interface is missing restorable metric state: {preferred_interface!r}")
    _append_metric_change(
        apply_steps=apply_steps,
        restore_steps=restore_steps,
        interface=preferred,
        new_metric=preferred_metric,
        reason="Prefer physical ADS control interface",
        touched_aliases=touched_aliases,
    )

    for interface in interfaces:
        alias = str(interface.get("interface_alias") or "")
        if not alias or alias in touched_aliases:
            continue
        if any(token in alias.lower() for token in SUSPICIOUS_INTERFACE_TOKENS):
            if not _has_restorable_metric(interface):
                skipped_steps.append(
                    {
                        "kind": "skip_unrestorable_metric",
                        "description": f"Skip {alias}: original InterfaceMetric/AutomaticMetric was not captured, so restore would be unsafe.",
                    }
                )
                continue
            _append_metric_change(
                apply_steps=apply_steps,
                restore_steps=restore_steps,
                interface=interface,
                new_metric=suspicious_metric,
                reason="Deprioritize virtual/VPN/proxy interface during experiment",
                touched_aliases=touched_aliases,
            )

    if add_host_route and target_ip:
        interface_index = preferred.get("interface_index")
        if interface_index is None:
            raise ValueError("Cannot add host route because preferred interface index is missing.")
        destination = f"{target_ip}/32"
        apply_steps.append(
            {
                "kind": "new_host_route",
                "description": f"Add temporary host route for {destination}",
                "command": _powershell_command(
                    f"New-NetRoute -DestinationPrefix '{destination}' -InterfaceIndex {interface_index} -NextHop '0.0.0.0' -RouteMetric 1 -ErrorAction Stop"
                ),
            }
        )
        restore_steps.insert(
            0,
            {
                "kind": "remove_host_route",
                "description": f"Remove temporary host route for {destination}",
                "command": _powershell_command(
                    f"Remove-NetRoute -DestinationPrefix '{destination}' -InterfaceIndex {interface_index} -Confirm:$false -ErrorAction SilentlyContinue"
                ),
            },
        )

    return {
        "preferred_interface": preferred_interface,
        "preferred_source_ip": preferred_source_ip,
        "preferred_metric": preferred_metric,
        "suspicious_metric": suspicious_metric,
        "add_host_route": add_host_route,
        "apply_steps": apply_steps,
        "restore_steps": restore_steps,
        "skipped_steps": skipped_steps,
    }


def run_experiment(
    *,
    ams_netid: str,
    target_ip: Optional[str],
    ads_port: int,
    preferred_interface: str,
    preferred_source_ip: Optional[str] = None,
    timeout_s: float = 1.0,
    apply: bool = False,
    add_host_route: bool = False,
    preferred_metric: int = 5,
    suspicious_metric: int = 5000,
    artifact_root: Optional[Path] = None,
    snapshot_reader: Optional[SnapshotReader] = None,
    command_runner: Optional[CommandRunner] = None,
    artifact_writer: Optional[ArtifactWriter] = None,
) -> dict[str, Any]:
    artifact_root = artifact_root or config.ARTIFACT_ROOT / "ads_route_experiments"
    snapshot_reader = snapshot_reader or _collect_snapshot
    command_runner = command_runner or _run_command
    artifact_writer = artifact_writer or _write_artifact

    report: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "read_only": not apply,
        "mode": "apply_and_restore" if apply else "dry_run",
        "status": "started",
        "target": {"ams_netid": ams_netid, "ip": target_ip, "ads_port": ads_port},
        "actions": [],
        "restore_actions": [],
    }

    initial_snapshot = snapshot_reader(ams_netid=ams_netid, target_ip=target_ip, ads_port=ads_port, timeout_s=timeout_s)
    report["initial_snapshot"] = initial_snapshot
    try:
        plan = build_experiment_plan(
            initial_snapshot=initial_snapshot,
            preferred_interface=preferred_interface,
            preferred_source_ip=preferred_source_ip,
            preferred_metric=preferred_metric,
            suspicious_metric=suspicious_metric,
            add_host_route=add_host_route,
        )
    except Exception as exc:
        report["status"] = "plan_failed"
        report["error"] = _format_exception(exc)
        report["artifact_path"] = str(artifact_writer(report, artifact_root))
        return report
    report["plan"] = plan

    if not apply:
        report["status"] = "dry_run"
        report["artifact_path"] = str(artifact_writer(report, artifact_root))
        return report

    error: Optional[BaseException] = None
    try:
        report["actions"] = _execute_steps(plan["apply_steps"], command_runner, timeout_s)
        report["experiment_snapshot"] = snapshot_reader(
            ams_netid=ams_netid,
            target_ip=target_ip,
            ads_port=ads_port,
            timeout_s=timeout_s,
        )
        report["status"] = "completed_before_restore"
    except BaseException as exc:
        error = exc
        report["error"] = _format_exception(exc)
    finally:
        try:
            report["restore_actions"] = _execute_steps(plan["restore_steps"], command_runner, timeout_s)
        except BaseException as restore_exc:
            report["restore_error"] = _format_exception(restore_exc)
        try:
            report["restore_snapshot"] = snapshot_reader(
                ams_netid=ams_netid,
                target_ip=target_ip,
                ads_port=ads_port,
                timeout_s=timeout_s,
            )
        except BaseException as restore_snapshot_exc:
            report["restore_snapshot_error"] = _format_exception(restore_snapshot_exc)

    if report.get("restore_error"):
        report["status"] = "restore_failed"
    elif error is not None:
        report["status"] = "failed_restored"
    else:
        report["status"] = "completed_restored"
    report["artifact_path"] = str(artifact_writer(report, artifact_root))
    return report


def render_experiment_report(report: dict[str, Any]) -> str:
    lines = [
        "ADS Route Experiment",
        f"Mode: {report.get('mode')}",
        f"Status: {report.get('status')}",
        f"Artifact: {report.get('artifact_path', '')}",
        "",
        "Plan",
    ]
    plan = report.get("plan", {})
    for step in plan.get("apply_steps", []):
        lines.append(f"  APPLY: {step.get('description')}")
    for step in plan.get("skipped_steps", []):
        lines.append(f"  SKIP: {step.get('description')}")
    for step in plan.get("restore_steps", []):
        lines.append(f"  RESTORE: {step.get('description')}")
    if report.get("error"):
        lines.extend(["", f"Experiment error: {report['error']}"])
    if report.get("restore_error"):
        lines.extend(["", f"Restore error: {report['restore_error']}"])
    if "initial_snapshot" in report:
        lines.extend(["", "Initial Snapshot Summary"])
        lines.append(_snapshot_summary(report["initial_snapshot"]))
    if "experiment_snapshot" in report:
        lines.extend(["", "Experiment Snapshot Summary"])
        lines.append(_snapshot_summary(report["experiment_snapshot"]))
    if "restore_snapshot" in report:
        lines.extend(["", "Restore Snapshot Summary"])
        lines.append(_snapshot_summary(report["restore_snapshot"]))
    return "\n".join(lines).rstrip() + "\n"


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Temporarily experiment with ADS route/interface metrics and restore.")
    parser.add_argument("--ams-netid", default=os.getenv("LINEAR_AXIS_AMS_NETID", config.PLC_AMS_NETID))
    parser.add_argument("--target-ip", default=os.getenv("LINEAR_AXIS_TARGET_IP", config.PLC_TARGET_IP) or None)
    parser.add_argument("--port", type=int, default=int(os.getenv("LINEAR_AXIS_AMS_PORT", str(config.PLC_PORT))))
    parser.add_argument("--preferred-interface", required=True)
    parser.add_argument("--preferred-source-ip", default=None)
    parser.add_argument("--timeout-s", type=float, default=1.0)
    parser.add_argument("--preferred-metric", type=int, default=5)
    parser.add_argument("--suspicious-metric", type=int, default=5000)
    parser.add_argument("--add-host-route", action="store_true")
    parser.add_argument("--apply", action="store_true", help="Actually apply temporary metric/route changes. Default is dry-run.")
    parser.add_argument("--json", action="store_true", help="Emit the experiment report as JSON.")
    args = parser.parse_args(argv)

    report = run_experiment(
        ams_netid=args.ams_netid,
        target_ip=args.target_ip,
        ads_port=args.port,
        preferred_interface=args.preferred_interface,
        preferred_source_ip=args.preferred_source_ip,
        timeout_s=args.timeout_s,
        apply=args.apply,
        add_host_route=args.add_host_route,
        preferred_metric=args.preferred_metric,
        suspicious_metric=args.suspicious_metric,
    )
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_experiment_report(report), end="")
    return 0 if report["status"] in {"dry_run", "completed_restored", "failed_restored"} else 2


def _append_metric_change(
    *,
    apply_steps: list[dict[str, Any]],
    restore_steps: list[dict[str, Any]],
    interface: dict[str, Any],
    new_metric: int,
    reason: str,
    touched_aliases: set[str],
) -> None:
    alias = str(interface.get("interface_alias") or "")
    if not alias:
        return
    touched_aliases.add(alias)
    apply_steps.append(
        {
            "kind": "set_metric",
            "description": f"{reason}: {alias} -> metric {new_metric}",
            "command": _powershell_command(
                f"Set-NetIPInterface -InterfaceAlias '{_escape_ps(alias)}' -AddressFamily IPv4 -AutomaticMetric Disabled -InterfaceMetric {new_metric} -ErrorAction Stop"
            ),
        }
    )
    restore_steps.insert(0, _restore_metric_step(interface))


def _restore_metric_step(interface: dict[str, Any]) -> dict[str, Any]:
    alias = str(interface.get("interface_alias") or "")
    automatic = interface.get("automatic_metric")
    original_metric = interface.get("interface_metric")
    if _is_automatic_metric_enabled(automatic):
        script = f"Set-NetIPInterface -InterfaceAlias '{_escape_ps(alias)}' -AddressFamily IPv4 -AutomaticMetric Enabled -ErrorAction Stop"
        description = f"Restore {alias} automatic metric"
    else:
        metric = int(original_metric)
        script = (
            f"Set-NetIPInterface -InterfaceAlias '{_escape_ps(alias)}' -AddressFamily IPv4 "
            f"-AutomaticMetric Disabled -InterfaceMetric {metric} -ErrorAction Stop"
        )
        description = f"Restore {alias} metric {metric}"
    return {"kind": "restore_metric", "description": description, "command": _powershell_command(script)}


def _has_restorable_metric(interface: dict[str, Any]) -> bool:
    automatic = interface.get("automatic_metric")
    if _is_automatic_metric_enabled(automatic):
        return True
    return interface.get("interface_metric") is not None


def _is_automatic_metric_enabled(value: Any) -> bool:
    if value is True:
        return True
    if value == 1:
        return True
    return str(value).lower() == "enabled"


def _execute_steps(steps: Sequence[dict[str, Any]], command_runner: CommandRunner, timeout_s: float) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for step in steps:
        code, stdout, stderr = command_runner(list(step["command"]), max(10.0, timeout_s * 5))
        result = {**step, "returncode": code, "stdout": stdout, "stderr": stderr}
        results.append(result)
        if code != 0:
            raise RuntimeError(f"{step.get('description')} failed: {stderr.strip() or stdout.strip()}")
    return results


def _collect_snapshot(*, ams_netid: str, target_ip: Optional[str], ads_port: int, timeout_s: float) -> dict[str, Any]:
    return collect_report(
        ams_netid=ams_netid,
        target_ip=target_ip,
        ads_port=ads_port,
        timeout_s=timeout_s,
        run_ads_probe=True,
    )


def _write_artifact(payload: dict[str, Any], root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = root / f"ads-route-experiment-{stamp}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _dedupe_interfaces(rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    result: list[dict[str, Any]] = []
    for row in rows:
        alias = str(row.get("interface_alias") or "")
        if not alias or alias in seen:
            continue
        seen.add(alias)
        result.append(row)
    return result


def _find_preferred_interface(
    interfaces: Sequence[dict[str, Any]], preferred_interface: str, preferred_source_ip: Optional[str]
) -> Optional[dict[str, Any]]:
    if preferred_source_ip:
        for interface in interfaces:
            alias_matches = str(interface.get("interface_alias")) == preferred_interface
            ip_matches = str(interface.get("ip_address")) == preferred_source_ip
            if alias_matches and ip_matches:
                return interface
        return None
    for interface in interfaces:
        if str(interface.get("interface_alias")) == preferred_interface:
            return interface
    return None


def _powershell_command(script: str) -> list[str]:
    return ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script]


def _run_command(command: list[str], timeout_s: float) -> tuple[int, str, str]:
    completed = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_s,
        check=False,
    )
    return completed.returncode, completed.stdout, completed.stderr


def _snapshot_summary(snapshot: dict[str, Any]) -> str:
    route = snapshot.get("route_to_target", {})
    conclusions = snapshot.get("conclusions", [])
    return "\n".join(
        [
            f"  Route interface: {route.get('interface_alias')}",
            f"  Route target: {route.get('target_ip')}",
            f"  ADS probes: {snapshot.get('ads_probes', [])}",
            "  Conclusions:",
            *[f"    - {item}" for item in conclusions],
        ]
    )


def _escape_ps(value: str) -> str:
    return value.replace("'", "''")


def _format_exception(exc: BaseException) -> str:
    message = str(exc).strip()
    if message:
        return message
    return repr(exc)


if __name__ == "__main__":
    raise SystemExit(main())
