# -*- coding: utf-8 -*-
"""TwinCAT ADS adapter for the dual-drive PLC supervisor contract."""

from __future__ import annotations

import time
from typing import Any, Dict, Optional

import config

try:
    import pyads as _pyads
    from pyads import constants as plc_t
except Exception:
    _pyads = None

    class _PlcConstantsFallback:
        @staticmethod
        def PLCTYPE_ARR_USINT(length: int):
            del length
            return tuple

    plc_t = _PlcConstantsFallback()


class _UnavailablePyadsModule:
    PLCTYPE_BOOL = object()
    PLCTYPE_DWORD = object()
    PLCTYPE_LREAL = object()
    PLCTYPE_UDINT = object()
    PLCTYPE_UINT = object()
    PLCTYPE_DINT = object()
    PLCTYPE_SINT = object()

    @staticmethod
    def PLCTYPE_STRING(max_chars: int):
        del max_chars
        return object()

    @staticmethod
    def Connection(ams_netid: str, port: int, ip_address: Optional[str] = None):
        del ams_netid, port, ip_address
        raise RuntimeError("pyads is unavailable because TcAdsDll.dll could not be loaded")


class TwinCatSupervisorController:
    """ADS transport for the PLC supervisor GVL contract."""

    CONTROL_BOOL_VARS = (
        "g_bReqSystemEnable",
        "g_bReqFaultReset",
        "g_bReqStop",
        "g_bReqHome",
        "g_bReqMotionEnable",
        "g_bReqJogPositive",
        "g_bReqJogNegative",
        "g_bReqMoveAbs",
    )

    CONTROL_LREAL_VARS = (
        "g_rTargetPosition",
        "g_rMoveVelocity",
        "g_rAcceleration",
        "g_rDeceleration",
        "g_rJogVelocity",
        "g_rStopDeceleration",
        "g_rHomeAdoptPosition",
    )

    STATUS_TYPES = {
        "g_wHomeStatuswordRaw": "uint",
        "g_wHomeErrorCode": "uint",
        "g_bReadyToSwitchOn": "bool",
        "g_bSwitchedOn": "bool",
        "g_bOperationEnabled": "bool",
        "g_bFault": "bool",
        "g_bHomeTargetReached": "bool",
        "g_bHomeAttained": "bool",
        "g_bHomingError": "bool",
        "g_bHomeFinished": "bool",
        "g_sStatus": "string100",
        "g_bPermitHomeDriveEnable": "bool",
        "g_bPermitMotionDriveEnable": "bool",
        "g_bInterlockFault": "bool",
        "g_bHomeDoneLatched": "bool",
        "g_bMotionPositionAdopted": "bool",
        "g_bMotionDriveReady": "bool",
        "g_bMotionBusy": "bool",
        "g_bMotionError": "bool",
        "g_nMotionErrorID": "udint",
        "g_rMotionActualPosition": "lreal",
        "g_rMotionActualVelocity": "lreal",
        "g_sSupervisorState": "string80",
        "g_sMotionStatus": "string80",
    }

    OPTIONAL_STATUS_TYPES = {
        "g_bPowerStatus": "bool",
        "g_bStopBusy": "bool",
        "g_bStopActive": "bool",
        "g_bMoveAbsBusy": "bool",
        "g_bMoveVelBusy": "bool",
        "g_bMoveVelActive": "bool",
        "g_bSetPositionBusy": "bool",
        "g_bAxisError": "bool",
        "g_nPowerErrorID": "udint",
        "g_nStopErrorID": "udint",
        "g_nMoveAbsErrorID": "udint",
        "g_nMoveVelErrorID": "udint",
        "g_nSetPositionErrorID": "udint",
        "g_nAxisErrorID": "udint",
        "g_nSupervisorFaultCode": "udint",
        "g_sSupervisorFaultReason": "string80",
    }

    NC_DIAGNOSTIC_SYMBOLS = {
        "state_dword": ("GVL_Axis.gAxisMotion.NcToPlc.StateDWord", "dword"),
        "axis_error_id": ("GVL_Axis.gAxisMotion.NcToPlc.ErrorCode", "udint"),
        "axis_state": ("GVL_Axis.gAxisMotion.NcToPlc.AxisState", "udint"),
        "homing_state": ("GVL_Axis.gAxisMotion.NcToPlc.HomingState", "udint"),
    }

    NC_STATE_DWORD_FLAGS = {
        "operational": 0,
        "homed": 1,
        "not_moving": 2,
        "in_position_area": 3,
        "in_target_position": 4,
        "has_job": 8,
        "positive_direction": 9,
        "negative_direction": 10,
        "homing_busy": 11,
        "constant_velocity": 12,
        "soft_limit_min_exceeded": 26,
        "soft_limit_max_exceeded": 27,
        "drive_device_error": 28,
        "motion_commands_locked": 29,
        "io_data_invalid": 30,
        "error": 31,
    }

    HOME_LATCH_TIMEOUT_S = 2.0
    MOTION_READY_TIMEOUT_S = 3.0
    MOVE_ABS_LATCH_TIMEOUT_S = 1.0
    STOP_TIMEOUT_S = 3.0
    POLL_INTERVAL_S = 0.02

    def __init__(
        self,
        ams_netid: Optional[str] = None,
        port: Optional[int] = None,
        target_ip: Optional[str] = None,
        pyads_module: Any = None,
    ) -> None:
        self.ams_netid = ams_netid or config.PLC_AMS_NETID
        self.port = port or config.PLC_PORT
        self.target_ip = target_ip if target_ip is not None else (config.PLC_TARGET_IP or None)
        self._pyads = pyads_module or _pyads or _UnavailablePyadsModule()
        self._plc: Optional[Any] = None
        self.is_connected = False
        self._last_feedback: Dict[str, Any] = self._disconnected_feedback()
        self._last_error_message = ""

    def configure(self, ams_netid: str, port: int, target_ip: Optional[str] = None) -> None:
        self.ams_netid = ams_netid
        self.port = port
        self.target_ip = target_ip or None

    def connect(self) -> bool:
        if self.is_connected and self._plc is not None:
            return True
        try:
            if self.target_ip:
                self._plc = self._pyads.Connection(self.ams_netid, self.port, self.target_ip)
            else:
                self._plc = self._pyads.Connection(self.ams_netid, self.port)
            self._plc.open()
            self.is_connected = True
            feedback = self.read_feedback()
            if not feedback.get("connected"):
                return False
            return True
        except Exception:
            self.is_connected = False
            self._plc = None
            self._last_feedback = self._disconnected_feedback()
            return False

    def disconnect(self) -> bool:
        if self._plc is not None:
            try:
                self.stop_jog()
                self._write_bool("g_bReqMoveAbs", False)
                self._write_bool("g_bReqStop", False)
                self._plc.close()
            except Exception:
                pass
        self._plc = None
        self.is_connected = False
        self._last_feedback = self._disconnected_feedback()
        return True

    def read_feedback(self) -> Dict[str, Any]:
        if not self.is_connected or self._plc is None:
            self._last_feedback = self._disconnected_feedback()
            return dict(self._last_feedback)
        try:
            status = self._read_status_values()
            position_mm = float(status["g_rMotionActualPosition"])
            motion_error = bool(status["g_bMotionError"])
            home_fault = bool(status["g_bFault"])
            homing_error = bool(status["g_bHomingError"])
            interlock_fault = bool(status["g_bInterlockFault"])
            fault_present = motion_error or home_fault or homing_error or interlock_fault
            fault_details = {
                "home_error_code": int(status["g_wHomeErrorCode"] or 0),
                "motion_error_id": int(status["g_nMotionErrorID"] or 0),
                "home_fault": home_fault,
                "homing_error": homing_error,
                "interlock_fault": interlock_fault,
            }
            nc_diagnostics = self.read_nc_diagnostics()
            if nc_diagnostics.get("available"):
                fault_details.update(
                    {
                        "axis_error_id": int(nc_diagnostics.get("axis_error_id") or 0),
                        "nc_state_dword": int(nc_diagnostics.get("state_dword") or 0),
                        "nc_axis_state": int(nc_diagnostics.get("axis_state") or 0),
                        "nc_homing_state": int(nc_diagnostics.get("homing_state") or 0),
                        "nc_state_flags": dict(nc_diagnostics.get("state_flags") or {}),
                    }
                )
            feedback = {
                "connected": True,
                "position_mm": position_mm,
                "target_position_mm": self._safe_read_lreal("g_rTargetPosition", control=True),
                "velocity_mm_s": float(status["g_rMotionActualVelocity"]),
                "drive_ready": bool(status["g_bMotionDriveReady"]),
                "moving": bool(status["g_bMotionBusy"]),
                "movement_done": not bool(status["g_bMotionBusy"]),
                "command_aborted": False,
                "controller_homed": bool(status["g_bHomeDoneLatched"]),
                "fault_present": fault_present,
                "fault_details": fault_details,
                "fault_message": self._fault_message(status, fault_present),
                "status_message": str(status["g_sSupervisorState"] or status["g_sStatus"] or ""),
                "home_status": str(status["g_sStatus"] or ""),
                "motion_status": str(status["g_sMotionStatus"] or ""),
                "supervisor_state": str(status["g_sSupervisorState"] or ""),
                "home_done_latched": bool(status["g_bHomeDoneLatched"]),
                "motion_position_adopted": bool(status["g_bMotionPositionAdopted"]),
                "permit_home_drive_enable": bool(status["g_bPermitHomeDriveEnable"]),
                "permit_motion_drive_enable": bool(status["g_bPermitMotionDriveEnable"]),
                "interlock_fault": interlock_fault,
                "motion_busy": bool(status["g_bMotionBusy"]),
                "motion_error": motion_error,
                "motion_error_id": int(status["g_nMotionErrorID"] or 0),
                "positive_limit": position_mm >= config.MAX_POSITION,
                "negative_limit": position_mm <= config.MIN_POSITION,
            }
            self._last_feedback = feedback
            return dict(feedback)
        except Exception as exc:
            self.is_connected = False
            self._last_feedback = self._disconnected_feedback()
            self._last_error_message = f"ADS read failed: {exc}"
            self._last_feedback["status_message"] = self._last_error_message
            return dict(self._last_feedback)

    def read_supervisor_diagnostics(self) -> Dict[str, Dict[str, Any]]:
        if not self.is_connected or self._plc is None:
            return {"connected": False, "control": {}, "status": {}}
        control: Dict[str, Any] = {}
        for var_name in self.CONTROL_BOOL_VARS:
            control[var_name] = self._read_bool(var_name, control=True)
        for var_name in self.CONTROL_LREAL_VARS:
            control[var_name] = self._safe_read_lreal(var_name, control=True)
        return {
            "connected": True,
            "control": control,
            "status": self._read_status_values(),
        }

    def read_nc_diagnostics(self) -> Dict[str, Any]:
        if not self.is_connected or self._plc is None:
            return {"available": False, "connected": False, "state_flags": {}}
        diagnostics: Dict[str, Any] = {"available": False, "connected": True, "state_flags": {}}
        for key, (symbol, type_name) in self.NC_DIAGNOSTIC_SYMBOLS.items():
            ok, value = self._try_read_symbol(symbol, type_name)
            if ok:
                diagnostics[key] = int(value or 0)
                diagnostics["available"] = True
            else:
                diagnostics[key] = None
        state_dword = diagnostics.get("state_dword")
        if state_dword is not None:
            diagnostics["state_flags"] = self._decode_nc_state_dword(int(state_dword))
        return diagnostics

    def set_system_enable(self, enabled: bool) -> bool:
        return self._write_bool("g_bReqSystemEnable", enabled)

    def set_motion_enable(self, enabled: bool) -> bool:
        return self._write_bool("g_bReqMotionEnable", enabled)

    def enable_axis(self) -> bool:
        return self.set_system_enable(True)

    def disable_axis(self) -> bool:
        return self.set_system_enable(False)

    def set_motion_params(
        self,
        velocity_mm_s: float,
        acceleration_mm_s2: float,
        deceleration_mm_s2: float,
        stop_deceleration_mm_s2: Optional[float] = None,
    ) -> bool:
        bounded_velocity = max(0.0, min(velocity_mm_s, config.MAX_VELOCITY))
        bounded_accel = max(0.0, min(acceleration_mm_s2, config.MAX_ACCELERATION))
        bounded_decel = max(0.0, min(deceleration_mm_s2, config.MAX_ACCELERATION))
        writes = [
            self._write_lreal("g_rMoveVelocity", bounded_velocity),
            self._write_lreal("g_rJogVelocity", bounded_velocity),
            self._write_lreal("g_rAcceleration", bounded_accel),
            self._write_lreal("g_rDeceleration", bounded_decel),
        ]
        if stop_deceleration_mm_s2 is not None:
            bounded_stop = max(0.0, min(stop_deceleration_mm_s2, config.MAX_ACCELERATION))
            writes.append(self._write_lreal("g_rStopDeceleration", bounded_stop))
        return all(writes)

    def set_speed(self, speed_mm_s: float) -> bool:
        return self._write_lreal("g_rMoveVelocity", max(0.0, min(speed_mm_s, config.MAX_VELOCITY)))

    def set_acceleration(self, accel_mm_s2: float) -> bool:
        return self._write_lreal("g_rAcceleration", max(0.0, min(accel_mm_s2, config.MAX_ACCELERATION)))

    def set_deceleration(self, decel_mm_s2: float) -> bool:
        return self._write_lreal("g_rDeceleration", max(0.0, min(decel_mm_s2, config.MAX_ACCELERATION)))

    def set_jog_speed(self, speed_mm_s: float) -> bool:
        return self._write_lreal("g_rJogVelocity", max(0.0, min(speed_mm_s, config.MAX_VELOCITY)))

    def set_home_speed(self, speed_mm_s: float) -> bool:
        del speed_mm_s
        return True

    def set_home_adopt_position(self, position_mm: float) -> bool:
        return self._write_lreal("g_rHomeAdoptPosition", position_mm)

    def set_zero_point(self) -> bool:
        return self.set_home_adopt_position(config.HOME_POSITION_MM)

    def go_home(self) -> bool:
        if not self._clear_motion_requests():
            return False
        if not self.set_system_enable(True):
            return False
        if not self.set_motion_enable(False):
            return False
        if not self._write_bool("g_bReqHome", False):
            return False
        if not self._write_bool("g_bReqHome", True):
            return False
        latched = self._wait_for_home_latch_or_done()
        released = self._write_bool("g_bReqHome", False)
        return latched and released

    def move_to_position(self, position_mm: float) -> bool:
        if not self.set_system_enable(True):
            return False
        if not self.stop_jog():
            return False
        if not self._wait_for_motion_ready():
            return False
        if not self._write_lreal("g_rTargetPosition", position_mm):
            return False
        if not self._write_bool("g_bReqMoveAbs", False):
            return False
        if not self._write_bool("g_bReqMoveAbs", True):
            return False
        latched = self._wait_for_move_abs_latch()
        released = self._write_bool("g_bReqMoveAbs", False)
        return latched and released

    def move_relative(self, distance_mm: float) -> bool:
        feedback = self.read_feedback()
        return self.move_to_position(float(feedback.get("position_mm", 0.0)) + distance_mm)

    def jog_positive(self) -> bool:
        if not self.set_system_enable(True):
            return False
        if not self._wait_for_motion_ready():
            return False
        return self._write_bool("g_bReqJogNegative", False) and self._write_bool("g_bReqJogPositive", True)

    def jog_negative(self) -> bool:
        if not self.set_system_enable(True):
            return False
        if not self._wait_for_motion_ready():
            return False
        return self._write_bool("g_bReqJogPositive", False) and self._write_bool("g_bReqJogNegative", True)

    def stop_jog(self) -> bool:
        return self._write_bool("g_bReqJogPositive", False) and self._write_bool("g_bReqJogNegative", False)

    def stop_motion(self) -> bool:
        if not self.stop_jog():
            return False
        result = self._write_bool("g_bReqMoveAbs", False) and self._write_bool("g_bReqStop", True)
        if not result:
            return False
        deadline = time.monotonic() + self.STOP_TIMEOUT_S
        while time.monotonic() < deadline:
            feedback = self.read_feedback()
            if not feedback.get("motion_busy", feedback.get("moving", False)):
                break
            time.sleep(self.POLL_INTERVAL_S)
        return self._write_bool("g_bReqStop", False)

    def emergency_stop(self) -> bool:
        if not self.stop_motion():
            return False
        return self.set_system_enable(False)

    def clear_emergency_stop(self) -> bool:
        return self._write_bool("g_bReqStop", False)

    def reset_error(self) -> bool:
        return self._trigger_rising_edge("g_bReqFaultReset")

    def _wait_for_home_latch_or_done(self) -> bool:
        deadline = time.monotonic() + self.HOME_LATCH_TIMEOUT_S
        while time.monotonic() < deadline:
            feedback = self.read_feedback()
            home_status = str(feedback.get("home_status") or "")
            if feedback.get("fault_present"):
                return False
            if feedback.get("home_done_latched") or home_status == "HOME_START":
                return True
            time.sleep(self.POLL_INTERVAL_S)
        return False

    def _wait_for_motion_ready(self) -> bool:
        deadline = time.monotonic() + self.MOTION_READY_TIMEOUT_S
        while time.monotonic() < deadline:
            feedback = self.read_feedback()
            if feedback.get("fault_present"):
                return False
            if feedback.get("supervisor_state") == "MOTION_READY" and feedback.get("motion_position_adopted"):
                return True
            time.sleep(self.POLL_INTERVAL_S)
        return False

    def _wait_for_move_abs_latch(self) -> bool:
        deadline = time.monotonic() + self.MOVE_ABS_LATCH_TIMEOUT_S
        while time.monotonic() < deadline:
            feedback = self.read_feedback()
            if feedback.get("fault_present"):
                return False
            if feedback.get("motion_status") == "MOTION_MOVE_ABS" or feedback.get("motion_busy"):
                return True
            time.sleep(self.POLL_INTERVAL_S)
        return False

    def _clear_motion_requests(self) -> bool:
        return all(
            (
                self.stop_jog(),
                self._write_bool("g_bReqMoveAbs", False),
                self._write_bool("g_bReqStop", False),
                self._write_bool("g_bReqMotionEnable", False),
            )
        )

    def _disconnected_feedback(self) -> Dict[str, Any]:
        status_message = self._last_error_message if hasattr(self, "_last_error_message") and self._last_error_message else "ADS not connected"
        return {
            "connected": False,
            "position_mm": 0.0,
            "target_position_mm": 0.0,
            "velocity_mm_s": 0.0,
            "drive_ready": False,
            "moving": False,
            "movement_done": False,
            "command_aborted": False,
            "controller_homed": False,
            "fault_present": False,
            "fault_details": {},
            "fault_message": "",
            "status_message": status_message,
            "home_status": "",
            "motion_status": "",
            "supervisor_state": "",
            "home_done_latched": False,
            "motion_position_adopted": False,
            "permit_home_drive_enable": False,
            "permit_motion_drive_enable": False,
            "interlock_fault": False,
            "motion_busy": False,
            "motion_error": False,
            "motion_error_id": 0,
            "positive_limit": False,
            "negative_limit": False,
        }

    def _read_status_values(self) -> Dict[str, Any]:
        status = {var_name: self._read_typed_status(var_name, type_name) for var_name, type_name in self.STATUS_TYPES.items()}
        for var_name, type_name in self.OPTIONAL_STATUS_TYPES.items():
            ok, value = self._try_read_symbol(self._status_symbol(var_name), type_name)
            if ok:
                status[var_name] = value
        return status

    def _read_typed_status(self, var_name: str, type_name: str) -> Any:
        symbol = self._status_symbol(var_name)
        if type_name == "bool":
            return self._plc.read_by_name(symbol, self._pyads.PLCTYPE_BOOL)
        if type_name == "dword":
            plc_type = getattr(self._pyads, "PLCTYPE_DWORD", self._pyads.PLCTYPE_UDINT)
            return self._plc.read_by_name(symbol, plc_type)
        if type_name == "lreal":
            return self._plc.read_by_name(symbol, self._pyads.PLCTYPE_LREAL)
        if type_name == "udint":
            return self._plc.read_by_name(symbol, self._pyads.PLCTYPE_UDINT)
        if type_name == "uint":
            return self._plc.read_by_name(symbol, self._pyads.PLCTYPE_UINT)
        if type_name == "dint":
            return self._plc.read_by_name(symbol, self._pyads.PLCTYPE_DINT)
        if type_name == "sint":
            return self._plc.read_by_name(symbol, self._pyads.PLCTYPE_SINT)
        if type_name == "string80":
            return self._read_tc_string(symbol, 80)
        if type_name == "string100":
            return self._read_tc_string(symbol, 100)
        raise ValueError(f"Unsupported PLC type name: {type_name}")

    def _try_read_symbol(self, symbol: str, type_name: str) -> tuple[bool, Any]:
        try:
            return True, self._read_symbol(symbol, type_name)
        except Exception:
            return False, None

    def _read_symbol(self, symbol: str, type_name: str) -> Any:
        if type_name == "bool":
            return self._plc.read_by_name(symbol, self._pyads.PLCTYPE_BOOL)
        if type_name == "dword":
            plc_type = getattr(self._pyads, "PLCTYPE_DWORD", self._pyads.PLCTYPE_UDINT)
            return self._plc.read_by_name(symbol, plc_type)
        if type_name == "lreal":
            return self._plc.read_by_name(symbol, self._pyads.PLCTYPE_LREAL)
        if type_name == "udint":
            return self._plc.read_by_name(symbol, self._pyads.PLCTYPE_UDINT)
        if type_name == "uint":
            return self._plc.read_by_name(symbol, self._pyads.PLCTYPE_UINT)
        if type_name == "dint":
            return self._plc.read_by_name(symbol, self._pyads.PLCTYPE_DINT)
        if type_name == "sint":
            return self._plc.read_by_name(symbol, self._pyads.PLCTYPE_SINT)
        if type_name == "string80":
            return self._read_tc_string(symbol, 80)
        if type_name == "string100":
            return self._read_tc_string(symbol, 100)
        raise ValueError(f"Unsupported PLC type name: {type_name}")

    def _decode_nc_state_dword(self, state_dword: int) -> Dict[str, bool]:
        return {
            flag_name: bool(state_dword & (1 << bit_index))
            for flag_name, bit_index in self.NC_STATE_DWORD_FLAGS.items()
        }

    def _fault_message(self, status: Dict[str, Any], fault_present: bool) -> str:
        if not fault_present:
            return ""
        if status["g_bInterlockFault"]:
            return "PLC supervisor interlock fault"
        if status["g_bMotionError"]:
            return str(status["g_sMotionStatus"] or "Motion fault")
        return str(status["g_sStatus"] or "Home drive fault")

    def _control_symbol(self, var_name: str) -> str:
        return f"GVL_Control.{var_name}"

    def _status_symbol(self, var_name: str) -> str:
        return f"GVL_Status.{var_name}"

    def _read_bool(self, var_name: str, *, control: bool = False) -> bool:
        if not self.is_connected or self._plc is None:
            return False
        symbol = self._control_symbol(var_name) if control else self._status_symbol(var_name)
        try:
            return bool(self._plc.read_by_name(symbol, self._pyads.PLCTYPE_BOOL))
        except Exception:
            return False

    def _write_bool(self, var_name: str, value: bool) -> bool:
        if not self.is_connected or self._plc is None:
            return False
        try:
            self._plc.write_by_name(self._control_symbol(var_name), value, self._pyads.PLCTYPE_BOOL)
            return True
        except Exception:
            return False

    def _write_lreal(self, var_name: str, value: float) -> bool:
        if not self.is_connected or self._plc is None:
            return False
        try:
            self._plc.write_by_name(self._control_symbol(var_name), float(value), self._pyads.PLCTYPE_LREAL)
            return True
        except Exception:
            return False

    def _trigger_rising_edge(self, var_name: str) -> bool:
        return self._write_bool(var_name, False) and self._write_bool(var_name, True) and self._write_bool(var_name, False)

    def _safe_read_lreal(self, var_name: str, *, control: bool = False) -> float:
        if not self.is_connected or self._plc is None:
            return 0.0
        symbol = self._control_symbol(var_name) if control else self._status_symbol(var_name)
        try:
            return float(self._plc.read_by_name(symbol, self._pyads.PLCTYPE_LREAL))
        except Exception:
            return 0.0

    def _read_tc_string(self, full_symbol_name: str, max_chars: int) -> str:
        if not self.is_connected or self._plc is None:
            return ""
        try:
            return self._plc.read_by_name(full_symbol_name, self._pyads.PLCTYPE_STRING(max_chars))
        except UnicodeDecodeError:
            return self._read_tc_string_raw(full_symbol_name, max_chars)
        except Exception:
            return self._read_tc_string_raw(full_symbol_name, max_chars)

    def _read_tc_string_raw(self, full_symbol_name: str, max_chars: int) -> str:
        try:
            raw_type = plc_t.PLCTYPE_ARR_USINT(max_chars + 1)
            raw_bytes = bytes(self._plc.read_by_name(full_symbol_name, raw_type))
            return raw_bytes.split(b"\x00", 1)[0].decode("windows-1252", errors="replace")
        except Exception:
            return ""
