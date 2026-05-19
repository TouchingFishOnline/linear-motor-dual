# -*- coding: utf-8 -*-
"""CLI diagnostics for ADS and provider deployment readiness."""

from __future__ import annotations

import importlib.util
import json
import os
import platform
import socket
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence
from urllib import request as url_request

import config


class CheckStatus(str, Enum):
    PASS = "pass"
    WARN = "warn"
    FAIL = "fail"
    SKIP = "skip"


@dataclass
class DoctorCheck:
    id: str
    label: str
    status: CheckStatus
    message: str
    details: dict[str, Any] = field(default_factory=dict)
    remediation: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.status = CheckStatus(self.status)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "status": self.status.value,
            "message": self.message,
            "details": self.details,
            "remediation": self.remediation,
        }


@dataclass
class DoctorReport:
    overall_status: CheckStatus
    checks: list[DoctorCheck] = field(default_factory=list)
    generated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def __post_init__(self) -> None:
        self.overall_status = CheckStatus(self.overall_status)

    def to_dict(self) -> dict[str, Any]:
        return {
            "generated_at": self.generated_at,
            "overall_status": self.overall_status.value,
            "checks": [check.to_dict() for check in self.checks],
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)


TcpProbe = Callable[[str, int, float], tuple[bool, str]]
CommandRunner = Callable[[Sequence[str], float], tuple[int, str, str]]
UrlFetcher = Callable[[str, float], tuple[bool, int, str]]


def run_doctor(
    *,
    ads_probe: bool = False,
    api_url: str = "http://127.0.0.1:8000",
    timeout_s: float = 1.0,
    tcp_probe: TcpProbe = None,
    command_runner: CommandRunner = None,
    url_fetcher: UrlFetcher = None,
    environ: Optional[Mapping[str, str]] = None,
    ams_netid: Optional[str] = None,
    target_ip: Optional[str] = None,
    ads_port: Optional[int] = None,
) -> DoctorReport:
    """Collect local diagnostics without requiring a working ADS route by default."""

    env = environ or os.environ
    resolved_ams_netid = ams_netid or env.get("LINEAR_AXIS_AMS_NETID", config.PLC_AMS_NETID)
    configured_target_ip = target_ip if target_ip is not None else env.get("LINEAR_AXIS_TARGET_IP", config.PLC_TARGET_IP)
    configured_target_ip = configured_target_ip or None
    raw_ads_port = str(ads_port) if ads_port is not None else env.get("LINEAR_AXIS_AMS_PORT", str(config.PLC_PORT))
    resolved_ads_port = _parse_ads_port(raw_ads_port)
    mode = env.get("LINEAR_AXIS_MODE", config.DEFAULT_PROVIDER_MODE)
    tcp_probe = tcp_probe or _default_tcp_probe
    command_runner = command_runner or _default_command_runner
    url_fetcher = url_fetcher or _default_url_fetcher

    checks: list[DoctorCheck] = []
    checks.append(_check_python_version())
    checks.extend(_check_dependencies())
    checks.append(_check_project_files())
    checks.append(_check_provider_mode(mode))
    ams_check, inferred_target_ip = _check_ams_netid(resolved_ams_netid)
    resolved_target_ip = configured_target_ip or inferred_target_ip
    checks.append(ams_check)
    checks.append(_check_ads_port(raw_ads_port, resolved_ads_port))
    checks.append(_check_target_ip(resolved_target_ip, resolved_ams_netid, configured_target_ip, inferred_target_ip))
    checks.append(_check_tcp_port(resolved_target_ip, 48898, "network.ads_tcp_48898", "ADS TCP 48898", timeout_s, tcp_probe))
    checks.append(
        _check_tcp_port(
            resolved_target_ip,
            8016,
            "network.secure_ads_tcp_8016",
            "Secure ADS TCP 8016",
            timeout_s,
            tcp_probe,
            optional=True,
        )
    )
    checks.append(_check_local_firewall(command_runner, timeout_s))
    checks.append(_check_api_endpoint(api_url.rstrip("/") + "/api/v1/health", "api.health", "API health", timeout_s, url_fetcher))
    checks.append(_check_api_endpoint(api_url.rstrip("/") + "/ui", "api.ui", "Web UI", timeout_s, url_fetcher, optional=True))
    checks.append(
        _check_api_endpoint(
            api_url.rstrip("/") + "/ui-bilingual",
            "api.ui_bilingual",
            "Bilingual Web UI",
            timeout_s,
            url_fetcher,
            optional=True,
        )
    )
    checks.append(_check_ads_probe(ads_probe, resolved_ams_netid, resolved_ads_port, configured_target_ip))
    checks.append(_check_remote_watchdog_design())

    return DoctorReport(overall_status=_overall_status(checks), checks=checks)


