# -*- coding: utf-8 -*-
"""Shared enums and data models for the linear motor provider."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

import config


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def make_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8].upper()}"


def model_to_data(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, list):
        return [model_to_data(item) for item in value]
    if isinstance(value, dict):
        return {key: model_to_data(item) for key, item in value.items()}
    return value


class ModelBase(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AxisProviderMode(str, Enum):
    LIVE = "live"
    SIM = "sim"


class AxisState(str, Enum):
    DISCONNECTED = "DISCONNECTED"
    FAULTED = "FAULTED"
    HOMING_REQUIRED = "HOMING_REQUIRED"
    IDLE = "IDLE"
    MOVING = "MOVING"
    STOPPED = "STOPPED"
    RECOVERING = "RECOVERING"


class AxisActionType(str, Enum):
    MOVE_TO = "move_to"
    MOVE_BY = "move_by"
    HOME = "home"


class AxisExecutionOutcome(str, Enum):
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    STOPPED = "STOPPED"
    TIMED_OUT = "TIMED_OUT"
    REJECTED = "REJECTED"


class LimitState(ModelBase):
    positive_limit: bool = False
    negative_limit: bool = False


class ProviderError(ModelBase):
    code: str
    severity: str = "blocking"
    retryable: bool = False
    message: str
    details: Dict[str, Any] = Field(default_factory=dict)
    suggested_recovery: list[str] = Field(default_factory=list)


class AxisAction(ModelBase):
    axis_id: str
    action_id: str
    action_type: AxisActionType
    target_position_mm: Optional[float] = None
    velocity_mm_s: float = Field(default=config.DEFAULT_VELOCITY, gt=0)
    accel_mm_s2: float = Field(default=config.DEFAULT_ACCELERATION, gt=0)
    tolerance_mm: float = Field(default=config.DEFAULT_TOLERANCE_MM, gt=0)
    timeout_ms: int = Field(default=config.DEFAULT_TIMEOUT_MS, gt=0)
    requires_homed: bool = True
    metadata: Dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_target(self) -> "AxisAction":
        if self.action_type in {AxisActionType.MOVE_TO, AxisActionType.MOVE_BY}:
            if self.target_position_mm is None:
                raise ValueError("target_position_mm is required for move actions")
        return self


class RoundTripRequest(ModelBase):
    axis_id: str
    action_id: str
    start_position_mm: float
    end_position_mm: float
    cycles: int = Field(default=config.DEFAULT_ROUND_TRIP_CYCLES, gt=0)
    velocity_mm_s: float = Field(default=config.DEFAULT_VELOCITY, gt=0)
    accel_mm_s2: float = Field(default=config.DEFAULT_ACCELERATION, gt=0)
    tolerance_mm: float = Field(default=config.DEFAULT_TOLERANCE_MM, gt=0)
    timeout_ms: int = Field(default=config.DEFAULT_TIMEOUT_MS, gt=0)
    dwell_ms: int = Field(default=config.DEFAULT_ROUND_TRIP_DWELL_MS, ge=0)
    requires_homed: bool = True
    metadata: Dict[str, Any] = Field(default_factory=dict)


class AxisSnapshot(ModelBase):
    axis_id: str
    provider_mode: AxisProviderMode
    state: AxisState
    is_homed: bool
    controller_homed: bool = False
    drive_ready: bool = False
    position_mm: float
    target_position_mm: float
    velocity_mm_s: float
    fault_code: Optional[str] = None
    fault_details: Dict[str, Any] = Field(default_factory=dict)
    limit_state: LimitState = Field(default_factory=LimitState)
    timestamp: datetime = Field(default_factory=utc_now)
    status_message: Optional[str] = None
    home_status: Optional[str] = None
    motion_status: Optional[str] = None
    supervisor_state: Optional[str] = None
    home_done_latched: bool = False
    motion_position_adopted: bool = False
    permit_home_drive_enable: bool = False
    permit_motion_drive_enable: bool = False
    interlock_fault: bool = False
    motion_busy: bool = False
    motion_error: bool = False
    motion_error_id: int = 0
    motion_axis_inverted: bool = False


class AxisExecutionRecord(ModelBase):
    request_id: str
    run_id: str
    step_id: str
    action_id: str
    provider: str
    mode: AxisProviderMode
    requested_action: Dict[str, Any]
    started_at: datetime
    ended_at: datetime
    outcome: AxisExecutionOutcome
    final_position_mm: float
    error: Optional[ProviderError] = None
    snapshot_refs: list[str] = Field(default_factory=list)


class ValidationResult(ModelBase):
    valid: bool
    errors: list[ProviderError] = Field(default_factory=list)
    warnings: list[ProviderError] = Field(default_factory=list)


class StructuredAxisEvent(ModelBase):
    event_type: str
    timestamp: datetime = Field(default_factory=utc_now)
    provider: str
    axis_id: str
    mode: AxisProviderMode
    request_id: str
    run_id: Optional[str] = None
    step_id: Optional[str] = None
    state: AxisState
    details: Dict[str, Any] = Field(default_factory=dict)
