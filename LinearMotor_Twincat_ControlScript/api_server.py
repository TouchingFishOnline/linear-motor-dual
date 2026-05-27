# -*- coding: utf-8 -*-
"""FastAPI surface for the linear motor provider."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

import config
from axis_models import AxisAction, AxisProviderMode, RoundTripRequest, make_id, model_to_data
from axis_provider import BaseAxisProvider, create_provider


class RequestBase(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: Optional[str] = None


class ValidateAxisActionRequest(RequestBase):
    axis_action: AxisAction


class ConnectRequest(RequestBase):
    mode: Optional[AxisProviderMode] = None
    ams_netid: Optional[str] = None
    target_ip: Optional[str] = None
    port: Optional[int] = None


class RunAxisActionRequest(RequestBase):
    run_id: Optional[str] = None
    step_id: Optional[str] = None
    axis_action: AxisAction


class HomeRequest(RequestBase):
    pass


class StopRequest(RequestBase):
    pass


class RecoverRequest(RequestBase):
    pass


class EnableRequest(RequestBase):
    enabled: bool


class SetMotionProfileRequest(RequestBase):
    velocity_mm_s: float = Field(gt=0)
    accel_mm_s2: float = Field(gt=0)
    decel_mm_s2: float = Field(gt=0)
    stop_decel_mm_s2: Optional[float] = Field(default=None, gt=0)


class MotionPolarityRequest(RequestBase):
    inverted: bool


class SetHomeAdoptPositionRequest(RequestBase):
    position_mm: float


class EmergencyStopRequest(RequestBase):
    pass


class ClearEmergencyStopRequest(RequestBase):
    pass


class RunRoundTripRequest(RequestBase):
    run_id: Optional[str] = None
    step_id: Optional[str] = None
    round_trip_request: RoundTripRequest


class FaultInjectionRequest(RequestBase):
    code: str = Field(default="AXIS_FAULTED")
    message: str = Field(default="Injected fault")
    retryable: bool = False


def build_provider_from_env() -> BaseAxisProvider:
    mode = os.getenv("LINEAR_AXIS_MODE", config.DEFAULT_PROVIDER_MODE)
    artifact_root = os.getenv("LINEAR_AXIS_ARTIFACT_ROOT", str(config.ARTIFACT_ROOT))
    auto_connect = os.getenv("LINEAR_AXIS_AUTO_CONNECT", "true").lower() != "false"
    provider = create_provider(mode=mode, artifact_root=artifact_root, auto_connect=auto_connect)
    if provider.mode == AxisProviderMode.LIVE:
        ams_netid = os.getenv("LINEAR_AXIS_AMS_NETID", config.PLC_AMS_NETID)
        target_ip = os.getenv("LINEAR_AXIS_TARGET_IP", config.PLC_TARGET_IP) or None
        port = int(os.getenv("LINEAR_AXIS_AMS_PORT", str(config.PLC_PORT)))
        provider.configure_live_connection(ams_netid, port, target_ip=target_ip)
    return provider


def resolve_server_config(environ: Optional[dict[str, str]] = None) -> dict:
    env = environ or os.environ
    return {
        "host": env.get("LINEAR_AXIS_API_HOST", "0.0.0.0"),
        "port": int(env.get("LINEAR_AXIS_API_PORT", "8000")),
        "log_level": env.get("LINEAR_AXIS_API_LOG_LEVEL", "info"),
    }


def create_app(provider: Optional[BaseAxisProvider] = None) -> FastAPI:
    resolved_provider = provider or build_provider_from_env()
    web_ui_dir = Path(__file__).resolve().parent / "web_ui"
    bilingual_ui_dir = Path(__file__).resolve().parent / "web_ui_bilingual"

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.provider = resolved_provider
        if app.state.provider.auto_connect:
            app.state.provider.connect()
        yield

    app = FastAPI(title="Linear Motor Provider", version="1.0.0", lifespan=lifespan)
    app.state.provider = resolved_provider
    default_ui_path = "/ui-bilingual" if bilingual_ui_dir.exists() else "/ui"

    @app.get("/", include_in_schema=False)
    def get_root() -> RedirectResponse:
        return RedirectResponse(default_ui_path)

    if web_ui_dir.exists():
        app.mount("/ui/assets", StaticFiles(directory=str(web_ui_dir)), name="linear-motor-web-ui-assets")

        @app.get("/ui", include_in_schema=False)
        @app.get("/ui/", include_in_schema=False)
        def get_web_ui() -> FileResponse:
            return FileResponse(web_ui_dir / "index.html")
    if bilingual_ui_dir.exists():
        app.mount(
            "/ui-bilingual/assets",
            StaticFiles(directory=str(bilingual_ui_dir)),
            name="linear-motor-bilingual-web-ui-assets",
        )

        @app.get("/ui-bilingual", include_in_schema=False)
        @app.get("/ui-bilingual/", include_in_schema=False)
        def get_bilingual_web_ui() -> FileResponse:
            return FileResponse(bilingual_ui_dir / "index.html")

    @app.get("/api/v1/capabilities")
    def get_capabilities() -> dict:
        return app.state.provider.capabilities()

    @app.get("/api/v1/health")
    def get_health() -> dict:
        return app.state.provider.health()

    @app.get("/api/v1/snapshot")
    def get_snapshot(request_id: Optional[str] = None) -> dict:
        return app.state.provider.snapshot(request_id=request_id)

    @app.post("/api/v1/connect")
    def connect_provider(payload: ConnectRequest) -> dict:
        request_id = payload.request_id or make_id("REQ-CONNECT")
        provider = app.state.provider
        if payload.mode is not None and payload.mode != provider.mode:
            try:
                provider.disconnect()
            except Exception:
                pass
            provider = create_provider(mode=payload.mode, artifact_root=provider.artifacts.root, auto_connect=False)
            app.state.provider = provider
        if provider.mode == AxisProviderMode.LIVE:
            ams_netid = payload.ams_netid or config.PLC_AMS_NETID
            target_ip = payload.target_ip if payload.target_ip is not None else (config.PLC_TARGET_IP or None)
            port = payload.port or config.PLC_PORT
            provider.configure_live_connection(ams_netid, port, target_ip=target_ip)
        connected = provider.connect()
        snapshot = provider.current_snapshot()
        return {
            "request_id": request_id,
            "status": "completed",
            "result": {
                "connected": connected,
                "snapshot": model_to_data(snapshot),
            },
        }

    @app.post("/api/v1/disconnect")
    def disconnect_provider(payload: RequestBase) -> dict:
        request_id = payload.request_id or make_id("REQ-DISCONNECT")
        disconnected = app.state.provider.disconnect()
        snapshot = app.state.provider.current_snapshot()
        return {
            "request_id": request_id,
            "status": "completed",
            "result": {
                "disconnected": disconnected,
                "snapshot": model_to_data(snapshot),
            },
        }

    @app.get("/api/v1/supervisor-diagnostics")
    def get_supervisor_diagnostics(request_id: Optional[str] = None) -> dict:
        return app.state.provider.capture_supervisor_diagnostics(request_id=request_id)

    @app.get("/api/v1/nc-diagnostics")
    def get_nc_diagnostics(request_id: Optional[str] = None) -> dict:
        return app.state.provider.capture_nc_diagnostics(request_id=request_id)

    def _enable_feedback(provider, snapshot, *, request_id: str, command_symbol: str, requested_enabled: bool, accepted: bool) -> dict:
        diagnostics = provider.capture_supervisor_diagnostics(request_id=f"{request_id}-diag")
        control = diagnostics.get("diagnostics", {}).get("control", {})
        actual_enabled = bool(control.get(command_symbol, False))
        return {
            "enabled": accepted,
            "accepted": accepted,
            "requested_enabled": requested_enabled,
            "actual_enabled": actual_enabled,
            "verified": bool(accepted and actual_enabled == requested_enabled),
            "state_after": snapshot.state.value,
            "is_homed": snapshot.is_homed,
            "controller_homed": snapshot.controller_homed,
            "drive_ready": snapshot.drive_ready,
            "permit_home_drive_enable": snapshot.permit_home_drive_enable,
            "permit_motion_drive_enable": snapshot.permit_motion_drive_enable,
            "motion_status": snapshot.motion_status,
            "supervisor_state": snapshot.supervisor_state,
            "snapshot": model_to_data(snapshot),
        }

    def _as_float(value: object) -> Optional[float]:
        if value is None:
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    def _matches_requested(actual: Optional[float], requested: float) -> bool:
        return actual is not None and abs(actual - requested) <= 1e-6

    @app.post("/api/v1/system-enable")
    def set_system_enable(payload: EnableRequest) -> dict:
        request_id = payload.request_id or make_id("REQ-SYS")
        provider = app.state.provider
        enabled = provider.set_system_enable(payload.enabled)
        snapshot = provider.current_snapshot()
        return {
            "request_id": request_id,
            "status": "completed",
            "result": _enable_feedback(
                provider,
                snapshot,
                request_id=request_id,
                command_symbol="g_bReqSystemEnable",
                requested_enabled=payload.enabled,
                accepted=enabled,
            ),
        }

    @app.post("/api/v1/motion-enable")
    def set_motion_enable(payload: EnableRequest) -> dict:
        request_id = payload.request_id or make_id("REQ-MOTION")
        provider = app.state.provider
        enabled = provider.set_motion_enable(payload.enabled)
        snapshot = provider.current_snapshot()
        result: dict = {
            "request_id": request_id,
            "status": "completed",
            "result": _enable_feedback(
                provider,
                snapshot,
                request_id=request_id,
                command_symbol="g_bReqMotionEnable",
                requested_enabled=payload.enabled,
                accepted=enabled,
            ),
        }
        if payload.enabled and not enabled:
            result["result"]["error"] = {
                "code": "HOMING_REQUIRED",
                "message": "System must be homed before motion enable.",
            }
        return result

    @app.post("/api/v1/set-motion-profile")
    def set_motion_profile(payload: SetMotionProfileRequest) -> dict:
        request_id = payload.request_id or make_id("REQ-PROFILE")
        applied = app.state.provider.set_motion_profile(
            payload.velocity_mm_s,
            payload.accel_mm_s2,
            payload.decel_mm_s2,
            payload.stop_decel_mm_s2,
        )
        diagnostics = app.state.provider.capture_supervisor_diagnostics(request_id=f"{request_id}-diag")
        control = diagnostics.get("diagnostics", {}).get("control", {})
        actual_move_velocity = _as_float(control.get("g_rMoveVelocity"))
        actual_jog_velocity = _as_float(control.get("g_rJogVelocity"))
        return {
            "request_id": request_id,
            "status": "completed",
            "result": {
                "applied": applied,
                "velocity_mm_s": payload.velocity_mm_s,
                "actual_move_velocity_mm_s": actual_move_velocity,
                "actual_jog_velocity_mm_s": actual_jog_velocity,
                "verified": bool(
                    applied
                    and _matches_requested(actual_move_velocity, payload.velocity_mm_s)
                    and _matches_requested(actual_jog_velocity, payload.velocity_mm_s)
                ),
                "accel_mm_s2": payload.accel_mm_s2,
                "decel_mm_s2": payload.decel_mm_s2,
                "stop_decel_mm_s2": payload.stop_decel_mm_s2,
            },
        }

    @app.post("/api/v1/motion-polarity")
    def set_motion_polarity(payload: MotionPolarityRequest) -> dict:
        request_id = payload.request_id or make_id("REQ-POLARITY")
        applied = app.state.provider.set_motion_axis_inverted(payload.inverted)
        snapshot = app.state.provider.current_snapshot()
        result: dict = {
            "request_id": request_id,
            "status": "completed",
            "result": {
                "applied": applied,
                "inverted": snapshot.motion_axis_inverted,
                "requested_inverted": payload.inverted,
                "snapshot": model_to_data(snapshot),
            },
        }
        if not applied:
            result["result"]["error"] = {
                "code": "MOTION_AXIS_POLARITY_SWITCH_REJECTED",
                "message": "Motion axis polarity can only be changed while the axis is not moving or jogging.",
            }
        return result

    @app.post("/api/v1/set-home-adopt-position")
    def set_home_adopt_position(payload: SetHomeAdoptPositionRequest) -> dict:
        request_id = payload.request_id or make_id("REQ-HOME-ADOPT")
        applied = app.state.provider.set_home_adopt_position(payload.position_mm)
        return {
            "request_id": request_id,
            "status": "completed",
            "result": {
                "applied": applied,
                "position_mm": payload.position_mm,
            },
        }

    @app.post("/api/v1/validate-axis-action")
    def validate_axis_action(payload: ValidateAxisActionRequest) -> dict:
        return app.state.provider.validate_axis_action(payload.axis_action, request_id=payload.request_id)

    @app.post("/api/v1/home")
    def home(payload: HomeRequest) -> dict:
        return app.state.provider.home(request_id=payload.request_id)

    @app.post("/api/v1/stop")
    def stop(payload: StopRequest) -> dict:
        return app.state.provider.stop(request_id=payload.request_id)

    @app.post("/api/v1/jog-positive")
    def jog_positive(payload: RequestBase) -> dict:
        return app.state.provider.jog_positive(request_id=payload.request_id)

    @app.post("/api/v1/jog-negative")
    def jog_negative(payload: RequestBase) -> dict:
        return app.state.provider.jog_negative(request_id=payload.request_id)

    @app.post("/api/v1/stop-jog")
    def stop_jog(payload: RequestBase) -> dict:
        return app.state.provider.stop_jog(request_id=payload.request_id)

    @app.post("/api/v1/emergency-stop")
    def emergency_stop(payload: EmergencyStopRequest) -> dict:
        return app.state.provider.emergency_stop(request_id=payload.request_id)

    @app.post("/api/v1/clear-emergency-stop")
    def clear_emergency_stop(payload: ClearEmergencyStopRequest) -> dict:
        request_id = payload.request_id or make_id("REQ-AXIS")
        cleared = app.state.provider.clear_emergency_stop()
        snapshot = app.state.provider.current_snapshot()
        result: dict = {
            "request_id": request_id,
            "status": "completed",
            "result": {
                "cleared": cleared,
                "state_after": snapshot.state.value,
                "snapshot": model_to_data(snapshot),
            },
        }
        if not cleared:
            result["result"]["error"] = {
                "code": "CLEAR_EMERGENCY_STOP_FAILED",
                "message": "Emergency stop could not be cleared",
            }
        return result

    @app.post("/api/v1/recover")
    def recover(payload: RecoverRequest) -> dict:
        return app.state.provider.recover(request_id=payload.request_id)

    @app.post("/api/v1/run-axis-action")
    def run_axis_action(payload: RunAxisActionRequest) -> dict:
        return app.state.provider.run_axis_action(
            payload.axis_action,
            request_id=payload.request_id,
            run_id=payload.run_id,
            step_id=payload.step_id,
        )

    @app.post("/api/v1/run-round-trip")
    def run_round_trip(payload: RunRoundTripRequest) -> dict:
        return app.state.provider.run_round_trip(
            payload.round_trip_request,
            request_id=payload.request_id,
            run_id=payload.run_id,
            step_id=payload.step_id,
        )

    @app.post("/api/v1/sim/faults")
    def inject_sim_fault(payload: FaultInjectionRequest) -> dict:
        provider = app.state.provider
        if provider.mode != AxisProviderMode.SIM:
            raise HTTPException(status_code=400, detail="Fault injection is only available in sim mode.")
        provider.inject_fault(code=payload.code, message=payload.message, retryable=payload.retryable)
        return {
            "request_id": payload.request_id or "REQ-SIM-FAULT",
            "status": "completed",
            "result": {"fault_code": payload.code},
        }

    return app


app = create_app()


if __name__ == "__main__":
    uvicorn.run(app, **resolve_server_config())