def render_text_report(report: DoctorReport) -> str:
    lines = [
        "Linear Motor Provider Doctor",
        f"Generated: {report.generated_at}",
        f"Overall: {report.overall_status.value.upper()}",
        "",
    ]
    for check in report.checks:
        lines.append(f"[{check.status.value.upper()}] {check.label}: {check.message}")
        for key, value in sorted(check.details.items()):
            lines.append(f"  {key}: {value}")
        for action in check.remediation:
            lines.append(f"  action: {action}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _overall_status(checks: Sequence[DoctorCheck]) -> CheckStatus:
    if any(check.status == CheckStatus.FAIL for check in checks):
        return CheckStatus.FAIL
    if any(check.status == CheckStatus.WARN for check in checks):
        return CheckStatus.WARN
    return CheckStatus.PASS


def _check_python_version() -> DoctorCheck:
    version = sys.version_info
    status = CheckStatus.PASS if version >= (3, 10) else CheckStatus.FAIL
    return DoctorCheck(
        id="python.version",
        label="Python",
        status=status,
        message=f"Python {version.major}.{version.minor}.{version.micro} is {'supported' if status == CheckStatus.PASS else 'too old'}.",
        details={"executable": sys.executable, "platform": platform.platform()},
        remediation=["Use Python 3.10 or newer."] if status == CheckStatus.FAIL else [],
    )


def _check_dependencies() -> list[DoctorCheck]:
    checks: list[DoctorCheck] = []
    for module_name in ("pyads", "fastapi", "uvicorn", "pydantic"):
        available = importlib.util.find_spec(module_name) is not None
        checks.append(
            DoctorCheck(
                id=f"dependency.{module_name}",
                label=f"Python dependency: {module_name}",
                status=CheckStatus.PASS if available else CheckStatus.FAIL,
                message=f"{module_name} is {'importable' if available else 'missing'}.",
                remediation=["Run: pip install -r requirements.txt"] if not available else [],
            )
        )
    return checks


def _check_project_files() -> DoctorCheck:
    expected = [
        "api_server.py",
        "axis_provider.py",
        "twincat_supervisor_controller.py",
        "web_ui/index.html",
        "web_ui_bilingual/index.html",
    ]
    root = Path(__file__).resolve().parent
    missing = [path for path in expected if not (root / path).exists()]
    return DoctorCheck(
        id="project.files",
        label="Project files",
        status=CheckStatus.FAIL if missing else CheckStatus.PASS,
        message="Required provider files are present." if not missing else "Required provider files are missing.",
        details={"missing": missing},
    )


def _check_provider_mode(mode: str) -> DoctorCheck:
    valid = mode in {"live", "sim"}
    return DoctorCheck(
        id="config.provider_mode",
        label="Provider mode",
        status=CheckStatus.PASS if valid else CheckStatus.FAIL,
        message=f"LINEAR_AXIS_MODE={mode!r}.",
        remediation=["Set LINEAR_AXIS_MODE to 'live' or 'sim'."] if not valid else [],
    )


def _check_ams_netid(ams_netid: str) -> tuple[DoctorCheck, Optional[str]]:
    parts = ams_netid.split(".")
    parsed: list[int] = []
    valid = len(parts) == 6
    if valid:
        try:
            parsed = [int(part) for part in parts]
            valid = all(0 <= part <= 255 for part in parsed)
        except ValueError:
            valid = False
    target_ip = ".".join(str(part) for part in parsed[:4]) if valid else None
    return (
        DoctorCheck(
            id="config.ams_netid",
            label="PLC AMS NetId",
            status=CheckStatus.PASS if valid else CheckStatus.FAIL,
            message=f"PLC AMS NetId is {ams_netid!r}.",
            details={"target_ip": target_ip or ""},
            remediation=["Use a six-octet AMS NetId, for example 192.168.31.18.1.1."] if not valid else [],
        ),
        target_ip,
    )


def _parse_ads_port(raw_port: str) -> Optional[int]:
    try:
        return int(raw_port)
    except (TypeError, ValueError):
        return None


def _check_ads_port(raw_port: str, port: Optional[int]) -> DoctorCheck:
    if port is None:
        return DoctorCheck(
            id="config.ads_port",
            label="PLC ADS port",
            status=CheckStatus.FAIL,
            message=f"PLC ADS port is not an integer: {raw_port!r}.",
            remediation=["Set LINEAR_AXIS_AMS_PORT to an integer, normally 851."],
        )
    valid = 1 <= port <= 65535
    status = CheckStatus.PASS if valid else CheckStatus.FAIL
    remediation = ["Use the PLC runtime ADS port, normally 851 for TwinCAT 3 PLC runtime 1."] if not valid else []
    if valid and port != 851:
        status = CheckStatus.WARN
        remediation = ["Confirm this PLC runtime really uses a non-default ADS port."]
    return DoctorCheck(
        id="config.ads_port",
        label="PLC ADS port",
        status=status,
        message=f"PLC ADS port is {port}.",
        remediation=remediation,
    )


def _check_target_ip(
    target_ip: Optional[str],
    ams_netid: str,
    configured_target_ip: Optional[str] = None,
    inferred_target_ip: Optional[str] = None,
) -> DoctorCheck:
    if not target_ip:
        return DoctorCheck(
            id="network.target_ip",
            label="Target IP",
            status=CheckStatus.SKIP,
            message="Target IP cannot be inferred because AMS NetId is invalid.",
        )
    source = "configured" if configured_target_ip else "inferred_from_ams_netid"
    remediation = []
    if not configured_target_ip:
        remediation.append(
            "Set LINEAR_AXIS_TARGET_IP when the PLC AMS NetId first four octets are not the PLC IP address."
        )
    return DoctorCheck(
        id="network.target_ip",
        label="Target IP",
        status=CheckStatus.PASS,
        message=(
            f"Using configured target IP {target_ip}."
            if configured_target_ip
            else f"Inferred target IP {target_ip} from AMS NetId {ams_netid}."
        ),
        details={"target_ip": target_ip, "source": source, "inferred_target_ip": inferred_target_ip or ""},
        remediation=remediation,
    )


def _check_tcp_port(
    target_ip: Optional[str],
    port: int,
    check_id: str,
    label: str,
    timeout_s: float,
    tcp_probe: TcpProbe,
    *,
    optional: bool = False,
) -> DoctorCheck:
    if not target_ip:
        return DoctorCheck(
            id=check_id,
            label=label,
            status=CheckStatus.SKIP,
            message="Skipped because no target IP is available.",
        )
    reachable, detail = tcp_probe(target_ip, port, timeout_s)
    if reachable:
        return DoctorCheck(
            id=check_id,
            label=label,
            status=CheckStatus.PASS,
            message=f"{target_ip}:{port} is reachable.",
            details={"target_ip": target_ip, "port": port},
        )
    remediation = []
    if port == 48898:
        remediation = [
            "Verify the TwinCAT runtime PC is reachable at the inferred IP.",
            "Allow inbound TCP 48898 on the TwinCAT runtime PC firewall.",
            "Confirm the ADS route and backroute are configured.",
        ]
    elif port == 8016:
        remediation = ["If Secure ADS is required, allow inbound TCP 8016 and configure Secure ADS routes."]
    return DoctorCheck(
        id=check_id,
        label=label,
        status=CheckStatus.WARN if optional or port == 48898 else CheckStatus.FAIL,
        message=f"{target_ip}:{port} is not reachable: {detail}.",
        details={"target_ip": target_ip, "port": port, "error": detail},
        remediation=remediation,
    )


def _check_local_firewall(command_runner: CommandRunner, timeout_s: float) -> DoctorCheck:
    if platform.system().lower() != "windows":
        return DoctorCheck(
            id="firewall.local_ads_ports",
            label="Local Windows firewall",
            status=CheckStatus.SKIP,
            message="Firewall rule inspection is only implemented for Windows.",
        )
    command = [
        "netsh",
        "advfirewall",
        "firewall",
        "show",
        "rule",
        "name=all",
        "dir=in",
    ]
    code, stdout, stderr = command_runner(command, timeout_s)
    if code != 0:
        return DoctorCheck(
            id="firewall.local_ads_ports",
            label="Local Windows firewall",
            status=CheckStatus.WARN,
            message="Could not inspect local firewall rules.",
            details={"error": stderr.strip() or stdout.strip()},
            remediation=["Run PowerShell as a user allowed to inspect firewall rules."],
        )
    has_ads = "48898" in stdout or "Any" in stdout
    has_secure_ads = "8016" in stdout or "Any" in stdout
    status = CheckStatus.PASS if has_ads else CheckStatus.WARN
    remediation = [] if has_ads else ["On the TwinCAT runtime PC, allow inbound TCP 48898 for ADS."]
    if has_ads and not has_secure_ads:
        remediation.append("Secure ADS TCP 8016 is optional; open it only if Secure ADS routes are used.")
    return DoctorCheck(
        id="firewall.local_ads_ports",
        label="Local Windows firewall",
        status=status,
        message="Local inbound firewall rules were inspected.",
        details={"tcp_48898_allowed": has_ads, "tcp_8016_allowed": has_secure_ads},
        remediation=remediation,
    )


def _check_api_endpoint(
    url: str,
    check_id: str,
    label: str,
    timeout_s: float,
    url_fetcher: UrlFetcher,
    *,
    optional: bool = False,
) -> DoctorCheck:
    ok, status_code, detail = url_fetcher(url, timeout_s)
    if ok:
        return DoctorCheck(
            id=check_id,
            label=label,
            status=CheckStatus.PASS,
            message=f"{url} returned HTTP {status_code}.",
            details={"url": url, "status_code": status_code},
        )
    return DoctorCheck(
        id=check_id,
        label=label,
        status=CheckStatus.WARN if optional else CheckStatus.WARN,
        message=f"{url} is not reachable: {detail}.",
        details={"url": url, "status_code": status_code, "error": detail},
        remediation=["Start the provider API with: python api_server.py"] if not optional else [],
    )


def _check_ads_probe(
    ads_probe: bool, ams_netid: str, ads_port: Optional[int], target_ip: Optional[str] = None
) -> DoctorCheck:
    if not ads_probe:
        return DoctorCheck(
            id="ads.probe",
            label="ADS live probe",
            status=CheckStatus.SKIP,
            message="Skipped. Run doctor with --ads-probe to open ADS and read PLC state.",
            remediation=["Use --ads-probe only when the runtime PC route and firewall are expected to be ready."],
        )
    if ads_port is None:
        return DoctorCheck(
            id="ads.probe",
            label="ADS live probe",
            status=CheckStatus.SKIP,
            message="Skipped because ADS port configuration is invalid.",
        )
    try:
        import pyads

        plc = pyads.Connection(ams_netid, ads_port, target_ip) if target_ip else pyads.Connection(ams_netid, ads_port)
        plc.open()
        state = plc.read_state()
        plc.close()
    except Exception as exc:
        return DoctorCheck(
            id="ads.probe",
            label="ADS live probe",
            status=CheckStatus.WARN,
            message=f"ADS probe failed: {_format_exception(exc)}.",
            details=_exception_details(exc),
            remediation=_ads_probe_remediation(exc),
        )
    return DoctorCheck(
        id="ads.probe",
        label="ADS live probe",
        status=CheckStatus.PASS,
        message="ADS connection opened and PLC state was read.",
        details={"state": repr(state)},
    )


def _format_exception(exc: Exception) -> str:
    message = str(exc).strip()
    if message:
        return message
    return repr(exc)


def _exception_details(exc: Exception) -> dict[str, Any]:
    details: dict[str, Any] = {"exception": repr(exc)}
    err_code = getattr(exc, "err_code", None)
    if err_code is not None:
        details["error_code"] = err_code
    return details


def _ads_probe_remediation(exc: Exception) -> list[str]:
    remediation = [
        "Check ADS route and backroute on both PCs.",
        "Confirm TCP 48898 is open on the runtime PC.",
        "Confirm TwinCAT runtime is in RUN and PLC port is correct.",
    ]
    err_code = getattr(exc, "err_code", None)
    if err_code == 29:
        remediation.insert(
            0,
            "Secure ADS/TLS failed; configure a trusted Secure ADS route/certificate or use a non-secure ADS route consistently on both PCs.",
        )
    elif err_code == 30:
        remediation.insert(0, "Secure ADS denied access; verify the route credentials and trust settings on the runtime PC.")
    return remediation


def _check_remote_watchdog_design() -> DoctorCheck:
    root = Path(__file__).resolve().parent
    searched = ["config.py", "axis_provider.py", "twincat_supervisor_controller.py"]
    keywords = ("heartbeat", "watchdog", "comm_timeout", "communication_timeout")
    hits: list[str] = []
    for relative_path in searched:
        path = root / relative_path
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8", errors="ignore").lower()
        if any(keyword in text for keyword in keywords):
            hits.append(relative_path)
    if hits:
        return DoctorCheck(
            id="safety.remote_watchdog",
            label="Remote-control watchdog",
            status=CheckStatus.PASS,
            message="Provider-side heartbeat/watchdog references are present.",
            details={"files": hits},
        )
    return DoctorCheck(
        id="safety.remote_watchdog",
        label="Remote-control watchdog",
        status=CheckStatus.WARN,
        message="No provider-side heartbeat/watchdog reference was found in the Python control path.",
        remediation=[
            "Implement the final stop-on-ADS-loss behavior in PLC supervisor logic, not only in the UI/provider.",
            "Use provider-side disconnect handling as an auxiliary alarm, because a broken ADS link may not accept a stop command.",
        ],
    )


def _default_tcp_probe(host: str, port: int, timeout_s: float) -> tuple[bool, str]:
    try:
        with socket.create_connection((host, port), timeout=timeout_s):
            return True, "connected"
    except OSError as exc:
        return False, str(exc)


def _default_command_runner(command: Sequence[str], timeout_s: float) -> tuple[int, str, str]:
    try:
        completed = subprocess.run(command, capture_output=True, timeout=timeout_s, check=False)
    except Exception as exc:
        return 1, "", repr(exc)
    stdout = completed.stdout.decode("utf-8", errors="replace") if completed.stdout else ""
    stderr = completed.stderr.decode("utf-8", errors="replace") if completed.stderr else ""
    return completed.returncode, stdout, stderr


def _default_url_fetcher(url: str, timeout_s: float) -> tuple[bool, int, str]:
    try:
        with url_request.urlopen(url, timeout=timeout_s) as response:
            status_code = int(response.status)
            return 200 <= status_code < 400, status_code, "ok"
    except Exception as exc:
        return False, 0, str(exc)
