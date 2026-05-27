# -*- coding: utf-8 -*-
"""Provider implementations for simulated and live linear motor control."""

from __future__ import annotations

import threading
import time
from abc import ABC, abstractmethod
from math import ceil
from pathlib import Path
from typing import Dict, Iterable, Optional

import config
from axis_artifacts import ArtifactStore
from axis_models import (
    AxisAction,
    AxisActionType,
    AxisExecutionOutcome,
    AxisExecutionRecord,
    AxisProviderMode,
    AxisSnapshot,
    AxisState,
    LimitState,
    ProviderError,
    RoundTripRequest,
    StructuredAxisEvent,
    ValidationResult,
    make_id,
    model_to_data,
    utc_now,
)
from twincat_supervisor_controller import TwinCatSupervisorController


class BaseAxisProvider(ABC):
    """Common provider behavior shared by the live and simulated implementations."""

    def __init__(
        self,
        mode: AxisProviderMode | str,
        *,
        axis_id: str = config.DEFAULT_AXIS_ID,
        provider_id: str = config.DEFAULT_PROVIDER_ID,
        artifact_root: Path | str = config.ARTIFACT_ROOT,
        auto_connect: bool = True,
    ) -> None:
        self.mode = AxisProviderMode(mode)
        self.axis_id = axis_id
        self.provider_id = provider_id
        self.artifacts = ArtifactStore(artifact_root)
        self.auto_connect = auto_connect

        self._state_lock = threading.RLock()
        self._execution_lock = threading.RLock()
        self._connected = False
        self._manual_disconnect = False
        self._recovering = False
        self._stop_requested = False
        self._force_homing_required = config.REQUIRES_HOMING_BEFORE_MOTION
        self._explicit_homing_required = False
        self._is_homed = False
        self._fault_override: Optional[ProviderError] = None
        self._configured_velocity = config.DEFAULT_VELOCITY
        self._configured_acceleration = config.DEFAULT_ACCELERATION
        self._configured_deceleration = config.DEFAULT_DECELERATION
        self._configured_stop_deceleration = 1000.0
        self._configured_home_speed = config.DEFAULT_HOME_SPEED
        self._home_adopt_position = config.HOME_POSITION_MM
        self._system_enabled = False
        self._motion_enabled = False
        self._motion_axis_inverted = False
        self._last_snapshot = AxisSnapshot(
            axis_id=self.axis_id,
            provider_mode=self.mode,
            state=AxisState.DISCONNECTED,
            is_homed=False,
            controller_homed=False,
            drive_ready=False,
            position_mm=0.0,
            target_position_mm=0.0,
            velocity_mm_s=0.0,
            fault_details={},
            limit_state=LimitState(),
            status_message="Provider not connected",
            home_status=None,
            motion_status=None,
            supervisor_state=None,
        )

    @property
    def is_connected(self) -> bool:
        return self._connected

    def connect(self) -> bool:
        with self._state_lock:
            self._manual_disconnect = False
            self._connected = self._connect_backend()
            return self._connected

    def disconnect(self) -> bool:
        with self._state_lock:
            disconnected = self._disconnect_backend()
            self._connected = False
            self._stop_requested = False
            self._recovering = False
            self._fault_override = None
            self._manual_disconnect = True
            return disconnected

    def configure_live_connection(self, ams_netid: str, port: int, target_ip: Optional[str] = None) -> None:
        self._configure_live_connection(ams_netid, port, target_ip)

    def set_system_enable(self, enabled: bool) -> bool:
        self._ensure_connected_if_needed()
        with self._state_lock:
            ok = self._set_system_enable(enabled)
            if ok:
                self._system_enabled = enabled
                if not enabled:
                    self._motion_enabled = False
                    self._force_homing_required = True
                    self._explicit_homing_required = True
                    self._is_homed = False
            return ok

    def set_motion_enable(self, enabled: bool) -> bool:
        self._ensure_connected_if_needed()
        with self._state_lock:
            if enabled:
                snapshot, _ = self._capture_snapshot(request_id=make_id("REQ-MOTION-ENABLE"), stage="motion_enable_check", write_artifact=False)
                if snapshot.controller_homed and snapshot.motion_position_adopted:
                    self._force_homing_required = False
                    self._explicit_homing_required = False
            if enabled and (self._force_homing_required or not self._is_homed):
                return False
            ok = self._set_motion_enable(enabled)
            if ok:
                self._motion_enabled = enabled
            return ok

    def set_motion_profile(
        self,
        velocity_mm_s: float,
        accel_mm_s2: float,
        decel_mm_s2: float,
        stop_decel_mm_s2: Optional[float] = None,
    ) -> bool:
        with self._state_lock:
            self._configured_velocity = velocity_mm_s
            self._configured_acceleration = accel_mm_s2
            self._configured_deceleration = decel_mm_s2
            if stop_decel_mm_s2 is not None:
                self._configured_stop_deceleration = stop_decel_mm_s2
            return self._apply_motion_profile(
                velocity_mm_s,
                accel_mm_s2,
                decel_mm_s2,
                self._configured_stop_deceleration,
            )

    def set_motion_axis_inverted(self, inverted: bool) -> bool:
        with self._state_lock:
            inverted = bool(inverted)
            if inverted == self._motion_axis_inverted:
                return True
            snapshot = self.current_snapshot() if self.is_connected else self._last_snapshot
            if snapshot.state == AxisState.MOVING or snapshot.motion_status == "MOTION_JOG" or snapshot.motion_busy:
                return False
            self._motion_axis_inverted = inverted
            return True

    def set_home_adopt_position(self, position_mm: float) -> bool:
        self._ensure_connected_if_needed()
        with self._state_lock:
            self._home_adopt_position = position_mm
            return self._set_home_adopt_position(self._to_controller_coordinate(position_mm))

    def set_home_speed(self, home_speed_mm_s: float) -> bool:
        with self._state_lock:
            self._configured_home_speed = home_speed_mm_s
            return self._set_home_speed(home_speed_mm_s)

    def enable_axis(self) -> bool:
        return self._enable_axis()

    def disable_axis(self) -> bool:
        return self._disable_axis()

    def reset_fault(self) -> bool:
        return self._reset_fault()

    def capture_supervisor_diagnostics(self, request_id: Optional[str] = None) -> Dict[str, object]:
        request_id = request_id or make_id("REQ-DIAG")
        self._ensure_connected_if_needed()
        return {
            "request_id": request_id,
            "status": "completed",
            "diagnostics": self._capture_supervisor_diagnostics_backend(),
        }

    def capture_nc_diagnostics(self, request_id: Optional[str] = None) -> Dict[str, object]:
        request_id = request_id or make_id("REQ-NC-DIAG")
        self._ensure_connected_if_needed()
        return {
            "request_id": request_id,
            "status": "completed",
            "nc_diagnostics": self._capture_nc_diagnostics_backend(),
        }

    def jog_positive(self, request_id: Optional[str] = None) -> Dict[str, object]:
        return self._run_jog_command(
            request_id=request_id,
            action_name="jog_positive",
            backend=self._jog_positive_backend if not self._motion_axis_inverted else self._jog_negative_backend,
        )

    def jog_negative(self, request_id: Optional[str] = None) -> Dict[str, object]:
        return self._run_jog_command(
            request_id=request_id,
            action_name="jog_negative",
            backend=self._jog_negative_backend if not self._motion_axis_inverted else self._jog_positive_backend,
        )

    def stop_jog(self, request_id: Optional[str] = None) -> Dict[str, object]:
        request_id = request_id or make_id("REQ-AXIS")
        self._ensure_connected_if_needed()
        ok = self._stop_jog_backend()
        snapshot = self.current_snapshot()
        result: Dict[str, object] = {
            "request_id": request_id,
            "status": "completed",
            "result": {
                "outcome": AxisExecutionOutcome.STOPPED.value if ok else AxisExecutionOutcome.FAILED.value,
                "state_after": snapshot.state.value,
                "snapshot": model_to_data(snapshot),
            },
        }
        if not ok:
            result["result"]["error"] = model_to_data(
                self._error("JOG_STOP_REJECTED", "Jog stop command could not be sent", retryable=True)
            )
        return result

    def clear_emergency_stop(self) -> bool:
        self._ensure_connected_if_needed()
        with self._state_lock:
            cleared = self._clear_emergency_stop()
            if cleared and self._fault_override is not None and self._fault_override.code == "EMERGENCY_STOP_ACTIVE":
                self._fault_override = None
                self._recovering = False
                self._stop_requested = False
            return cleared

    def emergency_stop(self, request_id: Optional[str] = None) -> Dict[str, object]:
        request_id = request_id or make_id("REQ-AXIS")
        self._ensure_connected_if_needed()
        self._emit_event("axis.emergency_stop.triggered", request_id=request_id, state=self.current_snapshot().state, details={})
        backend_error: Optional[ProviderError] = None
        with self._state_lock:
            triggered = self._emergency_stop_backend()
            if triggered:
                self._recovering = False
                self._stop_requested = False
                self._force_homing_required = True
                self._explicit_homing_required = True
                self._is_homed = False
                self._fault_override = self._error(
                    "EMERGENCY_STOP_ACTIVE",
                    "Emergency stop is active",
                    retryable=True,
                    details={"source": "emergency_stop"},
                    suggested_recovery=[
                        "Clear emergency stop first.",
                        "Reset faults if required, then home before retrying motion.",
                    ],
                )
            else:
                backend_error = self._error(
                    "EMERGENCY_STOP_REJECTED",
                    "Emergency stop command could not be sent to the controller",
                    retryable=True,
                    suggested_recovery=[
                        "Verify ADS connectivity and the PLC emergency-stop control bit before retrying.",
                    ],
                )
        after_snapshot, _ = self._capture_snapshot(request_id=request_id, stage="after_emergency_stop", write_artifact=True)
        result: Dict[str, object] = {
            "request_id": request_id,
            "status": "completed",
            "result": {
                "outcome": "TRIGGERED" if backend_error is None else AxisExecutionOutcome.FAILED.value,
                "state_after": after_snapshot.state.value,
                "snapshot": model_to_data(after_snapshot),
            },
        }
        if backend_error is not None:
            result["result"]["error"] = model_to_data(backend_error)
        return result

    def set_zero_point(self) -> bool:
        return self._set_zero_point()

    def current_snapshot(self) -> AxisSnapshot:
        self._ensure_connected_if_needed()
        snapshot, _ = self._capture_snapshot(request_id=make_id("REQ-SNAPSHOT"), stage="current", write_artifact=False)
        return snapshot

    def capabilities(self) -> Dict[str, object]:
        return {
            "provider_id": self.provider_id,
            "modes_supported": [AxisProviderMode.SIM.value, AxisProviderMode.LIVE.value],
            "commands_supported": [
                "capabilities",
                "health",
                "snapshot",
                "supervisor_diagnostics",
                "validate_axis_action",
                "set_system_enable",
                "set_motion_enable",
                "set_motion_profile",
                "set_motion_polarity",
                "set_home_adopt_position",
                "home",
                "stop",
                "jog_positive",
                "jog_negative",
                "stop_jog",
                "emergency_stop",
                "clear_emergency_stop",
                "recover",
                "run_axis_action",
                "run_round_trip",
            ],
            "artifact_emission": {
                "axis_snapshot": True,
                "axis_execution_record": True,
                "structured_event": True,
            },
            "constraints": {
                "position_min_mm": config.MIN_POSITION,
                "position_max_mm": config.MAX_POSITION,
                "requires_homing_before_motion": config.REQUIRES_HOMING_BEFORE_MOTION,
                "supports_motion_axis_inversion": True,
            },
            "motion_axis_inverted": self._motion_axis_inverted,
        }

    def health(self) -> Dict[str, object]:
        self._ensure_connected_if_needed()
        snapshot, _ = self._capture_snapshot(request_id=make_id("REQ-HEALTH"), stage="health", write_artifact=False)
        health_status = "ok"
        if snapshot.state in {AxisState.DISCONNECTED, AxisState.FAULTED}:
            health_status = "error"
        return {
            "provider_id": self.provider_id,
            "mode": self.mode.value,
            "health_status": health_status,
            "ads_connected": bool(self.is_connected) if self.mode == AxisProviderMode.LIVE else True,
            "axis_state": snapshot.state.value,
            "fault_present": snapshot.state == AxisState.FAULTED,
            "message": snapshot.status_message or self._default_message(snapshot.state),
        }

    def snapshot(self, request_id: Optional[str] = None) -> Dict[str, object]:
        request_id = request_id or make_id("REQ-AXIS")
        self._ensure_connected_if_needed()
        snapshot, snapshot_ref = self._capture_snapshot(request_id=request_id, stage="snapshot", write_artifact=True)
        response: Dict[str, object] = {
            "request_id": request_id,
            "status": "completed",
            "snapshot": model_to_data(snapshot),
        }
        if snapshot_ref is not None:
            response["snapshot_ref"] = snapshot_ref
        return response

    def validate_axis_action(self, axis_action: AxisAction | Dict[str, object], request_id: Optional[str] = None) -> Dict[str, object]:
        action = self._coerce_action(axis_action)
        request_id = request_id or make_id("REQ-AXIS")
        self._ensure_connected_if_needed()
        snapshot, _ = self._capture_snapshot(request_id=request_id, stage="validation", write_artifact=False)
        result = self._validate_action_model(action, snapshot)
        return {
            "request_id": request_id,
            "status": "completed",
            "validation_result": model_to_data(result),
        }

    def home(self, request_id: Optional[str] = None) -> Dict[str, object]:
        request_id = request_id or make_id("REQ-AXIS")
        action = AxisAction(
            axis_id=self.axis_id,
            action_id=f"{request_id}-home",
            action_type=AxisActionType.HOME,
            target_position_mm=config.HOME_POSITION_MM,
            velocity_mm_s=self._configured_home_speed,
            accel_mm_s2=self._configured_acceleration,
            tolerance_mm=config.DEFAULT_TOLERANCE_MM,
            timeout_ms=config.DEFAULT_TIMEOUT_MS,
            requires_homed=False,
            metadata={"source": "provider.home"},
        )
        execution = self._execute_action_model(action=action, request_id=request_id, run_id=make_id("RUN"), step_id="axis.home")
        final_snapshot = self.current_snapshot()
        result: Dict[str, object] = {
            "state_after": final_snapshot.state.value,
            "is_homed": final_snapshot.is_homed,
            "execution_record_ref": execution["result"]["execution_record_ref"],
        }
        if "error" in execution["result"]:
            result["error"] = execution["result"]["error"]
        return {"request_id": request_id, "status": "completed", "result": result}

    def stop(self, request_id: Optional[str] = None) -> Dict[str, object]:
        request_id = request_id or make_id("REQ-AXIS")
        self._ensure_connected_if_needed()
        self._emit_event("axis.stop.triggered", request_id=request_id, state=self.current_snapshot().state, details={})
        with self._state_lock:
            self._stop_requested = True
            self._force_homing_required = True
            self._explicit_homing_required = True
            self._is_homed = False
            self._stop_backend()
        after_snapshot, _ = self._capture_snapshot(request_id=request_id, stage="after_stop", write_artifact=True)
        return {
            "request_id": request_id,
            "status": "completed",
            "result": {"state_after": after_snapshot.state.value},
        }

    def recover(self, request_id: Optional[str] = None) -> Dict[str, object]:
        request_id = request_id or make_id("REQ-AXIS")
        self._ensure_connected_if_needed()
        before_snapshot = self.current_snapshot()
        before_nc_diagnostics = self._capture_nc_diagnostics_backend()
        is_17510_recovery = self._is_nc_encoder_io_error_17510(before_snapshot, before_nc_diagnostics)
        self._emit_event(
            "axis.recover.started",
            request_id=request_id,
            state=before_snapshot.state,
            details={
                "recovery_strategy": "NC_ENCODER_IO_ERROR_17510" if is_17510_recovery else "GENERIC_FAULT_RESET",
                "fault_details": dict(before_snapshot.fault_details),
            },
        )
        with self._state_lock:
            self._recovering = True
            if is_17510_recovery:
                self._stop_backend()
            backend_triggered = self._recover_backend()
            fault_cleared = backend_triggered
            if backend_triggered:
                self._fault_override = None
            self._stop_requested = False
            if is_17510_recovery:
                self._force_homing_required = True
                self._explicit_homing_required = True
                self._is_homed = False
                self._motion_enabled = False
        recover_error: Optional[ProviderError] = None
        if fault_cleared:
            deadline = time.monotonic() + (config.RECOVER_WAIT_TIMEOUT_MS / 1000.0)
            while time.monotonic() < deadline:
                snapshot, _ = self._capture_snapshot(request_id=request_id, stage="recover_wait", write_artifact=False)
                if snapshot.fault_code is None:
                    break
                time.sleep(config.RECOVER_POLL_INTERVAL_S)
            else:
                fault_cleared = False

        with self._state_lock:
            self._recovering = False
        after_snapshot, _ = self._capture_snapshot(request_id=request_id, stage="after_recover", write_artifact=True)
        after_nc_diagnostics = self._capture_nc_diagnostics_backend()
        if after_snapshot.state == AxisState.FAULTED:
            fault_cleared = False
        if not fault_cleared:
            recover_error = self._recover_error(after_snapshot, backend_triggered=backend_triggered)
        recovery_details = self._recover_result_details(
            before_snapshot=before_snapshot,
            after_snapshot=after_snapshot,
            before_nc_diagnostics=before_nc_diagnostics,
            after_nc_diagnostics=after_nc_diagnostics,
            is_17510_recovery=is_17510_recovery,
        )
        result: Dict[str, object] = {
            "request_id": request_id,
            "status": "completed",
            "result": {
                "state_after": after_snapshot.state.value,
                "fault_cleared": fault_cleared,
                "snapshot": model_to_data(after_snapshot),
                **recovery_details,
            },
        }
        if recover_error is not None:
            result["result"]["error"] = model_to_data(recover_error)
        return result

    def run_axis_action(
        self,
        axis_action: AxisAction | Dict[str, object],
        *,
        request_id: Optional[str] = None,
        run_id: Optional[str] = None,
        step_id: Optional[str] = None,
        wait_for_completion: bool = True,
    ) -> Dict[str, object]:
        if not wait_for_completion:
            raise ValueError("wait_for_completion=False is not supported in this implementation")
        action = self._coerce_action(axis_action)
        request_id = request_id or make_id("REQ-AXIS")
        run_id = run_id or make_id("RUN")
        step_id = step_id or action.action_id
        return self._execute_action_model(action=action, request_id=request_id, run_id=run_id, step_id=step_id)

    def run_round_trip(
        self,
        round_trip_request: RoundTripRequest | Dict[str, object],
        *,
        request_id: Optional[str] = None,
        run_id: Optional[str] = None,
        step_id: Optional[str] = None,
    ) -> Dict[str, object]:
        request_id = request_id or make_id("REQ-AXIS")
        run_id = run_id or make_id("RUN")
        step_id = step_id or "axis.round_trip"
        request = round_trip_request if isinstance(round_trip_request, RoundTripRequest) else RoundTripRequest.model_validate(round_trip_request)

        validation_errors = []
        for position, label in ((request.start_position_mm, "start_position_mm"), (request.end_position_mm, "end_position_mm")):
            if position < config.MIN_POSITION or position > config.MAX_POSITION:
                validation_errors.append(
                    self._error(
                        "TARGET_OUT_OF_RANGE",
                        f"{label} exceeds configured travel range",
                        details={"value": position},
                        suggested_recovery=["Use a position inside the configured travel window."],
                    )
                )
        if request.axis_id != self.axis_id:
            validation_errors.append(
                self._error(
                    "UNKNOWN_AXIS_ID",
                    "axis_id does not match the configured provider axis",
                    details={"expected_axis_id": self.axis_id, "received_axis_id": request.axis_id},
                    suggested_recovery=["Use the provider axis_id returned by capabilities()."],
                )
            )
        if validation_errors:
            return {
                "request_id": request_id,
                "status": "completed",
                "result": {
                    "outcome": AxisExecutionOutcome.REJECTED.value,
                    "cycles_completed": 0,
                    "errors": model_to_data(validation_errors),
                    "execution_record_refs": [],
                },
            }

        execution_record_refs: list[str] = []
        cycles_completed = 0
        for cycle_index in range(request.cycles):
            for direction, position in (("start", request.start_position_mm), ("end", request.end_position_mm)):
                action = AxisAction(
                    axis_id=request.axis_id,
                    action_id=f"{request.action_id}-{cycle_index + 1}-{direction}",
                    action_type=AxisActionType.MOVE_TO,
                    target_position_mm=position,
                    velocity_mm_s=request.velocity_mm_s,
                    accel_mm_s2=request.accel_mm_s2,
                    tolerance_mm=request.tolerance_mm,
                    timeout_ms=request.timeout_ms,
                    requires_homed=request.requires_homed,
                    metadata={**request.metadata, "cycle_index": cycle_index + 1, "direction": direction, "source": "round_trip"},
                )
                result = self._execute_action_model(
                    action=action,
                    request_id=request_id,
                    run_id=run_id,
                    step_id=f"{step_id}.{cycle_index + 1}.{direction}",
                )
                execution_record_refs.append(result["result"]["execution_record_ref"])
                if result["result"]["outcome"] != AxisExecutionOutcome.SUCCEEDED.value:
                    return {
                        "request_id": request_id,
                        "status": "completed",
                        "result": {
                            "outcome": result["result"]["outcome"],
                            "cycles_completed": cycles_completed,
                            "execution_record_refs": execution_record_refs,
                            "error": result["result"].get("error"),
                        },
                    }
                if request.dwell_ms:
                    time.sleep(request.dwell_ms / 1000.0)
            cycles_completed += 1
        final_snapshot = self.current_snapshot()
        return {
            "request_id": request_id,
            "status": "completed",
            "result": {
                "outcome": AxisExecutionOutcome.SUCCEEDED.value,
                "cycles_completed": cycles_completed,
                "final_position_mm": final_snapshot.position_mm,
                "execution_record_refs": execution_record_refs,
            },
        }

    def inject_fault(
        self,
        *,
        code: str = "AXIS_FAULTED",
        message: str = "Injected fault",
        retryable: bool = False,
        details: Optional[Dict[str, object]] = None,
    ) -> bool:
        fault = self._error(
            code,
            message,
            retryable=retryable,
            details=details or {"source": "fault_injection"},
            suggested_recovery=["Run recover() and home() before retrying motion."],
        )
        self._fault_override = fault
        self._inject_fault_backend(fault)
        self._emit_event(
            "axis.fault.detected",
            request_id=make_id("REQ-FAULT"),
            state=AxisState.FAULTED,
            details={"code": fault.code, "message": fault.message},
        )
        return True

    def _execute_action_model(self, *, action: AxisAction, request_id: str, run_id: str, step_id: str) -> Dict[str, object]:
        self._ensure_connected_if_needed()
        execution_id = make_id("AXIS-EXEC")
        started_at = utc_now()
        before_snapshot, before_ref = self._capture_snapshot(request_id=request_id, stage=f"before_{action.action_id}", write_artifact=True)
        validation = self._validate_action_model(action, before_snapshot)
        if not validation.valid:
            error = validation.errors[0]
            record_ref = self._write_execution_record(
                execution_id=execution_id,
                request_id=request_id,
                run_id=run_id,
                step_id=step_id,
                action_id=action.action_id,
                requested_action=model_to_data(action),
                started_at=started_at,
                outcome=AxisExecutionOutcome.REJECTED,
                final_snapshot=before_snapshot,
                error=error,
                snapshot_refs=[before_ref],
            )
            return {
                "request_id": request_id,
                "status": "completed",
                "execution_id": execution_id,
                "result": {
                    "outcome": AxisExecutionOutcome.REJECTED.value,
                    "final_position_mm": before_snapshot.position_mm,
                    "execution_record_ref": record_ref,
                    "error": model_to_data(error),
                },
            }

        expected_target = self._expected_target_position(action, before_snapshot.position_mm)
        requested_distance_mm = self._motion_distance_mm(action, before_snapshot.position_mm, expected_target)
        effective_timeout_ms = self._effective_timeout_ms(action, before_snapshot.position_mm, expected_target)
        with self._execution_lock:
            self._stop_requested = False
            self._recovering = False
            if self._fault_override is not None and self._fault_override.code == "ACTION_TIMEOUT":
                self._fault_override = None

            # Keep the configured deceleration instead of overwriting it with acceleration.
            profile_applied = self._apply_motion_profile(
                action.velocity_mm_s,
                action.accel_mm_s2,
                self._configured_deceleration,
                self._configured_stop_deceleration,
            )
            if action.action_type == AxisActionType.HOME:
                self._set_home_speed(action.velocity_mm_s)

            if not profile_applied:
                return self._failed_execution(
                    execution_id=execution_id,
                    request_id=request_id,
                    run_id=run_id,
                    step_id=step_id,
                    action=action,
                    started_at=started_at,
                    before_ref=before_ref,
                    error=self._error(
                        "ACTION_REJECTED_IN_STATE",
                        "Failed to apply the requested motion profile",
                        suggested_recovery=["Verify the provider is connected before retrying."],
                    ),
                )

            event_name = "axis.home" if action.action_type == AxisActionType.HOME else "axis.move"
            self._emit_event(
                f"{event_name}.started",
                request_id=request_id,
                run_id=run_id,
                step_id=step_id,
                state=before_snapshot.state,
                details={
                    "action_id": action.action_id,
                    "target_position_mm": expected_target,
                    "requested_timeout_ms": action.timeout_ms,
                    "effective_timeout_ms": effective_timeout_ms,
                },
            )

            if not self._dispatch_action(action):
                return self._failed_execution(
                    execution_id=execution_id,
                    request_id=request_id,
                    run_id=run_id,
                    step_id=step_id,
                    action=action,
                    started_at=started_at,
                    before_ref=before_ref,
                    error=self._error(
                        "ACTION_REJECTED_IN_STATE",
                        "Backend rejected the requested action",
                        suggested_recovery=["Check health() and recover() before retrying."],
                    ),
                )

            outcome, error = self._wait_for_action_completion(
                action=action,
                request_id=request_id,
                run_id=run_id,
                step_id=step_id,
                expected_target=expected_target,
                effective_timeout_ms=effective_timeout_ms,
                requested_distance_mm=requested_distance_mm,
            )
            if outcome == AxisExecutionOutcome.SUCCEEDED:
                self._stop_requested = False
                if action.action_type == AxisActionType.HOME:
                    self._is_homed = True
                    self._force_homing_required = False
                    self._explicit_homing_required = False
                self._fault_override = None
            elif outcome in {AxisExecutionOutcome.STOPPED, AxisExecutionOutcome.TIMED_OUT, AxisExecutionOutcome.FAILED}:
                self._force_homing_required = True
                self._explicit_homing_required = False
                self._is_homed = False

            after_snapshot, after_ref = self._capture_snapshot(request_id=request_id, stage=f"after_{action.action_id}", write_artifact=True)
            self._emit_event(
                f"{event_name}.completed",
                request_id=request_id,
                run_id=run_id,
                step_id=step_id,
                state=after_snapshot.state,
                details={"action_id": action.action_id, "outcome": outcome.value, "final_position_mm": after_snapshot.position_mm},
            )
            record_ref = self._write_execution_record(
                execution_id=execution_id,
                request_id=request_id,
                run_id=run_id,
                step_id=step_id,
                action_id=action.action_id,
                requested_action=model_to_data(action),
                started_at=started_at,
                outcome=outcome,
                final_snapshot=after_snapshot,
                error=error,
                snapshot_refs=[before_ref, after_ref],
            )
            result: Dict[str, object] = {
                "outcome": outcome.value,
                "final_position_mm": after_snapshot.position_mm,
                "execution_record_ref": record_ref,
            }
            if error is not None:
                result["error"] = model_to_data(error)
            return {"request_id": request_id, "status": "completed", "execution_id": execution_id, "result": result}

    def _failed_execution(
        self,
        *,
        execution_id: str,
        request_id: str,
        run_id: str,
        step_id: str,
        action: AxisAction,
        started_at,
        before_ref: str,
        error: ProviderError,
    ) -> Dict[str, object]:
        after_snapshot, after_ref = self._capture_snapshot(request_id=request_id, stage=f"after_{action.action_id}", write_artifact=True)
        record_ref = self._write_execution_record(
            execution_id=execution_id,
            request_id=request_id,
            run_id=run_id,
            step_id=step_id,
            action_id=action.action_id,
            requested_action=model_to_data(action),
            started_at=started_at,
            outcome=AxisExecutionOutcome.FAILED,
            final_snapshot=after_snapshot,
            error=error,
            snapshot_refs=[before_ref, after_ref],
        )
        return {
            "request_id": request_id,
            "status": "completed",
            "execution_id": execution_id,
            "result": {
                "outcome": AxisExecutionOutcome.FAILED.value,
                "final_position_mm": after_snapshot.position_mm,
                "execution_record_ref": record_ref,
                "error": model_to_data(error),
            },
        }

    def _wait_for_action_completion(
        self,
        *,
        action: AxisAction,
        request_id: str,
        run_id: str,
        step_id: str,
        expected_target: float,
        effective_timeout_ms: int,
        requested_distance_mm: float,
    ) -> tuple[AxisExecutionOutcome, Optional[ProviderError]]:
        deadline = time.monotonic() + (effective_timeout_ms / 1000.0)
        fault_event_emitted = False
        while True:
            snapshot, _ = self._capture_snapshot(request_id=request_id, stage=f"progress_{action.action_id}", write_artifact=False)
            if snapshot.state == AxisState.FAULTED:
                error = self._current_fault(snapshot)
                if error is not None and not fault_event_emitted:
                    self._emit_event(
                        "axis.fault.detected",
                        request_id=request_id,
                        run_id=run_id,
                        step_id=step_id,
                        state=snapshot.state,
                        details={"code": error.code, "message": error.message},
                    )
                    fault_event_emitted = True
                return AxisExecutionOutcome.FAILED, error
            if self._stop_requested or snapshot.state == AxisState.STOPPED:
                return AxisExecutionOutcome.STOPPED, None
            if time.monotonic() >= deadline:
                timeout_error = self._error(
                    "ACTION_TIMEOUT",
                    "Axis action exceeded timeout_ms",
                    retryable=True,
                    details={
                        "action_id": action.action_id,
                        "distance_mm": requested_distance_mm,
                        "velocity_mm_s": action.velocity_mm_s,
                        "requested_timeout_ms": action.timeout_ms,
                        "effective_timeout_ms": effective_timeout_ms,
                        "recommended_timeout_ms": self._recommended_timeout_ms(action, snapshot.position_mm, expected_target),
                    },
                    suggested_recovery=["Run stop(), recover(), and home() before retrying motion."],
                )
                self._fault_override = timeout_error
                self._stop_backend()
                self._emit_event(
                    "axis.fault.detected",
                    request_id=request_id,
                    run_id=run_id,
                    step_id=step_id,
                    state=AxisState.FAULTED,
                    details={"code": timeout_error.code, "message": timeout_error.message},
                )
                return AxisExecutionOutcome.TIMED_OUT, timeout_error
            if self._is_action_complete(action, snapshot, expected_target):
                return AxisExecutionOutcome.SUCCEEDED, None
            time.sleep(config.ACTION_POLL_INTERVAL_S)

    def _capture_snapshot(self, *, request_id: str, stage: str, write_artifact: bool) -> tuple[AxisSnapshot, Optional[str]]:
        with self._state_lock:
            raw = self._read_backend_status()
            self._connected = bool(raw.get("connected", False))
            controller_homed = bool(raw.get("controller_homed", False))
            motion_position_adopted = bool(raw.get("motion_position_adopted", False))
            if controller_homed:
                self._is_homed = True
            fault = self._current_fault_from_raw(raw)
            if fault is None and controller_homed and motion_position_adopted and not self._explicit_homing_required:
                self._force_homing_required = False
            state = self._derive_state(raw=raw, fault=fault)
            snapshot = AxisSnapshot(
                axis_id=self.axis_id,
                provider_mode=self.mode,
                state=state,
                is_homed=self._is_homed and not self._force_homing_required,
                controller_homed=controller_homed,
                drive_ready=bool(raw.get("drive_ready", False)),
                position_mm=self._from_controller_coordinate(float(raw.get("position_mm", 0.0))),
                target_position_mm=self._from_controller_coordinate(float(raw.get("target_position_mm", raw.get("position_mm", 0.0)))),
                velocity_mm_s=self._from_controller_coordinate(float(raw.get("velocity_mm_s", 0.0))),
                fault_code=fault.code if fault is not None else None,
                fault_details=dict(raw.get("fault_details", {})),
                limit_state=LimitState(
                    positive_limit=bool(raw.get("negative_limit" if self._motion_axis_inverted else "positive_limit", False)),
                    negative_limit=bool(raw.get("positive_limit" if self._motion_axis_inverted else "negative_limit", False)),
                ),
                status_message=(fault.message if fault is not None else raw.get("status_message")) or self._default_message(state),
                home_status=str(raw.get("home_status") or "") or None,
                motion_status=str(raw.get("motion_status") or "") or None,
                supervisor_state=str(raw.get("supervisor_state") or "") or None,
                home_done_latched=bool(raw.get("home_done_latched", controller_homed)),
                motion_position_adopted=motion_position_adopted,
                permit_home_drive_enable=bool(raw.get("permit_home_drive_enable", False)),
                permit_motion_drive_enable=bool(raw.get("permit_motion_drive_enable", False)),
                interlock_fault=bool(raw.get("interlock_fault", False)),
                motion_busy=bool(raw.get("motion_busy", raw.get("moving", False))),
                motion_error=bool(raw.get("motion_error", False)),
                motion_error_id=int(raw.get("motion_error_id", 0) or 0),
                motion_axis_inverted=self._motion_axis_inverted,
            )
            self._last_snapshot = snapshot
        snapshot_ref = self.artifacts.write_snapshot(request_id=request_id, stage=stage, snapshot=snapshot) if write_artifact else None
        return snapshot, snapshot_ref

    def _motion_polarity(self) -> int:
        return -1 if self._motion_axis_inverted else 1

    def _to_controller_coordinate(self, value_mm: float) -> float:
        return float(value_mm) * self._motion_polarity()

    def _from_controller_coordinate(self, value_mm: float) -> float:
        return float(value_mm) * self._motion_polarity()

    def _derive_state(self, *, raw: Dict[str, object], fault: Optional[ProviderError]) -> AxisState:
        if not raw.get("connected", False):
            return AxisState.DISCONNECTED
        if fault is not None:
            return AxisState.FAULTED
        if self._recovering:
            return AxisState.RECOVERING
        if self._raw_indicates_active_motion(raw):
            return AxisState.MOVING
        if self._stop_requested:
            return AxisState.STOPPED
        if self._force_homing_required or not self._is_homed:
            return AxisState.HOMING_REQUIRED
        return AxisState.IDLE

    def _raw_indicates_active_motion(self, raw: Dict[str, object]) -> bool:
        if not raw.get("moving", False):
            return False
        motion_status = str(raw.get("motion_status") or "")
        if motion_status in {"MOTION_MOVE_ABS", "MOTION_JOG"}:
            return True
        try:
            velocity_mm_s = abs(float(raw.get("velocity_mm_s") or 0.0))
        except (TypeError, ValueError):
            velocity_mm_s = 0.0
        if velocity_mm_s > config.MOTION_ACTIVE_VELOCITY_THRESHOLD_MM_S:
            return True
        disabled_stop_busy = (
            raw.get("motion_busy", False)
            and not raw.get("drive_ready", False)
            and not raw.get("permit_motion_drive_enable", False)
            and velocity_mm_s <= config.MOTION_ACTIVE_VELOCITY_THRESHOLD_MM_S
        )
        if disabled_stop_busy:
            return False
        return False

    def _validate_action_model(self, action: AxisAction, snapshot: AxisSnapshot) -> ValidationResult:
        errors = []
        warnings = []
        if action.axis_id != self.axis_id:
            errors.append(
                self._error(
                    "UNKNOWN_AXIS_ID",
                    "axis_id does not match the configured provider axis",
                    details={"expected_axis_id": self.axis_id, "received_axis_id": action.axis_id},
                    suggested_recovery=["Use the axis_id returned by capabilities()."],
                )
            )
        if snapshot.state == AxisState.DISCONNECTED:
            errors.append(
                self._error(
                    "ADS_NOT_CONNECTED",
                    "Provider is not connected to TwinCAT/ADS",
                    retryable=True,
                    suggested_recovery=["Reconnect the provider before running motion."],
                )
            )
        if snapshot.state == AxisState.FAULTED:
            errors.append(
                self._error(
                    "AXIS_FAULTED",
                    snapshot.status_message or "Axis is faulted and must be recovered before motion",
                    details={
                        "fault_code": snapshot.fault_code,
                        "fault_details": snapshot.fault_details,
                    },
                    suggested_recovery=["Run recover() and then home() before retrying."],
                )
            )
        if snapshot.state == AxisState.STOPPED:
            errors.append(
                self._error(
                    "ACTION_REJECTED_IN_STATE",
                    "Axis is stopped and requires recover() before new motion",
                    suggested_recovery=["Run recover() before retrying motion."],
                )
            )
        if action.velocity_mm_s > config.MAX_VELOCITY or action.accel_mm_s2 > config.MAX_ACCELERATION:
            errors.append(
                self._error(
                    "INVALID_MOTION_PROFILE",
                    "Requested velocity or acceleration exceeds configured limits",
                    details={"velocity_mm_s": action.velocity_mm_s, "accel_mm_s2": action.accel_mm_s2},
                    suggested_recovery=["Clamp the motion profile to configured limits."],
                )
            )
        if action.action_type != AxisActionType.HOME:
            if action.requires_homed and (self._force_homing_required or not snapshot.is_homed):
                errors.append(
                    self._error(
                        "HOMING_REQUIRED",
                        "Axis must be homed before motion",
                        details={"next_step": "Use Home Axis or provider.home(); Move To 0 does not perform homing."},
                        suggested_recovery=[
                            "Run home() using Home Axis before retrying motion.",
                            "Move To 0 does not perform homing.",
                        ],
                    )
                )
            elif not snapshot.permit_motion_drive_enable:
                errors.append(
                    self._error(
                        "MOTION_ENABLE_REQUIRED",
                        "Motion enable must be active before Move or Jog commands",
                        details={"permit_motion_drive_enable": snapshot.permit_motion_drive_enable},
                        suggested_recovery=["Run Motion Enable and verify it is active before retrying motion."],
                    )
                )
            target_position = self._expected_target_position(action, snapshot.position_mm)
            if target_position < config.MIN_POSITION or target_position > config.MAX_POSITION:
                errors.append(
                    self._error(
                        "TARGET_OUT_OF_RANGE",
                        "target_position_mm exceeds configured travel range",
                        details={"target_position_mm": target_position},
                        suggested_recovery=["Use a target inside the configured travel range."],
                    )
                )
        if action.timeout_ms < 100:
            warnings.append(
                self._error(
                    "LOW_TIMEOUT",
                    "timeout_ms is very small and may cause spurious timeouts",
                    retryable=True,
                    details={"timeout_ms": action.timeout_ms},
                )
            )
        return ValidationResult(valid=not errors, errors=errors, warnings=warnings)

    def _dispatch_action(self, action: AxisAction) -> bool:
        if action.action_type == AxisActionType.MOVE_TO:
            return self._move_to(self._to_controller_coordinate(action.target_position_mm or 0.0))
        if action.action_type == AxisActionType.MOVE_BY:
            return self._move_by(self._to_controller_coordinate(action.target_position_mm or 0.0))
        return self._home()

    def _is_action_complete(self, action: AxisAction, snapshot: AxisSnapshot, expected_target: float) -> bool:
        if snapshot.state == AxisState.MOVING:
            return False
        if action.action_type == AxisActionType.HOME:
            return self._is_homed and abs(snapshot.position_mm - config.HOME_POSITION_MM) <= action.tolerance_mm
        return abs(snapshot.position_mm - expected_target) <= action.tolerance_mm

    def _expected_target_position(self, action: AxisAction, current_position_mm: float) -> float:
        if action.action_type == AxisActionType.MOVE_TO:
            return float(action.target_position_mm or 0.0)
        if action.action_type == AxisActionType.MOVE_BY:
            return current_position_mm + float(action.target_position_mm or 0.0)
        return config.HOME_POSITION_MM

    def _ensure_connected_if_needed(self) -> None:
        if not self.is_connected and self.auto_connect and not self._manual_disconnect:
            self.connect()

    def _run_jog_command(self, *, request_id: Optional[str], action_name: str, backend) -> Dict[str, object]:
        request_id = request_id or make_id("REQ-AXIS")
        self._ensure_connected_if_needed()
        before = self.current_snapshot()
        if before.controller_homed and before.motion_position_adopted and self._force_homing_required and not self._explicit_homing_required:
            self._force_homing_required = False
            self._explicit_homing_required = False
            before = self.current_snapshot()
        error: Optional[ProviderError] = None
        if before.state == AxisState.DISCONNECTED:
            error = self._error("ADS_NOT_CONNECTED", "Provider is not connected to TwinCAT/ADS", retryable=True)
        elif before.state == AxisState.FAULTED:
            error = self._current_fault(before) or self._error("AXIS_FAULTED", "Axis is faulted")
        elif not before.is_homed:
            error = self._error("HOMING_REQUIRED", "Axis must be homed before jog")
        elif not before.permit_motion_drive_enable:
            error = self._error(
                "MOTION_ENABLE_REQUIRED",
                "Motion enable must be active before jog",
                suggested_recovery=["Run Motion Enable and verify it is active before retrying jog."],
            )
        if error is not None:
            return {
                "request_id": request_id,
                "status": "completed",
                "result": {
                    "outcome": AxisExecutionOutcome.REJECTED.value,
                    "state_after": before.state.value,
                    "error": model_to_data(error),
                },
            }
        ok = backend()
        after = self.current_snapshot()
        return {
            "request_id": request_id,
            "status": "completed",
            "result": {
                "outcome": "TRIGGERED" if ok else AxisExecutionOutcome.FAILED.value,
                "action": action_name,
                "state_after": after.state.value,
                "snapshot": model_to_data(after),
            },
        }

    def _current_fault(self, snapshot: AxisSnapshot) -> Optional[ProviderError]:
        if self._fault_override is not None:
            return self._fault_override
        if snapshot.fault_code is None:
            return None
        return self._error(
            snapshot.fault_code,
            snapshot.status_message or "Axis fault detected",
            details=dict(snapshot.fault_details),
            suggested_recovery=["Run recover() and home() before retrying motion."],
        )

    def _current_fault_from_raw(self, raw: Dict[str, object]) -> Optional[ProviderError]:
        if self._fault_override is not None:
            return self._fault_override
        if raw.get("fault_present"):
            return self._error(
                "AXIS_FAULTED",
                str(raw.get("fault_message") or "Axis fault detected"),
                details=dict(raw.get("fault_details", {})),
                suggested_recovery=["Run recover() and home() before retrying motion."],
            )
        return None

    def _is_nc_encoder_io_error_17510(self, snapshot: AxisSnapshot, nc_diagnostics: Dict[str, object]) -> bool:
        return any(
            self._as_int(value) == config.NC_ENCODER_IO_ERROR_ID
            for value in (
                snapshot.motion_error_id,
                snapshot.fault_details.get("motion_error_id"),
                snapshot.fault_details.get("axis_error_id"),
                snapshot.fault_details.get("nc_axis_error_id"),
                nc_diagnostics.get("axis_error_id"),
            )
        )

    def _recover_result_details(
        self,
        *,
        before_snapshot: AxisSnapshot,
        after_snapshot: AxisSnapshot,
        before_nc_diagnostics: Dict[str, object],
        after_nc_diagnostics: Dict[str, object],
        is_17510_recovery: bool,
    ) -> Dict[str, object]:
        if not is_17510_recovery:
            return {"recovery_strategy": "GENERIC_FAULT_RESET"}
        position_delta_mm = after_snapshot.position_mm - before_snapshot.position_mm
        velocity_stopped = abs(after_snapshot.velocity_mm_s) <= config.MOTION_ACTIVE_VELOCITY_THRESHOLD_MM_S
        return {
            "recovery_strategy": "NC_ENCODER_IO_ERROR_17510",
            "requires_rehome": True,
            "resume_allowed": False,
            "position_trusted": False,
            "position_delta_mm": position_delta_mm,
            "position_within_trust_tolerance": abs(position_delta_mm) <= config.NC_RECOVER_POSITION_TRUST_TOLERANCE_MM,
            "velocity_stopped": velocity_stopped,
            "diagnostics_available": bool(before_nc_diagnostics.get("available") or after_nc_diagnostics.get("available")),
            "nc_diagnostics_before": before_nc_diagnostics,
            "nc_diagnostics_after": after_nc_diagnostics,
        }

    def _as_int(self, value: object) -> Optional[int]:
        try:
            return int(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    def _effective_timeout_ms(self, action: AxisAction, current_position_mm: float, expected_target: float) -> int:
        if action.action_type == AxisActionType.HOME:
            return action.timeout_ms
        if action.timeout_ms < config.DEFAULT_TIMEOUT_MS:
            return action.timeout_ms
        return max(action.timeout_ms, self._recommended_timeout_ms(action, current_position_mm, expected_target))

    def _recommended_timeout_ms(self, action: AxisAction, current_position_mm: float, expected_target: float) -> int:
        if action.velocity_mm_s <= 0:
            return action.timeout_ms
        distance_mm = self._motion_distance_mm(action, current_position_mm, expected_target)
        travel_ms = (distance_mm / action.velocity_mm_s) * 1000.0
        return int(ceil((travel_ms * config.ACTION_TIMEOUT_SAFETY_FACTOR) + config.ACTION_TIMEOUT_BUFFER_MS))

    def _motion_distance_mm(self, action: AxisAction, current_position_mm: float, expected_target: float) -> float:
        if action.action_type == AxisActionType.MOVE_BY:
            return abs(float(action.target_position_mm or 0.0))
        return abs(expected_target - current_position_mm)

    def _recover_error(self, snapshot: AxisSnapshot, *, backend_triggered: bool) -> ProviderError:
        if not backend_triggered:
            return self._error(
                "RECOVER_REJECTED",
                "Recover command could not be sent to the controller",
                retryable=True,
                details={
                    "fault_code": snapshot.fault_code,
                    "fault_details": snapshot.fault_details,
                },
                suggested_recovery=["Verify ADS connectivity and PLC control bits before retrying recover()."],
            )
        return self._error(
            "RECOVER_NOT_CLEARED",
            snapshot.status_message or "Axis fault is still present after recover",
            retryable=True,
            details={
                "fault_code": snapshot.fault_code,
                "fault_details": snapshot.fault_details,
                "home_status": snapshot.home_status,
                "drive_ready": snapshot.drive_ready,
                "controller_homed": snapshot.controller_homed,
            },
            suggested_recovery=["Inspect PLC fault bits, then run recover() and home() again."],
        )

    def _write_execution_record(
        self,
        *,
        execution_id: str,
        request_id: str,
        run_id: str,
        step_id: str,
        action_id: str,
        requested_action: Dict[str, object],
        started_at,
        outcome: AxisExecutionOutcome,
        final_snapshot: AxisSnapshot,
        error: Optional[ProviderError],
        snapshot_refs: Iterable[str],
    ) -> str:
        record = AxisExecutionRecord(
            request_id=request_id,
            run_id=run_id,
            step_id=step_id,
            action_id=action_id,
            provider=self.provider_id,
            mode=self.mode,
            requested_action=requested_action,
            started_at=started_at,
            ended_at=utc_now(),
            outcome=outcome,
            final_position_mm=final_snapshot.position_mm,
            error=error,
            snapshot_refs=list(snapshot_refs),
        )
        return self.artifacts.write_execution_record(execution_id=execution_id, record=record)

    def _emit_event(
        self,
        event_type: str,
        *,
        request_id: str,
        state: AxisState,
        details: Dict[str, object],
        run_id: Optional[str] = None,
        step_id: Optional[str] = None,
    ) -> str:
        event = StructuredAxisEvent(
            event_type=event_type,
            provider=self.provider_id,
            axis_id=self.axis_id,
            mode=self.mode,
            request_id=request_id,
            run_id=run_id,
            step_id=step_id,
            state=state,
            details=details,
        )
        return self.artifacts.append_event(event)

    def _error(
        self,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        details: Optional[Dict[str, object]] = None,
        suggested_recovery: Optional[list[str]] = None,
    ) -> ProviderError:
        return ProviderError(
            code=code,
            retryable=retryable,
            message=message,
            details=details or {},
            suggested_recovery=suggested_recovery or [],
        )

    def _coerce_action(self, axis_action: AxisAction | Dict[str, object]) -> AxisAction:
        return axis_action if isinstance(axis_action, AxisAction) else AxisAction.model_validate(axis_action)

    def _default_message(self, state: AxisState) -> str:
        messages = {
            AxisState.DISCONNECTED: "Provider not connected",
            AxisState.FAULTED: "Axis fault detected",
            AxisState.HOMING_REQUIRED: "Axis must be homed before motion",
            AxisState.IDLE: "Provider ready",
            AxisState.MOVING: "Axis moving",
            AxisState.STOPPED: "Axis stopped, recover() required",
            AxisState.RECOVERING: "Axis recovering",
        }
        return messages[state]

    @abstractmethod
    def _read_backend_status(self) -> Dict[str, object]:
        raise NotImplementedError

    @abstractmethod
    def _connect_backend(self) -> bool:
        raise NotImplementedError

    @abstractmethod
    def _disconnect_backend(self) -> bool:
        raise NotImplementedError

    @abstractmethod
    def _apply_motion_profile(self, velocity_mm_s: float, accel_mm_s2: float, decel_mm_s2: float, stop_decel_mm_s2: float) -> bool:
        raise NotImplementedError

    @abstractmethod
    def _set_home_speed(self, speed_mm_s: float) -> bool:
        raise NotImplementedError

    @abstractmethod
    def _set_system_enable(self, enabled: bool) -> bool:
        raise NotImplementedError

    @abstractmethod
    def _set_motion_enable(self, enabled: bool) -> bool:
        raise NotImplementedError

    @abstractmethod
    def _set_home_adopt_position(self, position_mm: float) -> bool:
        raise NotImplementedError

    @abstractmethod
    def _move_to(self, target_position_mm: float) -> bool:
        raise NotImplementedError

    @abstractmethod
    def _move_by(self, delta_position_mm: float) -> bool:
        raise NotImplementedError

    @abstractmethod
    def _home(self) -> bool:
        raise NotImplementedError

    @abstractmethod
    def _stop_backend(self) -> bool:
        raise NotImplementedError

    @abstractmethod
    def _jog_positive_backend(self) -> bool:
        raise NotImplementedError

    @abstractmethod
    def _jog_negative_backend(self) -> bool:
        raise NotImplementedError

    @abstractmethod
    def _stop_jog_backend(self) -> bool:
        raise NotImplementedError

    @abstractmethod
    def _emergency_stop_backend(self) -> bool:
        raise NotImplementedError

    @abstractmethod
    def _recover_backend(self) -> bool:
        raise NotImplementedError

    @abstractmethod
    def _enable_axis(self) -> bool:
        raise NotImplementedError

    @abstractmethod
    def _disable_axis(self) -> bool:
        raise NotImplementedError

    @abstractmethod
    def _reset_fault(self) -> bool:
        raise NotImplementedError

    @abstractmethod
    def _clear_emergency_stop(self) -> bool:
        raise NotImplementedError

    @abstractmethod
    def _set_zero_point(self) -> bool:
        raise NotImplementedError

    @abstractmethod
    def _capture_supervisor_diagnostics_backend(self) -> Dict[str, object]:
        raise NotImplementedError

    @abstractmethod
    def _capture_nc_diagnostics_backend(self) -> Dict[str, object]:
        raise NotImplementedError

    def _configure_live_connection(self, ams_netid: str, port: int, target_ip: Optional[str] = None) -> None:
        del ams_netid, port, target_ip

    def _inject_fault_backend(self, fault: ProviderError) -> None:
        del fault


class LiveAxisProvider(BaseAxisProvider):
    """Provider that sends commands to TwinCAT over ADS."""

    def __init__(
        self,
        controller: Optional[TwinCatSupervisorController] = None,
        *,
        artifact_root: Path | str = config.ARTIFACT_ROOT,
        auto_connect: bool = True,
    ) -> None:
        super().__init__(AxisProviderMode.LIVE, artifact_root=artifact_root, auto_connect=auto_connect)
        self.controller = controller or TwinCatSupervisorController()

    def _configure_live_connection(self, ams_netid: str, port: int, target_ip: Optional[str] = None) -> None:
        self.controller.configure(ams_netid, port, target_ip)

    def _read_backend_status(self) -> Dict[str, object]:
        return self.controller.read_feedback()

    def _connect_backend(self) -> bool:
        connected = self.controller.connect()
        if connected:
            self.controller.set_motion_params(
                self._configured_velocity,
                self._configured_acceleration,
                self._configured_deceleration,
                self._configured_stop_deceleration,
            )
            self.controller.set_home_speed(self._configured_home_speed)
        return connected

    def _disconnect_backend(self) -> bool:
        return self.controller.disconnect()

    def _apply_motion_profile(self, velocity_mm_s: float, accel_mm_s2: float, decel_mm_s2: float, stop_decel_mm_s2: float) -> bool:
        return self.controller.set_motion_params(velocity_mm_s, accel_mm_s2, decel_mm_s2, stop_decel_mm_s2)

    def _set_home_speed(self, speed_mm_s: float) -> bool:
        return self.controller.set_home_speed(speed_mm_s)

    def _set_system_enable(self, enabled: bool) -> bool:
        return self.controller.set_system_enable(enabled)

    def _set_motion_enable(self, enabled: bool) -> bool:
        return self.controller.set_motion_enable(enabled)

    def _set_home_adopt_position(self, position_mm: float) -> bool:
        return self.controller.set_home_adopt_position(position_mm)

    def _move_to(self, target_position_mm: float) -> bool:
        return self.controller.move_to_position(target_position_mm)

    def _move_by(self, delta_position_mm: float) -> bool:
        return self.controller.move_relative(delta_position_mm)

    def _home(self) -> bool:
        return self.controller.go_home()

    def _stop_backend(self) -> bool:
        return self.controller.stop_motion()

    def _jog_positive_backend(self) -> bool:
        return self.controller.jog_positive()

    def _jog_negative_backend(self) -> bool:
        return self.controller.jog_negative()

    def _stop_jog_backend(self) -> bool:
        return self.controller.stop_jog()

    def _emergency_stop_backend(self) -> bool:
        return self.controller.emergency_stop()

    def _recover_backend(self) -> bool:
        estop_cleared = self.controller.clear_emergency_stop()
        reset_sent = self.controller.reset_error()
        return estop_cleared and reset_sent

    def _enable_axis(self) -> bool:
        return self.controller.enable_axis()

    def _disable_axis(self) -> bool:
        return self.controller.disable_axis()

    def _reset_fault(self) -> bool:
        return self.controller.reset_error()

    def _clear_emergency_stop(self) -> bool:
        return self.controller.clear_emergency_stop()

    def _set_zero_point(self) -> bool:
        return self.controller.set_zero_point()

    def _capture_supervisor_diagnostics_backend(self) -> Dict[str, object]:
        return self.controller.read_supervisor_diagnostics()

    def _capture_nc_diagnostics_backend(self) -> Dict[str, object]:
        return self.controller.read_nc_diagnostics()


class SimAxisProvider(BaseAxisProvider):
    """Provider backed by an internal deterministic motion simulation."""

    def __init__(self, *, artifact_root: Path | str = config.ARTIFACT_ROOT, auto_connect: bool = True) -> None:
        super().__init__(AxisProviderMode.SIM, artifact_root=artifact_root, auto_connect=auto_connect)
        self._position_mm = 0.0
        self._target_position_mm = 0.0
        self._velocity_mm_s = 0.0
        self._motion: Optional[Dict[str, object]] = None
        self._jog_direction: Optional[int] = None
        self._jog_last_update = time.monotonic()
        self._status_message = "Simulation ready"

    def _connect_backend(self) -> bool:
        self._connected = True
        self._status_message = "Simulation connected"
        return True

    def _disconnect_backend(self) -> bool:
        self._connected = False
        self._motion = None
        self._jog_direction = None
        self._velocity_mm_s = 0.0
        self._status_message = "Simulation disconnected"
        return True

    def _apply_motion_profile(self, velocity_mm_s: float, accel_mm_s2: float, decel_mm_s2: float, stop_decel_mm_s2: float) -> bool:
        del accel_mm_s2, decel_mm_s2
        self._configured_stop_deceleration = stop_decel_mm_s2
        self._configured_velocity = velocity_mm_s
        return True

    def _set_home_speed(self, speed_mm_s: float) -> bool:
        self._configured_home_speed = speed_mm_s
        return True

    def _set_system_enable(self, enabled: bool) -> bool:
        self._system_enabled = enabled
        if not enabled:
            self._motion_enabled = False
            self._jog_direction = None
            self._motion = None
            self._velocity_mm_s = 0.0
            self._status_message = "Simulation system disabled"
        else:
            self._status_message = "Simulation system enabled"
        return True

    def _set_motion_enable(self, enabled: bool) -> bool:
        self._motion_enabled = enabled
        self._status_message = "Simulation motion enabled" if enabled else "Simulation motion disabled"
        return True

    def _set_home_adopt_position(self, position_mm: float) -> bool:
        self._home_adopt_position = position_mm
        return True

    def _move_to(self, target_position_mm: float) -> bool:
        return self._start_motion(target_position_mm, velocity_mm_s=self._configured_velocity, controller_homed=self._is_homed)

    def _move_by(self, delta_position_mm: float) -> bool:
        return self._start_motion(self._position_mm + delta_position_mm, velocity_mm_s=self._configured_velocity, controller_homed=self._is_homed)

    def _home(self) -> bool:
        self._status_message = "Simulation homing"
        return self._start_motion(self._home_adopt_position, velocity_mm_s=self._configured_home_speed, controller_homed=True)

    def _stop_backend(self) -> bool:
        self._motion = None
        self._jog_direction = None
        self._velocity_mm_s = 0.0
        self._status_message = "Simulation stopped"
        return True

    def _jog_positive_backend(self) -> bool:
        return self._start_jog(1)

    def _jog_negative_backend(self) -> bool:
        return self._start_jog(-1)

    def _stop_jog_backend(self) -> bool:
        self._update_motion_state()
        self._jog_direction = None
        self._velocity_mm_s = 0.0
        self._status_message = "Simulation jog stopped"
        return True

    def _emergency_stop_backend(self) -> bool:
        self._motion = None
        self._jog_direction = None
        self._velocity_mm_s = 0.0
        self._status_message = "Simulation emergency stop active"
        return True

    def _recover_backend(self) -> bool:
        self._motion = None
        self._jog_direction = None
        self._velocity_mm_s = 0.0
        self._status_message = "Simulation recovered"
        return True

    def _enable_axis(self) -> bool:
        return True

    def _disable_axis(self) -> bool:
        return True

    def _reset_fault(self) -> bool:
        self._fault_override = None
        return True

    def _clear_emergency_stop(self) -> bool:
        self._stop_requested = False
        self._status_message = "Simulation emergency stop cleared"
        return True

    def _set_zero_point(self) -> bool:
        self._position_mm = 0.0
        self._target_position_mm = 0.0
        self._home_adopt_position = config.HOME_POSITION_MM
        self._status_message = "Simulation zero point updated"
        return True

    def _capture_supervisor_diagnostics_backend(self) -> Dict[str, object]:
        status = self._read_backend_status()
        return {
            "connected": self._connected,
            "control": {
                "g_bReqSystemEnable": self._system_enabled,
                "g_bReqMotionEnable": self._motion_enabled,
                "g_bReqJogPositive": self._jog_direction == 1,
                "g_bReqJogNegative": self._jog_direction == -1,
                "g_rHomeAdoptPosition": self._home_adopt_position,
                "g_rMoveVelocity": self._configured_velocity,
                "g_rJogVelocity": self._configured_velocity,
                "g_rAcceleration": self._configured_acceleration,
                "g_rDeceleration": self._configured_deceleration,
                "g_rStopDeceleration": self._configured_stop_deceleration,
            },
            "status": {
                "g_sSupervisorState": status["supervisor_state"],
                "g_sMotionStatus": status["motion_status"],
                "g_bHomeDoneLatched": status["home_done_latched"],
                "g_bMotionPositionAdopted": status["motion_position_adopted"],
                "g_bMotionBusy": status["motion_busy"],
                "g_bMotionError": status["motion_error"],
            },
        }

    def _capture_nc_diagnostics_backend(self) -> Dict[str, object]:
        fault_details = self._fault_override.details if self._fault_override else {}
        axis_error_id = int(fault_details.get("axis_error_id") or fault_details.get("motion_error_id") or 0)
        return {
            "available": True,
            "connected": self._connected,
            "state_dword": 0,
            "axis_error_id": axis_error_id,
            "axis_state": 0,
            "homing_state": 0,
            "state_flags": {
                "homed": self._is_homed,
                "not_moving": self._motion is None and self._jog_direction is None,
                "io_data_invalid": axis_error_id == config.NC_ENCODER_IO_ERROR_ID,
                "error": self._fault_override is not None,
            },
        }

    def _inject_fault_backend(self, fault: ProviderError) -> None:
        self._motion = None
        self._velocity_mm_s = 0.0
        self._status_message = fault.message

    def _read_backend_status(self) -> Dict[str, object]:
        self._update_motion_state()
        fault_present = self._fault_override is not None
        supervisor_state = "IDLE"
        if self._system_enabled and self._is_homed and self._motion_enabled:
            supervisor_state = "MOTION_READY"
        elif self._system_enabled and not self._is_homed:
            supervisor_state = "IDLE"
        motion_status = "MOTION_JOG" if self._jog_direction is not None else ("MOTION_READY" if self._is_homed else "MOTION_DISABLED")
        moving = self._motion is not None or self._jog_direction is not None
        return {
            "connected": self._connected,
            "position_mm": self._position_mm,
            "target_position_mm": self._target_position_mm,
            "velocity_mm_s": self._velocity_mm_s,
            "drive_ready": self._connected and not fault_present,
            "moving": moving,
            "movement_done": not moving and self._connected,
            "command_aborted": self._stop_requested,
            "controller_homed": self._is_homed,
            "fault_present": fault_present,
            "fault_details": self._fault_override.details if self._fault_override else {},
            "fault_message": self._fault_override.message if self._fault_override else "",
            "status_message": self._status_message,
            "home_status": "Home complete" if self._is_homed else "Home required",
            "motion_status": motion_status,
            "supervisor_state": supervisor_state,
            "home_done_latched": self._is_homed,
            "motion_position_adopted": self._is_homed,
            "permit_home_drive_enable": False,
            "permit_motion_drive_enable": self._system_enabled and self._motion_enabled,
            "interlock_fault": False,
            "motion_busy": moving,
            "motion_error": False,
            "motion_error_id": 0,
            "positive_limit": self._position_mm >= config.MAX_POSITION,
            "negative_limit": self._position_mm <= config.MIN_POSITION,
        }

    def _start_jog(self, direction: int) -> bool:
        if not self._connected or not self._is_homed:
            return False
        self._update_motion_state()
        self._motion = None
        self._jog_direction = direction
        self._jog_last_update = time.monotonic()
        self._velocity_mm_s = self._configured_velocity * direction
        self._status_message = "Simulation jog positive" if direction > 0 else "Simulation jog negative"
        return True

    def _start_motion(self, target_position_mm: float, *, velocity_mm_s: float, controller_homed: bool) -> bool:
        if not self._connected or velocity_mm_s <= 0:
            return False
        travel = abs(target_position_mm - self._position_mm)
        duration_s = 0.0 if travel == 0 else travel / velocity_mm_s
        self._target_position_mm = target_position_mm
        self._motion = {
            "start_position_mm": self._position_mm,
            "target_position_mm": target_position_mm,
            "start_monotonic": time.monotonic(),
            "duration_s": duration_s,
            "velocity_mm_s": velocity_mm_s,
            "controller_homed": controller_homed,
        }
        self._status_message = f"Simulation moving to {target_position_mm:.3f} mm"
        if duration_s == 0.0:
            self._complete_motion(target_position_mm, controller_homed=controller_homed)
        return True

    def _update_motion_state(self) -> None:
        if self._jog_direction is not None:
            now = time.monotonic()
            elapsed_s = now - self._jog_last_update
            self._position_mm += self._configured_velocity * self._jog_direction * elapsed_s
            self._target_position_mm = self._position_mm
            self._velocity_mm_s = self._configured_velocity * self._jog_direction
            self._jog_last_update = now
            return
        if self._motion is None:
            return
        duration_s = float(self._motion["duration_s"])
        if duration_s == 0.0:
            self._complete_motion(float(self._motion["target_position_mm"]), controller_homed=bool(self._motion["controller_homed"]))
            return
        elapsed_s = time.monotonic() - float(self._motion["start_monotonic"])
        progress = min(1.0, elapsed_s / duration_s)
        start = float(self._motion["start_position_mm"])
        target = float(self._motion["target_position_mm"])
        self._position_mm = start + ((target - start) * progress)
        self._velocity_mm_s = 0.0 if progress >= 1.0 else float(self._motion["velocity_mm_s"])
        if progress >= 1.0:
            self._complete_motion(target, controller_homed=bool(self._motion["controller_homed"]))

    def _complete_motion(self, target_position_mm: float, *, controller_homed: bool) -> None:
        self._position_mm = target_position_mm
        self._target_position_mm = target_position_mm
        self._velocity_mm_s = 0.0
        self._motion = None
        self._jog_direction = None
        self._is_homed = controller_homed or (target_position_mm == config.HOME_POSITION_MM)
        self._status_message = f"Simulation reached {target_position_mm:.3f} mm"


def create_provider(
    mode: AxisProviderMode | str = config.DEFAULT_PROVIDER_MODE,
    *,
    artifact_root: Path | str = config.ARTIFACT_ROOT,
    auto_connect: bool = True,
) -> BaseAxisProvider:
    parsed_mode = AxisProviderMode(mode)
    if parsed_mode == AxisProviderMode.LIVE:
        return LiveAxisProvider(artifact_root=artifact_root, auto_connect=auto_connect)
    return SimAxisProvider(artifact_root=artifact_root, auto_connect=auto_connect)
