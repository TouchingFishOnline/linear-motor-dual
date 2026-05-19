# -*- coding: utf-8 -*-
"""Trace TwinCAT homing-related ADS symbols over time.

This tool is read-only by default. It samples the PLC supervisor contract and
writes both JSONL and CSV files so a homing attempt can be reviewed after a
machine test.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Sequence
from urllib import request as url_request

import config


TraceSymbol = tuple[str, str] | tuple[str, str, str]


CONTROL_SYMBOLS: list[TraceSymbol] = [
    ("GVL_Control.g_bReqSystemEnable", "bool"),
    ("GVL_Control.g_bReqFaultReset", "bool"),
    ("GVL_Control.g_bReqStop", "bool"),
    ("GVL_Control.g_bReqHome", "bool"),
    ("GVL_Control.g_bReqMotionEnable", "bool"),
    ("GVL_Control.g_bReqJogPositive", "bool"),
    ("GVL_Control.g_bReqJogNegative", "bool"),
    ("GVL_Control.g_bReqMoveAbs", "bool"),
    ("GVL_Control.g_rTargetPosition", "lreal"),
    ("GVL_Control.g_rMoveVelocity", "lreal"),
    ("GVL_Control.g_rAcceleration", "lreal"),
    ("GVL_Control.g_rDeceleration", "lreal"),
    ("GVL_Control.g_rJogVelocity", "lreal"),
    ("GVL_Control.g_rStopDeceleration", "lreal"),
    ("GVL_Control.g_rHomeAdoptPosition", "lreal"),
]


STATUS_SYMBOLS: list[TraceSymbol] = [
    ("GVL_PdoOut.g_wControlword", "uint", "g_wHomeControlwordRaw"),
    ("GVL_PdoOut.g_nModeOfOperation", "sint", "g_nHomeModeCommandRaw"),
    ("GVL_PdoOut.g_diTargetPosition", "dint", "g_diHomeTargetPositionRaw"),
    ("GVL_PdoOut.g_diTargetVelocity", "dint", "g_diHomeTargetVelocityRaw"),
    ("GVL_PdoIn.g_dwDigitalInputs", "udint", "g_dwHomeDigitalInputsRaw"),
    ("GVL_PdoIn.g_diFollowingError", "dint", "g_diHomeFollowingErrorRaw"),
    ("GVL_Status.g_wHomeStatuswordRaw", "uint"),
    ("GVL_Status.g_wHomeErrorCode", "uint"),
    ("GVL_Status.g_nHomeModeDisplay", "sint"),
    ("GVL_Status.g_diHomePositionActual", "dint"),
    ("GVL_Status.g_diHomeVelocityActual", "dint"),
    ("GVL_Status.g_bReadyToSwitchOn", "bool"),
    ("GVL_Status.g_bSwitchedOn", "bool"),
    ("GVL_Status.g_bOperationEnabled", "bool"),
    ("GVL_Status.g_bFault", "bool"),
    ("GVL_Status.g_bVoltageEnabled", "bool"),
    ("GVL_Status.g_bWarning", "bool"),
    ("GVL_Status.g_bRemote", "bool"),
    ("GVL_Status.g_bHomeTargetReached", "bool"),
    ("GVL_Status.g_bHomeAttained", "bool"),
    ("GVL_Status.g_bHomingError", "bool"),
    ("GVL_Status.g_bHomeFinishedRaw", "bool"),
    ("GVL_Status.g_bHomeFinished", "bool"),
    ("GVL_Status.g_bInputBit2", "bool"),
    ("GVL_Status.g_sStatus", "string100"),
    ("GVL_Status.g_bPermitHomeDriveEnable", "bool"),
    ("GVL_Status.g_bPermitMotionDriveEnable", "bool"),
    ("GVL_Status.g_bInterlockFault", "bool"),
    ("GVL_Status.g_bHomeDoneLatched", "bool"),
    ("GVL_Status.g_bMotionPositionAdopted", "bool"),
    ("GVL_Status.g_bMotionDriveReady", "bool"),
    ("GVL_Status.g_bMotionBusy", "bool"),
    ("GVL_Status.g_bMotionError", "bool"),
    ("GVL_Status.g_nMotionErrorID", "udint"),
    ("GVL_Status.g_rMotionActualPosition", "lreal"),
    ("GVL_Status.g_rMotionActualVelocity", "lreal"),
    ("GVL_Status.g_sSupervisorState", "string80"),
    ("GVL_Status.g_sMotionStatus", "string80"),
]


CSV_FIELDS = [
    "sample",
    "timestamp_utc",
    "elapsed_ms",
    "read_ok",
    "read_error_count",
    "req_system_enable",
    "req_stop",
    "req_home",
    "req_motion_enable",
    "home_status",
    "supervisor_state",
    "motion_status",
    "home_controlword_raw",
    "home_mode_command_raw",
    "home_target_position_raw",
    "home_target_velocity_raw",
    "home_statusword_raw",
    "home_error_code",
    "home_mode_display",
    "home_position_actual_raw",
    "home_velocity_actual_raw",
    "home_following_error_raw",
    "home_digital_inputs_raw",
    "home_input_bit2",
    "home_target_reached",
    "home_attained",
    "homing_error",
    "home_finished_raw",
    "home_finished",
    "home_done_latched",
    "home_drive_operation_enabled",
    "permit_home_drive_enable",
    "permit_motion_drive_enable",
    "motion_position_adopted",
    "motion_drive_ready",
    "motion_busy",
    "motion_error",
    "motion_error_id",
    "motion_actual_position",
    "motion_actual_velocity",
    "home_phase",
    "motion_busy_interpretation",
]


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Trace homing-related TwinCAT ADS symbols over time.")
    parser.add_argument("--ams-netid", default=os.getenv("LINEAR_AXIS_AMS_NETID", config.PLC_AMS_NETID))
    parser.add_argument("--target-ip", default=os.getenv("LINEAR_AXIS_TARGET_IP", config.PLC_TARGET_IP) or None)
    parser.add_argument("--port", type=int, default=int(os.getenv("LINEAR_AXIS_AMS_PORT", str(config.PLC_PORT))))
    parser.add_argument("--duration-s", type=float, default=30.0)
    parser.add_argument("--interval-s", type=float, default=0.05)
    parser.add_argument("--timeout-ms", type=int, default=1000)
    parser.add_argument("--out-dir", default=str(config.ARTIFACT_ROOT / "homing_trace"))
    parser.add_argument("--prefix", default="homing_trace")
    parser.add_argument("--print-all", action="store_true", help="Print every sample instead of only changes.")
    parser.add_argument(
        "--trigger-provider-home",
        default=None,
        metavar="API_BASE_URL",
        help="Optionally POST /api/v1/home after --trigger-delay-s. This is not read-only.",
    )
    parser.add_argument("--trigger-delay-s", type=float, default=2.0)
    args = parser.parse_args(argv)

    if args.duration_s <= 0:
        parser.error("--duration-s must be positive")
    if args.interval_s <= 0:
        parser.error("--interval-s must be positive")

    import pyads

    if hasattr(pyads, "set_timeout"):
        pyads.set_timeout(args.timeout_ms)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    jsonl_path = out_dir / f"{args.prefix}_{stamp}.jsonl"
    csv_path = out_dir / f"{args.prefix}_{stamp}.csv"

    plc = pyads.Connection(args.ams_netid, args.port, args.target_ip) if args.target_ip else pyads.Connection(args.ams_netid, args.port)
    triggered = False
    previous_summary: Optional[dict[str, Any]] = None
    sample_count = 0

    try:
        plc.open()
        print(f"Connected ADS target ams_netid={args.ams_netid} target_ip={args.target_ip} port={args.port}")
        print(f"Writing JSONL: {jsonl_path}")
        print(f"Writing CSV:   {csv_path}")
        if args.trigger_provider_home:
            print(f"Will POST provider home after {args.trigger_delay_s:.3f}s: {args.trigger_provider_home.rstrip('/')}/api/v1/home")

        started = time.perf_counter()
        deadline = started + args.duration_s
        with jsonl_path.open("w", encoding="utf-8", newline="") as jsonl_file, csv_path.open(
            "w", encoding="utf-8", newline=""
        ) as csv_file:
            writer = csv.DictWriter(csv_file, fieldnames=CSV_FIELDS)
            writer.writeheader()
            next_sample = started
            while time.perf_counter() < deadline:
                now = time.perf_counter()
                if args.trigger_provider_home and not triggered and now - started >= args.trigger_delay_s:
                    _start_provider_home_trigger(args.trigger_provider_home)
                    triggered = True

                sample = collect_sample(plc, pyads, sample_count, started)
                sample["trigger_provider_home_sent"] = triggered
                jsonl_file.write(json.dumps(sample, ensure_ascii=False, sort_keys=True) + "\n")
                writer.writerow(_csv_row(sample))
                jsonl_file.flush()
                csv_file.flush()

                summary = _summary_for_change_detection(sample)
                if args.print_all or summary != previous_summary:
                    print(_format_sample_line(sample))
                    previous_summary = summary

                sample_count += 1
                next_sample += args.interval_s
                sleep_s = max(0.0, next_sample - time.perf_counter())
                time.sleep(sleep_s)
    finally:
        try:
            plc.close()
        except Exception:
            pass

    print(f"Captured {sample_count} samples.")
    return 0


def collect_sample(plc: Any, pyads: Any, sample_index: int, started: float) -> dict[str, Any]:
    control, control_errors = _read_symbols(plc, pyads, CONTROL_SYMBOLS)
    status, status_errors = _read_symbols(plc, pyads, STATUS_SYMBOLS)
    derived = _derive(control, status)
    errors = control_errors + status_errors
    return {
        "sample": sample_index,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "elapsed_ms": int((time.perf_counter() - started) * 1000),
        "read_ok": not errors,
        "read_errors": errors,
        "control": control,
        "status": status,
        "derived": derived,
    }


def _read_symbols(plc: Any, pyads: Any, symbols: list[TraceSymbol]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    values: dict[str, Any] = {}
    errors: list[dict[str, Any]] = []
    for entry in symbols:
        symbol, type_name = entry[0], entry[1]
        key = entry[2] if len(entry) == 3 else symbol.split(".", 1)[1]
        try:
            value = plc.read_by_name(symbol, _plc_type(pyads, type_name))
            values[key] = _decode_tc_string(value) if type_name.startswith("string") else value
        except Exception as exc:
            values[key] = None
            errors.append({"symbol": symbol, "type": type_name, "error": str(exc), "repr": repr(exc)})
    return values, errors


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
        return _raw_string_type(pyads, 80)
    if type_name == "string100":
        return _raw_string_type(pyads, 100)
    raise ValueError(f"Unsupported PLC type: {type_name}")


def _raw_string_type(pyads: Any, max_chars: int) -> Any:
    array_type = getattr(pyads, "PLCTYPE_ARR_USINT", None)
    if callable(array_type):
        return array_type(max_chars + 1)
    from pyads import constants as plc_constants

    return plc_constants.PLCTYPE_ARR_USINT(max_chars + 1)


def _decode_tc_string(value: Any) -> str:
    raw_bytes = bytes(value)
    return raw_bytes.split(b"\x00", 1)[0].decode("windows-1252", errors="replace")


def _derive(control: dict[str, Any], status: dict[str, Any]) -> dict[str, Any]:
    velocity = _abs_float(status.get("g_rMotionActualVelocity"))
    req_home = bool(control.get("g_bReqHome"))
    permit_home = bool(status.get("g_bPermitHomeDriveEnable"))
    op_enabled = bool(status.get("g_bOperationEnabled"))
    home_status = str(status.get("g_sStatus") or "")
    supervisor_state = str(status.get("g_sSupervisorState") or "")
    motion_status = str(status.get("g_sMotionStatus") or "")
    home_bits = {
        "target_reached": bool(status.get("g_bHomeTargetReached")),
        "attained": bool(status.get("g_bHomeAttained")),
        "homing_error": bool(status.get("g_bHomingError")),
        "finished_raw": bool(status.get("g_bHomeFinishedRaw")),
        "finished": bool(status.get("g_bHomeFinished")),
        "done_latched": bool(status.get("g_bHomeDoneLatched")),
    }
    return {
        "home_bits_combo": (
            f"TR={int(home_bits['target_reached'])} "
            f"HA={int(home_bits['attained'])} "
            f"HE={int(home_bits['homing_error'])} "
            f"HFraw={int(home_bits['finished_raw'])} "
            f"HF={int(home_bits['finished'])} "
            f"Latch={int(home_bits['done_latched'])}"
        ),
        "home_allowed_for_motion": home_bits["done_latched"],
        "home_phase": _derive_home_phase(req_home, permit_home, op_enabled, home_status, supervisor_state, home_bits),
        "motion_busy_interpretation": _interpret_motion_busy(status, velocity, motion_status),
    }


def _derive_home_phase(
    req_home: bool,
    permit_home: bool,
    op_enabled: bool,
    home_status: str,
    supervisor_state: str,
    home_bits: dict[str, bool],
) -> str:
    if home_bits["done_latched"]:
        return "HOME_DONE_LATCHED"
    if home_bits["homing_error"]:
        return "HOME_ERROR"
    if home_status == "HOME_START":
        return "HOME_COMMAND_ACTIVE"
    if supervisor_state == "HOMING_WITH_HOME_DRIVE":
        if permit_home and op_enabled and not req_home and not home_bits["finished"]:
            return "REQ_HOME_DROPPED_BEFORE_HOME_START"
        if permit_home and op_enabled and req_home:
            return "READY_TO_LATCH_HOME_COMMAND"
        if permit_home:
            return "HOME_DRIVE_ENABLING"
        return "HOMING_STATE_WITHOUT_HOME_PERMIT"
    if req_home:
        return "REQ_HOME_WAITING_FOR_SUPERVISOR"
    return "HOME_IDLE_OR_DISABLED"


def _interpret_motion_busy(status: dict[str, Any], velocity: float, motion_status: str) -> str:
    if not bool(status.get("g_bMotionBusy")):
        return "NOT_BUSY"
    if motion_status in {"MOTION_MOVE_ABS", "MOTION_JOG", "MOTION_ADOPT_ZERO"}:
        return "ACTIVE_MOTION_OR_SET_POSITION"
    if (
        not bool(status.get("g_bMotionDriveReady"))
        and not bool(status.get("g_bPermitMotionDriveEnable"))
        and velocity <= 0.01
    ):
        return "LIKELY_STOP_BUSY_WHILE_MOTION_DISABLED"
    if velocity > 0.01:
        return "BUSY_WITH_NONZERO_VELOCITY"
    return "BUSY_OTHER"


def _start_provider_home_trigger(api_base_url: str) -> None:
    thread = threading.Thread(target=_trigger_provider_home, args=(api_base_url,), daemon=True)
    thread.start()


def _trigger_provider_home(api_base_url: str) -> None:
    url = api_base_url.rstrip("/") + "/api/v1/home"
    body = json.dumps({"request_id": f"REQ-HOMING-TRACE-{int(time.time())}"}).encode("utf-8")
    req = url_request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with url_request.urlopen(req, timeout=120.0) as response:
            response.read()
    except Exception as exc:
        print(f"Provider home trigger returned error: {exc}")


def _abs_float(value: Any) -> float:
    try:
        return abs(float(value or 0.0))
    except (TypeError, ValueError):
        return 0.0


def _csv_row(sample: dict[str, Any]) -> dict[str, Any]:
    control = sample["control"]
    status = sample["status"]
    derived = sample["derived"]
    return {
        "sample": sample["sample"],
        "timestamp_utc": sample["timestamp_utc"],
        "elapsed_ms": sample["elapsed_ms"],
        "read_ok": sample["read_ok"],
        "read_error_count": len(sample["read_errors"]),
        "req_system_enable": control.get("g_bReqSystemEnable"),
        "req_stop": control.get("g_bReqStop"),
        "req_home": control.get("g_bReqHome"),
        "req_motion_enable": control.get("g_bReqMotionEnable"),
        "home_status": status.get("g_sStatus"),
        "supervisor_state": status.get("g_sSupervisorState"),
        "motion_status": status.get("g_sMotionStatus"),
        "home_controlword_raw": status.get("g_wHomeControlwordRaw"),
        "home_mode_command_raw": status.get("g_nHomeModeCommandRaw"),
        "home_target_position_raw": status.get("g_diHomeTargetPositionRaw"),
        "home_target_velocity_raw": status.get("g_diHomeTargetVelocityRaw"),
        "home_statusword_raw": status.get("g_wHomeStatuswordRaw"),
        "home_error_code": status.get("g_wHomeErrorCode"),
        "home_mode_display": status.get("g_nHomeModeDisplay"),
        "home_position_actual_raw": status.get("g_diHomePositionActual"),
        "home_velocity_actual_raw": status.get("g_diHomeVelocityActual"),
        "home_following_error_raw": status.get("g_diHomeFollowingErrorRaw"),
        "home_digital_inputs_raw": status.get("g_dwHomeDigitalInputsRaw"),
        "home_input_bit2": status.get("g_bInputBit2"),
        "home_target_reached": status.get("g_bHomeTargetReached"),
        "home_attained": status.get("g_bHomeAttained"),
        "homing_error": status.get("g_bHomingError"),
        "home_finished_raw": status.get("g_bHomeFinishedRaw"),
        "home_finished": status.get("g_bHomeFinished"),
        "home_done_latched": status.get("g_bHomeDoneLatched"),
        "home_drive_operation_enabled": status.get("g_bOperationEnabled"),
        "permit_home_drive_enable": status.get("g_bPermitHomeDriveEnable"),
        "permit_motion_drive_enable": status.get("g_bPermitMotionDriveEnable"),
        "motion_position_adopted": status.get("g_bMotionPositionAdopted"),
        "motion_drive_ready": status.get("g_bMotionDriveReady"),
        "motion_busy": status.get("g_bMotionBusy"),
        "motion_error": status.get("g_bMotionError"),
        "motion_error_id": status.get("g_nMotionErrorID"),
        "motion_actual_position": status.get("g_rMotionActualPosition"),
        "motion_actual_velocity": status.get("g_rMotionActualVelocity"),
        "home_phase": derived.get("home_phase"),
        "motion_busy_interpretation": derived.get("motion_busy_interpretation"),
    }


def _summary_for_change_detection(sample: dict[str, Any]) -> dict[str, Any]:
    row = _csv_row(sample)
    return {
        key: row[key]
        for key in (
            "read_ok",
            "req_stop",
            "req_home",
            "req_motion_enable",
            "home_status",
            "supervisor_state",
            "motion_status",
            "home_controlword_raw",
            "home_mode_command_raw",
            "home_mode_display",
            "home_digital_inputs_raw",
            "home_target_reached",
            "home_attained",
            "homing_error",
            "home_finished_raw",
            "home_finished",
            "home_done_latched",
            "home_drive_operation_enabled",
            "permit_home_drive_enable",
            "motion_busy",
            "home_phase",
            "motion_busy_interpretation",
        )
    }


def _format_sample_line(sample: dict[str, Any]) -> str:
    row = _csv_row(sample)
    return (
        f"t={row['elapsed_ms']:>6}ms "
        f"ReqHome={int(bool(row['req_home']))} "
        f"Op={int(bool(row['home_drive_operation_enabled']))} "
        f"PermitHome={int(bool(row['permit_home_drive_enable']))} "
        f"Sup={row['supervisor_state']} "
        f"Home={row['home_status']} "
        f"CW={row['home_controlword_raw']} "
        f"ModeCmd={row['home_mode_command_raw']} "
        f"ModeDisp={row['home_mode_display']} "
        f"60FD={row['home_digital_inputs_raw']} "
        f"Bits[{sample['derived']['home_bits_combo']}] "
        f"Busy={int(bool(row['motion_busy']))}:{row['motion_busy_interpretation']} "
        f"Pos={row['motion_actual_position']} "
        f"Phase={row['home_phase']}"
    )


if __name__ == "__main__":
    raise SystemExit(main())
