# -*- coding: utf-8 -*-
"""Low-level TwinCAT ADS controller used by the live provider."""

from __future__ import annotations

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
            return tuple

    plc_t = _PlcConstantsFallback()


class _UnavailablePyadsModule:
    PLCTYPE_BOOL = object()
    PLCTYPE_LREAL = object()
    PLCTYPE_UDINT = object()

    @staticmethod
    def PLCTYPE_STRING(max_chars: int):
        del max_chars
        return object()

    @staticmethod
    def Connection(ams_netid: str, port: int, ip_address: Optional[str] = None):
        del ams_netid, port, ip_address
        raise RuntimeError("pyads is unavailable because TcAdsDll.dll could not be loaded")


class LinearMotorController:
    """TwinCAT ADS transport for a single linear motor axis."""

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
            self.read_feedback()
            return True
        except Exception:
            self.is_connected = False
            self._plc = None
            self._last_feedback = self._disconnected_feedback()
            return False

    def disconnect(self) -> bool:
        if self._plc is not None:
            try:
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
            home_error = self._plc.read_by_name(
                self._status_symbol(config.VAR_HOME_ERROR),
                self._pyads.PLCTYPE_BOOL,
            )
            home_error_id = self._plc.read_by_name(
                self._status_symbol(config.VAR_HOME_ERROR_ID),
                self._pyads.PLCTYPE_UDINT,
            )
            error_present = self._plc.read_by_name(
                self._status_symbol(config.VAR_ERROR),
                self._pyads.PLCTYPE_BOOL,
            )
            error_id = self._plc.read_by_name(
                self._status_symbol(config.VAR_ERROR_ID),
                self._pyads.PLCTYPE_UDINT,
            )
            status_message = self._read_tc_string(
                self._status_symbol(config.VAR_STATUS_MESSAGE),
                max_chars=100,
            )
            home_status = self._read_tc_string(
                self._status_symbol(config.VAR_HOME_STATUS),
                max_chars=50,
            )

            feedback = {
                "connected": True,
                "position_mm": self._plc.read_by_name(
                    self._status_symbol(config.VAR_ACTUAL_POSITION),
                    self._pyads.PLCTYPE_LREAL,
                ),
                "target_position_mm": self._safe_read_lreal(config.VAR_TARGET_POSITION, control=True),
                "velocity_mm_s": self._plc.read_by_name(
                    self._status_symbol(config.VAR_ACTUAL_VELOCITY),
                    self._pyads.PLCTYPE_LREAL,
                ),
                "drive_ready": self._plc.read_by_name(
                    self._status_symbol(config.VAR_DRIVE_READY),
                    self._pyads.PLCTYPE_BOOL,
                ),
                "moving": self._plc.read_by_name(
                    self._status_symbol(config.VAR_MOVEMENT_BUSY),
                    self._pyads.PLCTYPE_BOOL,
                ),
                "movement_done": self._plc.read_by_name(
                    self._status_symbol(config.VAR_MOVEMENT_DONE),
                    self._pyads.PLCTYPE_BOOL,
                ),
                "command_aborted": self._plc.read_by_name(
                    self._status_symbol(config.VAR_COMMAND_ABORTED),
                    self._pyads.PLCTYPE_BOOL,
                ),
                "controller_homed": self._plc.read_by_name(
                    self._status_symbol(config.VAR_HOME_DONE),
                    self._pyads.PLCTYPE_BOOL,
                ),
                "fault_present": bool(error_present or home_error),
                "fault_details": {
                    "driver_error_id": int(error_id or 0),
                    "home_error_id": int(home_error_id or 0),
                },
                "fault_message": status_message or home_status or ("Axis fault" if (error_present or home_error) else ""),
                "status_message": status_message,
                "home_status": home_status,
            }
            feedback["positive_limit"] = feedback["position_mm"] >= config.MAX_POSITION
            feedback["negative_limit"] = feedback["position_mm"] <= config.MIN_POSITION
            self._last_feedback = feedback
            return dict(feedback)
        except Exception as exc:
            self.is_connected = False
            self._last_feedback = self._disconnected_feedback()
            self._last_feedback["status_message"] = f"ADS read failed: {exc}"
            return dict(self._last_feedback)

    def enable_axis(self) -> bool:
        return self._write_bool(config.VAR_ENABLE_AXIS, True)

    def disable_axis(self) -> bool:
        return self._write_bool(config.VAR_ENABLE_AXIS, False)

    def reset_error(self) -> bool:
        return self._trigger_rising_edge(config.VAR_RESET_ERROR)

    def emergency_stop(self) -> bool:
        self._write_bool(config.VAR_JOG_POSITIVE, False)
        self._write_bool(config.VAR_JOG_NEGATIVE, False)
        self._write_bool(config.VAR_EXECUTE_MOVE_ABSOLUTE, False)
        self._write_bool(config.VAR_EXECUTE_MOVE_RELATIVE, False)
        return self._write_bool(config.VAR_EMERGENCY_STOP, True)

    def clear_emergency_stop(self) -> bool:
        return self._write_bool(config.VAR_EMERGENCY_STOP, False)

    def stop_motion(self) -> bool:
        result = True
        result &= self._write_bool(config.VAR_JOG_POSITIVE, False)
        result &= self._write_bool(config.VAR_JOG_NEGATIVE, False)
        result &= self._write_bool(config.VAR_EXECUTE_MOVE_ABSOLUTE, False)
        result &= self._write_bool(config.VAR_EXECUTE_MOVE_RELATIVE, False)
        return result

    def move_to_position(self, position_mm: float) -> bool:
        if not self._write_lreal(config.VAR_TARGET_POSITION, position_mm):
            return False
        return self._trigger_rising_edge(config.VAR_EXECUTE_MOVE_ABSOLUTE)

    def move_relative(self, distance_mm: float) -> bool:
        if not self._write_lreal(config.VAR_DISTANCE, distance_mm):
            return False
        return self._trigger_rising_edge(config.VAR_EXECUTE_MOVE_RELATIVE)

    def set_speed(self, speed_mm_s: float) -> bool:
        bounded = max(0.0, min(speed_mm_s, config.MAX_VELOCITY))
        return self._write_lreal(config.VAR_VELOCITY, bounded)

    def set_jog_speed(self, speed_mm_s: float) -> bool:
        bounded = max(0.0, min(speed_mm_s, config.MAX_VELOCITY))
        return self._write_lreal(config.VAR_JOG_VELOCITY, bounded)

    def set_acceleration(self, accel_mm_s2: float) -> bool:
        bounded = max(0.0, min(accel_mm_s2, config.MAX_ACCELERATION))
        return self._write_lreal(config.VAR_ACCELERATION, bounded)

    def set_deceleration(self, decel_mm_s2: float) -> bool:
        bounded = max(0.0, min(decel_mm_s2, config.MAX_ACCELERATION))
        return self._write_lreal(config.VAR_DECELERATION, bounded)

    def set_motion_params(
        self,
        velocity_mm_s: float,
        acceleration_mm_s2: float,
        deceleration_mm_s2: float,
    ) -> bool:
        return all(
            (
                self.set_speed(velocity_mm_s),
                self.set_acceleration(acceleration_mm_s2),
                self.set_deceleration(deceleration_mm_s2),
            )
        )

    def set_home_speed(self, speed_mm_s: float) -> bool:
        bounded = max(0.0, min(speed_mm_s, config.MAX_VELOCITY))
        return self._write_lreal(config.VAR_HOME_SPEED, bounded)

    def go_home(self) -> bool:
        if not self._write_lreal(config.VAR_HOME_POSITION, config.HOME_POSITION_MM):
            return False
        return self._trigger_rising_edge(config.VAR_HOME_START)

    def set_zero_point(self) -> bool:
        return self._write_lreal(config.VAR_HOME_POSITION, config.HOME_POSITION_MM)

    def _disconnected_feedback(self) -> Dict[str, Any]:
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
            "status_message": "ADS not connected",
            "home_status": "",
            "positive_limit": False,
            "negative_limit": False,
        }

    def _control_symbol(self, var_name: str) -> str:
        return f"{config.GVL_CONTROL_PREFIX}{var_name}"

    def _status_symbol(self, var_name: str) -> str:
        return f"{config.GVL_STATUS_PREFIX}{var_name}"

    def _write_bool(self, var_name: str, value: bool) -> bool:
        if not self.is_connected or self._plc is None:
            return False
        try:
            self._plc.write_by_name(
                self._control_symbol(var_name),
                value,
                self._pyads.PLCTYPE_BOOL,
            )
            return True
        except Exception:
            return False

    def _write_lreal(self, var_name: str, value: float) -> bool:
        if not self.is_connected or self._plc is None:
            return False
        try:
            self._plc.write_by_name(
                self._control_symbol(var_name),
                value,
                self._pyads.PLCTYPE_LREAL,
            )
            return True
        except Exception:
            return False

    def _trigger_rising_edge(self, var_name: str) -> bool:
        if not self._write_bool(var_name, False):
            return False
        if not self._write_bool(var_name, True):
            return False
        return self._write_bool(var_name, False)

    def _safe_read_lreal(self, var_name: str, control: bool = False) -> float:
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
            return self._plc.read_by_name(
                full_symbol_name,
                self._pyads.PLCTYPE_STRING(max_chars),
            )
        except UnicodeDecodeError:
            raw_type = plc_t.PLCTYPE_ARR_USINT(max_chars + 1)
            raw_bytes = bytes(self._plc.read_by_name(full_symbol_name, raw_type))
            return raw_bytes.split(b"\x00", 1)[0].decode("windows-1252", errors="replace")
        except Exception:
            return ""
