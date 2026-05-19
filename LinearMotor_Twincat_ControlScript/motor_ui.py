# -*- coding: utf-8 -*-
"""Tkinter UI for the linear motor provider."""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, ttk
from typing import Callable, Dict

import config
from axis_models import AxisActionType, AxisSnapshot, AxisState, LimitState, RoundTripRequest, make_id
from axis_provider import AxisProviderMode, BaseAxisProvider, create_provider

MODE_LABELS = {
    AxisProviderMode.LIVE.value: "实时 PLC",
    AxisProviderMode.SIM.value: "仿真",
}
MODE_LABEL_TO_VALUE = {label: value for value, label in MODE_LABELS.items()}

DEFAULT_WINDOW_WIDTH = 860
DEFAULT_WINDOW_HEIGHT = 980
MIN_WINDOW_WIDTH = 760
MIN_WINDOW_HEIGHT = 600
WINDOW_SCREEN_MARGIN = 80

STATE_LABELS = {
    AxisState.DISCONNECTED.value: "未连接",
    AxisState.FAULTED.value: "故障",
    AxisState.HOMING_REQUIRED.value: "待回零",
    AxisState.IDLE.value: "空闲",
    AxisState.MOVING.value: "运动中",
    AxisState.STOPPED.value: "已停止",
    AxisState.RECOVERING.value: "恢复中",
}

OUTCOME_LABELS = {
    "SUCCEEDED": "成功",
    "FAILED": "失败",
    "STOPPED": "已停止",
    "TIMED_OUT": "超时",
    "REJECTED": "已拒绝",
    "COMPLETED": "已完成",
    "TRIGGERED": "已触发",
}

MESSAGE_OVERRIDES = {
    "Provider not connected": "控制器未连接",
    "ADS not connected": "ADS 未连接",
    "Simulation ready": "仿真已就绪",
    "Simulation connected": "仿真已连接",
    "Simulation disconnected": "仿真已断开",
    "Simulation stopped": "仿真已停止",
    "Simulation recovered": "仿真已恢复",
    "Simulation homing": "仿真回零中",
    "Simulation emergency stop active": "仿真急停已触发",
    "Simulation emergency stop cleared": "仿真急停已清除",
    "Simulation zero point updated": "仿真零点已更新",
    "Home complete": "回零完成",
    "Home required": "需要先回零",
    "Provider ready": "控制器已就绪",
    "Axis moving": "电机运动中",
    "Axis recovering": "电机恢复中",
    "Axis fault detected": "检测到电机故障",
    "Axis must be homed before motion": "运动前必须先回零",
    "Axis stopped, recover() required": "电机已停止，需先恢复再继续",
    "Emergency stop is active": "急停已触发",
}

ERROR_MESSAGE_OVERRIDES = {
    "ADS_NOT_CONNECTED": "ADS 未连接，请先连接控制器。",
    "AXIS_FAULTED": "当前存在轴故障，请先恢复或复位。",
    "ACTION_REJECTED_IN_STATE": "当前状态不允许执行该操作。",
    "HOMING_REQUIRED": "运动前必须先回零。",
    "TARGET_OUT_OF_RANGE": "目标位置超出允许行程范围。",
    "ACTION_TIMEOUT": "动作执行超时。",
    "RECOVER_REJECTED": "恢复指令下发失败。",
    "RECOVER_NOT_CLEARED": "恢复后故障仍未清除。",
    "INVALID_MOTION_PROFILE": "运动参数超出配置限制。",
    "LOW_TIMEOUT": "超时时间过小，可能导致误判超时。",
    "UNKNOWN_AXIS_ID": "轴 ID 不匹配。",
    "EMERGENCY_STOP_ACTIVE": "急停已触发。",
    "EMERGENCY_STOP_REJECTED": "急停指令下发失败。",
}


def mode_label_for(mode: AxisProviderMode | str) -> str:
    value = mode.value if isinstance(mode, AxisProviderMode) else str(mode)
    return MODE_LABELS.get(value, value)


def state_label_for(state: AxisState | str) -> str:
    value = state.value if isinstance(state, AxisState) else str(state)
    return STATE_LABELS.get(value, value)


def outcome_label_for(outcome: str | None) -> str:
    if not outcome:
        return OUTCOME_LABELS["COMPLETED"]
    return OUTCOME_LABELS.get(str(outcome), str(outcome))


def localize_provider_text(text: str | None) -> str:
    if not text:
        return "-"
    return MESSAGE_OVERRIDES.get(text, text)


def localize_error_message(code: str | None, fallback: str | None) -> str:
    if code and code in ERROR_MESSAGE_OVERRIDES:
        return ERROR_MESSAGE_OVERRIDES[code]
    return localize_provider_text(fallback) if fallback else "操作失败"


def preferred_window_size(screen_width: int, screen_height: int) -> tuple[int, int]:
    """Keep the initial window on-screen while preserving the default layout when possible."""
    width_floor = min(MIN_WINDOW_WIDTH, screen_width)
    height_floor = min(MIN_WINDOW_HEIGHT, screen_height)
    available_width = max(screen_width - WINDOW_SCREEN_MARGIN, width_floor)
    available_height = max(screen_height - WINDOW_SCREEN_MARGIN, height_floor)
    return min(DEFAULT_WINDOW_WIDTH, available_width), min(DEFAULT_WINDOW_HEIGHT, available_height)


def recommend_next_step(snapshot: AxisSnapshot) -> str:
    """Provide a short operator hint for the current axis state."""
    if snapshot.state == AxisState.DISCONNECTED:
        return "请先连接控制器。"
    if snapshot.state == AxisState.FAULTED:
        if snapshot.fault_code == "EMERGENCY_STOP_ACTIVE":
            return "请先清除急停；若仍有故障，再执行“复位错误”或“恢复”，然后重新回零。"
        return "请先执行“复位错误”或“恢复”，然后重新回零。"
    if snapshot.state == AxisState.STOPPED:
        return "当前为普通停止状态，请先执行“恢复”，再重新回零后继续运动。"
    if snapshot.state == AxisState.HOMING_REQUIRED:
        return "请先执行“回零”；“移动到 0”不等同于回零。"
    if snapshot.state == AxisState.MOVING:
        return "当前正在运动，可按“停止”进行普通停机，或按“急停”进行报警停机。"
    if not snapshot.drive_ready:
        return "驱动未就绪，请先使能轴并检查 PLC 联锁。"
    return "当前可执行运动指令。"


def compute_button_states(snapshot: AxisSnapshot, *, connected: bool, busy: bool) -> Dict[str, bool]:
    """Return the enabled state for each primary UI action."""
    motion_ready = connected and not busy and snapshot.state == AxisState.IDLE and snapshot.is_homed and snapshot.drive_ready
    return {
        "connect": not connected and not busy,
        "disconnect": connected and not busy,
        "enable": connected and not busy,
        "disable": connected and not busy,
        "reset_fault": connected and not busy and snapshot.state == AxisState.FAULTED,
        "recover": connected and not busy and snapshot.state in {AxisState.FAULTED, AxisState.STOPPED},
        "stop": connected and snapshot.state == AxisState.MOVING,
        "emergency_stop": connected,
        "clear_emergency_stop": connected and not busy and snapshot.state == AxisState.FAULTED,
        "set_zero": connected and not busy and snapshot.state in {AxisState.IDLE, AxisState.HOMING_REQUIRED},
        "apply": connected and not busy,
        "move_absolute": motion_ready,
        "move_relative": motion_ready,
        "home": connected and not busy and snapshot.state in {AxisState.HOMING_REQUIRED, AxisState.IDLE},
        "round_trip": motion_ready,
    }


def summarize_provider_result(action_name: str, result: dict, *, success_message: str | None = None) -> Dict[str, object]:
    """Normalize provider responses for UI dialogs and action logs."""
    payload = result.get("result", {})
    request_id = result.get("request_id", "-")
    error = payload.get("error")
    if error:
        code = error.get("code", "ERROR")
        message = localize_error_message(code, error.get("message", "Action failed"))
        return {
            "ok": False,
            "dialog_title": action_name,
            "dialog_message": message,
            "log_line": f"[{request_id}] {action_name}: {code} - {message}",
            "show_dialog": True,
        }

    outcome = payload.get("outcome")
    if outcome is None and "fault_cleared" in payload:
        outcome = "SUCCEEDED" if payload.get("fault_cleared") else "FAILED"
    if outcome is None and "is_homed" in payload:
        outcome = "SUCCEEDED" if payload.get("is_homed") else "FAILED"
    if outcome is None:
        outcome = "COMPLETED"

    state_after = payload.get("state_after")
    log_line = f"[{request_id}] {action_name}: {outcome_label_for(str(outcome))}"
    if state_after:
        log_line += f" -> {state_label_for(str(state_after))}"

    return {
        "ok": True,
        "dialog_title": action_name,
        "dialog_message": success_message or "操作已完成。",
        "log_line": log_line,
        "show_dialog": bool(success_message),
    }


def make_default_snapshot(mode: AxisProviderMode | str) -> AxisSnapshot:
    """Create a disconnected snapshot before the polling thread delivers data."""
    return AxisSnapshot(
        axis_id=config.DEFAULT_AXIS_ID,
        provider_mode=AxisProviderMode(mode),
        state=AxisState.DISCONNECTED,
        is_homed=False,
        controller_homed=False,
        drive_ready=False,
        position_mm=0.0,
        target_position_mm=0.0,
        velocity_mm_s=0.0,
        fault_code=None,
        fault_details={},
        limit_state=LimitState(),
        status_message="控制器未连接",
        home_status=None,
    )


class MotorControlUI:
    """Desktop UI that drives the provider directly."""

    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title("PI 直线电机控制系统")
        window_width, window_height = preferred_window_size(
            self.root.winfo_screenwidth(),
            self.root.winfo_screenheight(),
        )
        self.root.geometry(f"{window_width}x{window_height}")
        self.root.minsize(min(640, window_width), min(480, window_height))
        self.root.resizable(True, True)

        self._provider_lock = threading.RLock()
        self.provider = create_provider(config.DEFAULT_PROVIDER_MODE, auto_connect=False)

        self._ui_queue: queue.Queue[dict[str, object]] = queue.Queue()
        self._task_queue: queue.Queue[dict[str, object] | None] = queue.Queue()
        self._shutdown = threading.Event()
        self._command_busy = False
        self._latest_snapshot = make_default_snapshot(config.DEFAULT_PROVIDER_MODE)
        self._buttons: Dict[str, tk.Widget] = {}

        self._build_state()
        self._create_widgets()
        self._start_background_threads()
        self._apply_snapshot_to_ui(self._latest_snapshot)
        self._process_ui_events()

    def _build_state(self) -> None:
        self.mode_var = tk.StringVar(value=mode_label_for(config.DEFAULT_PROVIDER_MODE))
        self.netid_var = tk.StringVar(value=config.PLC_AMS_NETID)
        self.port_var = tk.StringVar(value=str(config.PLC_PORT))
        self.velocity_var = tk.StringVar(value=str(config.DEFAULT_VELOCITY))
        self.accel_var = tk.StringVar(value=str(config.DEFAULT_ACCELERATION))
        self.decel_var = tk.StringVar(value=str(config.DEFAULT_DECELERATION))
        self.home_speed_var = tk.StringVar(value=str(config.DEFAULT_HOME_SPEED))
        self.target_pos_var = tk.StringVar(value="0.0")
        self.rel_dist_var = tk.StringVar(value="10.0")
        self.round_trip_start_var = tk.StringVar(value="0.0")
        self.round_trip_end_var = tk.StringVar(value="100.0")
        self.round_trip_cycles_var = tk.StringVar(value="1")
        self.round_trip_dwell_var = tk.StringVar(value="0")
        self.busy_var = tk.StringVar(value="空闲")

    def _selected_mode_value(self) -> str:
        return MODE_LABEL_TO_VALUE.get(self.mode_var.get(), config.DEFAULT_PROVIDER_MODE)

    def _create_widgets(self) -> None:
        self._create_scroll_container()
        self._create_connection_frame()
        self._create_status_frame()
        self._create_activity_frame()
        self._create_provider_frame()
        self._create_params_frame()
        self._create_position_frame()
        self._create_home_frame()
        self._create_round_trip_frame()

    def _create_scroll_container(self) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)

        container = ttk.Frame(self.root)
        container.grid(row=0, column=0, sticky="nsew")
        container.columnconfigure(0, weight=1)
        container.rowconfigure(0, weight=1)

        self.content_canvas = tk.Canvas(container, highlightthickness=0)
        self.content_canvas.grid(row=0, column=0, sticky="nsew")

        self.content_v_scroll = ttk.Scrollbar(container, orient=tk.VERTICAL, command=self.content_canvas.yview)
        self.content_v_scroll.grid(row=0, column=1, sticky="ns")

        self.content_h_scroll = ttk.Scrollbar(container, orient=tk.HORIZONTAL, command=self.content_canvas.xview)
        self.content_h_scroll.grid(row=1, column=0, sticky="ew")

        self.content_canvas.configure(
            yscrollcommand=self.content_v_scroll.set,
            xscrollcommand=self.content_h_scroll.set,
        )

        self.content_frame = ttk.Frame(self.content_canvas)
        self._content_window = self.content_canvas.create_window((0, 0), window=self.content_frame, anchor=tk.NW)
        self.content_frame.bind("<Configure>", self._refresh_scroll_region)
        self.content_canvas.bind("<Configure>", self._refresh_scroll_region)

    def _refresh_scroll_region(self, _: tk.Event[tk.Misc] | None = None) -> None:
        content_width = max(self.content_canvas.winfo_width(), self.content_frame.winfo_reqwidth())
        self.content_canvas.itemconfigure(self._content_window, width=content_width)
        self.content_canvas.configure(scrollregion=self.content_canvas.bbox("all"))

    def _create_connection_frame(self) -> None:
        frame = ttk.LabelFrame(self.content_frame, text="连接设置", padding=10)
        frame.pack(fill=tk.X, padx=10, pady=6)

        ttk.Label(frame, text="运行模式").grid(row=0, column=0, sticky=tk.W)
        self.mode_box = ttk.Combobox(
            frame,
            textvariable=self.mode_var,
            values=list(MODE_LABEL_TO_VALUE.keys()),
            state="readonly",
            width=12,
        )
        self.mode_box.grid(row=0, column=1, padx=5)
        self.mode_box.bind("<<ComboboxSelected>>", self._on_mode_changed)

        ttk.Label(frame, text="AMS NetId").grid(row=0, column=2, sticky=tk.W)
        self.netid_entry = ttk.Entry(frame, textvariable=self.netid_var, width=24)
        self.netid_entry.grid(row=0, column=3, padx=5)

        ttk.Label(frame, text="端口").grid(row=0, column=4, sticky=tk.W)
        self.port_entry = ttk.Entry(frame, textvariable=self.port_var, width=8)
        self.port_entry.grid(row=0, column=5, padx=5)

        self.connect_btn = ttk.Button(frame, text="连接", command=self._on_connect)
        self.connect_btn.grid(row=0, column=6, padx=5)
        self.disconnect_btn = ttk.Button(frame, text="断开", command=self._on_disconnect)
        self.disconnect_btn.grid(row=0, column=7, padx=5)

        ttk.Label(frame, textvariable=self.busy_var).grid(row=0, column=8, padx=(12, 0), sticky=tk.W)

        self._buttons["connect"] = self.connect_btn
        self._buttons["disconnect"] = self.disconnect_btn

    def _create_status_frame(self) -> None:
        frame = ttk.LabelFrame(self.content_frame, text="状态监控", padding=10)
        frame.pack(fill=tk.X, padx=10, pady=6)

        self.state_label = ttk.Label(frame, text="未连接", font=("Consolas", 12, "bold"))
        self.state_label.pack(anchor=tk.W)

        values = ttk.Frame(frame)
        values.pack(fill=tk.X, pady=(8, 0))

        ttk.Label(values, text="当前位置").grid(row=0, column=0, sticky=tk.W)
        self.position_label = ttk.Label(values, text="0.000 mm", width=18)
        self.position_label.grid(row=0, column=1, sticky=tk.W)
        ttk.Label(values, text="当前速度").grid(row=0, column=2, sticky=tk.W)
        self.velocity_label = ttk.Label(values, text="0.000 mm/s", width=18)
        self.velocity_label.grid(row=0, column=3, sticky=tk.W)

        ttk.Label(values, text="已回零").grid(row=1, column=0, sticky=tk.W)
        self.homed_label = ttk.Label(values, text="False", width=18)
        self.homed_label.grid(row=1, column=1, sticky=tk.W)
        ttk.Label(values, text="PLC 回零").grid(row=1, column=2, sticky=tk.W)
        self.controller_homed_label = ttk.Label(values, text="False", width=18)
        self.controller_homed_label.grid(row=1, column=3, sticky=tk.W)

        ttk.Label(values, text="驱动就绪").grid(row=2, column=0, sticky=tk.W)
        self.drive_ready_label = ttk.Label(values, text="False", width=18)
        self.drive_ready_label.grid(row=2, column=1, sticky=tk.W)
        ttk.Label(values, text="故障代码").grid(row=2, column=2, sticky=tk.W)
        self.fault_label = ttk.Label(values, text="-", width=18)
        self.fault_label.grid(row=2, column=3, sticky=tk.W)

        ttk.Label(values, text="回零状态").grid(row=3, column=0, sticky=tk.W)
        self.home_status_label = ttk.Label(values, text="-", width=60)
        self.home_status_label.grid(row=3, column=1, columnspan=3, sticky=tk.W)

        ttk.Label(frame, text="状态消息").pack(anchor=tk.W, pady=(10, 0))
        self.message_label = ttk.Label(frame, text="控制器未连接", width=96, anchor=tk.W, wraplength=800)
        self.message_label.pack(anchor=tk.W)

        ttk.Label(frame, text="功能提示").pack(anchor=tk.W, pady=(10, 0))
        self.next_step_label = ttk.Label(frame, text="请先连接控制器。", width=96, anchor=tk.W, wraplength=800)
        self.next_step_label.pack(anchor=tk.W)

    def _create_activity_frame(self) -> None:
        frame = ttk.LabelFrame(self.content_frame, text="操作日志", padding=10)
        frame.pack(fill=tk.BOTH, expand=False, padx=10, pady=6)

        log_container = ttk.Frame(frame)
        log_container.pack(fill=tk.BOTH, expand=True)

        log_scroll = ttk.Scrollbar(log_container, orient=tk.VERTICAL)
        log_scroll.pack(side=tk.RIGHT, fill=tk.Y)

        self.log_text = tk.Text(log_container, height=8, width=100, state=tk.DISABLED, yscrollcommand=log_scroll.set)
        self.log_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        log_scroll.configure(command=self.log_text.yview)

    def _create_provider_frame(self) -> None:
        frame = ttk.LabelFrame(self.content_frame, text="控制操作", padding=10)
        frame.pack(fill=tk.X, padx=10, pady=6)

        top_row = ttk.Frame(frame)
        top_row.pack(fill=tk.X)
        bottom_row = ttk.Frame(frame)
        bottom_row.pack(fill=tk.X, pady=(6, 0))

        self._buttons["enable"] = ttk.Button(top_row, text="使能轴", command=self._on_enable)
        self._buttons["enable"].pack(side=tk.LEFT, padx=4)
        self._buttons["disable"] = ttk.Button(top_row, text="断开使能", command=self._on_disable)
        self._buttons["disable"].pack(side=tk.LEFT, padx=4)
        self._buttons["reset_fault"] = ttk.Button(top_row, text="复位错误", command=self._on_reset_fault)
        self._buttons["reset_fault"].pack(side=tk.LEFT, padx=4)
        self._buttons["recover"] = ttk.Button(top_row, text="恢复", command=self._on_recover)
        self._buttons["recover"].pack(side=tk.LEFT, padx=4)

        self._buttons["stop"] = ttk.Button(bottom_row, text="停止", command=self._on_stop)
        self._buttons["stop"].pack(side=tk.LEFT, padx=4)
        self._buttons["emergency_stop"] = tk.Button(
            bottom_row,
            text="急停",
            command=self._on_emergency_stop,
            width=10,
            bg="red",
            fg="white",
            font=("Microsoft YaHei UI", 9, "bold"),
        )
        self._buttons["emergency_stop"].pack(side=tk.LEFT, padx=4)
        self._buttons["clear_emergency_stop"] = ttk.Button(bottom_row, text="清除急停", command=self._on_clear_emergency_stop)
        self._buttons["clear_emergency_stop"].pack(side=tk.LEFT, padx=4)
        self._buttons["set_zero"] = ttk.Button(bottom_row, text="设为零点", command=self._on_set_zero)
        self._buttons["set_zero"].pack(side=tk.LEFT, padx=4)

    def _create_params_frame(self) -> None:
        frame = ttk.LabelFrame(self.content_frame, text="运动参数", padding=10)
        frame.pack(fill=tk.X, padx=10, pady=6)

        ttk.Label(frame, text="速度").grid(row=0, column=0, sticky=tk.W)
        ttk.Entry(frame, textvariable=self.velocity_var, width=12).grid(row=0, column=1, padx=5)
        ttk.Label(frame, text="加速度").grid(row=0, column=2, sticky=tk.W)
        ttk.Entry(frame, textvariable=self.accel_var, width=12).grid(row=0, column=3, padx=5)
        ttk.Label(frame, text="减速度").grid(row=0, column=4, sticky=tk.W)
        ttk.Entry(frame, textvariable=self.decel_var, width=12).grid(row=0, column=5, padx=5)
        ttk.Label(frame, text="回零速度").grid(row=0, column=6, sticky=tk.W)
        ttk.Entry(frame, textvariable=self.home_speed_var, width=12).grid(row=0, column=7, padx=5)
        self._buttons["apply"] = ttk.Button(frame, text="应用参数", command=self._on_apply_params)
        self._buttons["apply"].grid(row=0, column=8, padx=10)

    def _create_position_frame(self) -> None:
        frame = ttk.LabelFrame(self.content_frame, text="位置控制", padding=10)
        frame.pack(fill=tk.X, padx=10, pady=6)

        ttk.Label(frame, text="绝对位置").grid(row=0, column=0, sticky=tk.W)
        ttk.Entry(frame, textvariable=self.target_pos_var, width=16).grid(row=0, column=1, padx=5)
        self._buttons["move_absolute"] = ttk.Button(frame, text="移动到位", command=self._on_move_absolute)
        self._buttons["move_absolute"].grid(row=0, column=2, padx=8)

        ttk.Label(frame, text="相对距离").grid(row=1, column=0, sticky=tk.W, pady=(8, 0))
        ttk.Entry(frame, textvariable=self.rel_dist_var, width=16).grid(row=1, column=1, padx=5, pady=(8, 0))
        self._buttons["move_relative"] = ttk.Button(frame, text="相对移动", command=self._on_move_relative)
        self._buttons["move_relative"].grid(row=1, column=2, padx=8, pady=(8, 0))

    def _create_home_frame(self) -> None:
        frame = ttk.LabelFrame(self.content_frame, text="回零控制", padding=10)
        frame.pack(fill=tk.X, padx=10, pady=6)
        self._buttons["home"] = ttk.Button(frame, text="回零", command=self._on_home)
        self._buttons["home"].pack(side=tk.LEFT, padx=4)

    def _create_round_trip_frame(self) -> None:
        frame = ttk.LabelFrame(self.content_frame, text="往返助手", padding=10)
        frame.pack(fill=tk.X, padx=10, pady=6)

        ttk.Label(frame, text="起点").grid(row=0, column=0, sticky=tk.W)
        ttk.Entry(frame, textvariable=self.round_trip_start_var, width=12).grid(row=0, column=1, padx=5)
        ttk.Label(frame, text="终点").grid(row=0, column=2, sticky=tk.W)
        ttk.Entry(frame, textvariable=self.round_trip_end_var, width=12).grid(row=0, column=3, padx=5)
        ttk.Label(frame, text="循环次数").grid(row=0, column=4, sticky=tk.W)
        ttk.Entry(frame, textvariable=self.round_trip_cycles_var, width=8).grid(row=0, column=5, padx=5)
        ttk.Label(frame, text="停留毫秒").grid(row=0, column=6, sticky=tk.W)
        ttk.Entry(frame, textvariable=self.round_trip_dwell_var, width=10).grid(row=0, column=7, padx=5)
        self._buttons["round_trip"] = ttk.Button(frame, text="开始往返", command=self._on_round_trip)
        self._buttons["round_trip"].grid(row=0, column=8, padx=10)

    def _start_background_threads(self) -> None:
        self._worker_thread = threading.Thread(target=self._worker_loop, name="motor-ui-worker", daemon=True)
        self._worker_thread.start()
        self._status_thread = threading.Thread(target=self._status_loop, name="motor-ui-status", daemon=True)
        self._status_thread.start()

    def _worker_loop(self) -> None:
        while not self._shutdown.is_set():
            try:
                task = self._task_queue.get(timeout=0.1)
            except queue.Empty:
                continue
            if task is None:
                break

            name = str(task["name"])
            func = task["func"]
            self._ui_queue.put({"type": "command_state", "busy": True, "task": name})
            try:
                summary = func()
            except Exception as exc:  # pragma: no cover - defensive UI guard
                summary = {
                    "ok": False,
                    "dialog_title": name,
                    "dialog_message": str(exc),
                    "log_line": f"{name}: 异常 - {exc}",
                    "show_dialog": True,
                }
            self._ui_queue.put({"type": "command_state", "busy": False, "task": name})
            self._ui_queue.put({"type": "task_result", "result": summary})

    def _status_loop(self) -> None:
        while not self._shutdown.is_set():
            with self._provider_lock:
                provider = self.provider
            try:
                snapshot = provider.current_snapshot()
            except Exception as exc:  # pragma: no cover - defensive UI guard
                summary = {
                    "ok": False,
                    "dialog_title": "状态轮询",
                    "dialog_message": str(exc),
                    "log_line": f"状态轮询: 异常 - {exc}",
                    "show_dialog": False,
                }
                self._ui_queue.put({"type": "task_result", "result": summary})
                wait_ms = config.UI_DISCONNECTED_STATUS_INTERVAL_MS
            else:
                self._ui_queue.put({"type": "snapshot", "snapshot": snapshot})
                if snapshot.state == AxisState.DISCONNECTED:
                    wait_ms = config.UI_DISCONNECTED_STATUS_INTERVAL_MS
                else:
                    wait_ms = config.UI_CONNECTED_STATUS_INTERVAL_MS
            self._shutdown.wait(wait_ms / 1000.0)

    def _submit_task(self, name: str, func: Callable[[], Dict[str, object]]) -> None:
        self._task_queue.put({"name": name, "func": func})

    def _run_urgent_task(self, name: str, func: Callable[[], Dict[str, object]]) -> None:
        def runner() -> None:
            try:
                summary = func()
            except Exception as exc:  # pragma: no cover - defensive UI guard
                summary = {
                    "ok": False,
                    "dialog_title": name,
                    "dialog_message": str(exc),
                    "log_line": f"{name}: 异常 - {exc}",
                    "show_dialog": True,
                }
            self._ui_queue.put({"type": "task_result", "result": summary})

        threading.Thread(target=runner, name=f"motor-ui-{name}", daemon=True).start()

    def _process_ui_events(self) -> None:
        while True:
            try:
                event = self._ui_queue.get_nowait()
            except queue.Empty:
                break

            event_type = event.get("type")
            if event_type == "snapshot":
                self._latest_snapshot = event["snapshot"]
                self._apply_snapshot_to_ui(self._latest_snapshot)
            elif event_type == "command_state":
                self._command_busy = bool(event.get("busy"))
                task_name = str(event.get("task", "处理中"))
                self.busy_var.set(f"忙碌: {task_name}" if self._command_busy else "空闲")
                self._apply_button_states()
            elif event_type == "task_result":
                self._handle_task_result(event["result"])

        self.root.after(config.UI_EVENT_POLL_INTERVAL_MS, self._process_ui_events)

    def _handle_task_result(self, summary: Dict[str, object]) -> None:
        log_line = str(summary.get("log_line", "")).strip()
        if log_line:
            self._append_action_log(log_line)

        if summary.get("show_dialog"):
            if summary.get("ok"):
                messagebox.showinfo(str(summary.get("dialog_title", "完成")), str(summary.get("dialog_message", "操作已完成。")))
            else:
                messagebox.showerror(str(summary.get("dialog_title", "错误")), str(summary.get("dialog_message", "操作失败。")))

    def _append_action_log(self, line: str) -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.insert(tk.END, f"{timestamp} {line}\n")
        if int(float(self.log_text.index("end-1c").split(".")[0])) > 200:
            self.log_text.delete("1.0", "2.0")
        self.log_text.configure(state=tk.DISABLED)
        self.log_text.see(tk.END)

    def _apply_snapshot_to_ui(self, snapshot: AxisSnapshot) -> None:
        self.state_label.config(text=f"{state_label_for(snapshot.state)}（{mode_label_for(snapshot.provider_mode)}）")
        self.position_label.config(text=f"{snapshot.position_mm:.3f} mm")
        self.velocity_label.config(text=f"{snapshot.velocity_mm_s:.3f} mm/s")
        self.homed_label.config(text="是" if snapshot.is_homed else "否")
        self.controller_homed_label.config(text="是" if snapshot.controller_homed else "否")
        self.drive_ready_label.config(text="是" if snapshot.drive_ready else "否")
        self.fault_label.config(text=snapshot.fault_code or "-")
        self.home_status_label.config(text=localize_provider_text(snapshot.home_status))
        self.message_label.config(text=localize_provider_text(snapshot.status_message))
        self.next_step_label.config(text=recommend_next_step(snapshot))
        self._apply_button_states()

    def _set_button_enabled(self, button: tk.Widget, enabled: bool) -> None:
        if isinstance(button, ttk.Button):
            button.state(["!disabled"] if enabled else ["disabled"])
            return
        button.config(state=tk.NORMAL if enabled else tk.DISABLED)

    def _apply_connection_input_states(self) -> None:
        connected = self._latest_snapshot.state != AxisState.DISCONNECTED
        editable = not connected and not self._command_busy
        self.mode_box.config(state="readonly" if editable else "disabled")
        entry_state = "normal" if editable else "disabled"
        self.netid_entry.config(state=entry_state)
        self.port_entry.config(state=entry_state)

    def _apply_button_states(self) -> None:
        connected = self._latest_snapshot.state != AxisState.DISCONNECTED
        states = compute_button_states(self._latest_snapshot, connected=connected, busy=self._command_busy)
        for key, button in self._buttons.items():
            self._set_button_enabled(button, states.get(key, False))
        self._apply_connection_input_states()

    def _on_mode_changed(self, _: tk.Event[tk.Misc] | None = None) -> None:
        mode = self._selected_mode_value()
        with self._provider_lock:
            try:
                self.provider.disconnect()
            except Exception:
                pass
            self.provider = create_provider(mode, auto_connect=False)
        self._latest_snapshot = make_default_snapshot(mode)
        self._apply_snapshot_to_ui(self._latest_snapshot)
        self._append_action_log(f"模式已切换为 {self.mode_var.get()}")

    def _current_provider(self) -> BaseAxisProvider:
        with self._provider_lock:
            return self.provider

    def _ensure_connected(self) -> bool:
        if self._latest_snapshot.state != AxisState.DISCONNECTED:
            return True
        messagebox.showwarning("未连接", "请先连接控制器。")
        return False

    def _motion_profile_values(self) -> tuple[float, float, float, float] | None:
        try:
            return (
                float(self.velocity_var.get()),
                float(self.accel_var.get()),
                float(self.decel_var.get()),
                float(self.home_speed_var.get()),
            )
        except ValueError:
            messagebox.showerror("输入错误", "运动参数必须全部为数字。")
            return None

    def _on_connect(self) -> None:
        profile = self._motion_profile_values()
        if profile is None:
            return
        try:
            port = int(self.port_var.get().strip())
        except ValueError:
            messagebox.showerror("输入错误", "端口必须为整数。")
            return

        mode = self._selected_mode_value()
        netid = self.netid_var.get().strip()
        velocity, accel, decel, home_speed = profile

        def task() -> Dict[str, object]:
            with self._provider_lock:
                try:
                    self.provider.disconnect()
                except Exception:
                    pass
                self.provider = create_provider(mode, auto_connect=False)
                if self.provider.mode == AxisProviderMode.LIVE:
                    self.provider.configure_live_connection(netid, port)
                connected = self.provider.connect()
                if connected:
                    profile_ok = self.provider.set_motion_profile(velocity, accel, decel)
                    home_ok = self.provider.set_home_speed(home_speed)
                    if not (profile_ok and home_ok):
                        return {
                            "ok": False,
                            "dialog_title": "连接",
                            "dialog_message": "控制器已连接，但运动参数应用失败。",
                            "log_line": f"连接: 参数应用失败（{mode_label_for(mode)}）",
                            "show_dialog": True,
                        }
                    return {
                        "ok": True,
                        "dialog_title": "连接",
                        "dialog_message": "控制器连接成功。",
                        "log_line": f"连接: 成功（{mode_label_for(mode)}）",
                        "show_dialog": True,
                    }
            return {
                "ok": False,
                "dialog_title": "连接",
                "dialog_message": "控制器连接失败。",
                "log_line": f"连接: 失败（{mode_label_for(mode)}）",
                "show_dialog": True,
            }

        self._submit_task("连接", task)

    def _on_disconnect(self) -> None:
        def task() -> Dict[str, object]:
            with self._provider_lock:
                disconnected = self.provider.disconnect()
            return {
                "ok": disconnected,
                "dialog_title": "断开",
                "dialog_message": "控制器已断开。" if disconnected else "控制器断开失败。",
                "log_line": "断开: 成功" if disconnected else "断开: 失败",
                "show_dialog": False,
            }

        self._submit_task("断开", task)

    def _run_provider_action(
        self,
        action_name: str,
        provider_call: Callable[[BaseAxisProvider], dict],
        *,
        success_message: str | None = None,
    ) -> Dict[str, object]:
        provider = self._current_provider()
        result = provider_call(provider)
        return summarize_provider_result(action_name, result, success_message=success_message)

    def _on_enable(self) -> None:
        if not self._ensure_connected():
            return

        def task() -> Dict[str, object]:
            enabled = self._current_provider().enable_axis()
            return {
                "ok": enabled,
                "dialog_title": "使能轴",
                "dialog_message": "轴已使能。" if enabled else "轴使能失败。",
                "log_line": "使能轴: 成功" if enabled else "使能轴: 失败",
                "show_dialog": not enabled,
            }

        self._submit_task("使能轴", task)

    def _on_disable(self) -> None:
        if not self._ensure_connected():
            return

        def task() -> Dict[str, object]:
            disabled = self._current_provider().disable_axis()
            return {
                "ok": disabled,
                "dialog_title": "断开使能",
                "dialog_message": "轴已断开使能。" if disabled else "断开使能失败。",
                "log_line": "断开使能: 成功" if disabled else "断开使能: 失败",
                "show_dialog": not disabled,
            }

        self._submit_task("断开使能", task)

    def _on_reset_fault(self) -> None:
        if not self._ensure_connected():
            return

        def task() -> Dict[str, object]:
            reset = self._current_provider().reset_fault()
            return {
                "ok": reset,
                "dialog_title": "复位错误",
                "dialog_message": "复位错误指令已发送。" if reset else "复位错误失败。",
                "log_line": "复位错误: 成功" if reset else "复位错误: 失败",
                "show_dialog": not reset,
            }

        self._submit_task("复位错误", task)

    def _on_recover(self) -> None:
        if not self._ensure_connected():
            return
        request_id = make_id("REQ-UI")
        self._submit_task(
            "恢复",
            lambda: self._run_provider_action(
                "恢复",
                lambda provider: provider.recover(request_id=request_id),
                success_message="恢复完成，请根据当前状态重新回零后再运动。",
            ),
        )

    def _on_stop(self) -> None:
        if not self._ensure_connected():
            return
        request_id = make_id("REQ-UI")
        self._run_urgent_task(
            "停止",
            lambda: self._run_provider_action(
                "停止",
                lambda provider: provider.stop(request_id=request_id),
                success_message="已触发普通停止。",
            ),
        )

    def _on_emergency_stop(self) -> None:
        if not self._ensure_connected():
            return
        request_id = make_id("REQ-UI")
        self._run_urgent_task(
            "急停",
            lambda: self._run_provider_action(
                "急停",
                lambda provider: provider.emergency_stop(request_id=request_id),
                success_message="急停已触发，请先清除急停并重新回零后再运动。",
            ),
        )

    def _on_clear_emergency_stop(self) -> None:
        if not self._ensure_connected():
            return

        def task() -> Dict[str, object]:
            provider = self._current_provider()
            cleared = provider.clear_emergency_stop()
            snapshot = provider.current_snapshot()
            if cleared:
                if snapshot.state == AxisState.FAULTED:
                    message = "急停位已清除，但当前仍有故障，请先复位错误或执行恢复。"
                else:
                    message = "急停已清除，继续运动前请重新回零。"
            else:
                message = "清除急停失败。"
            log_line = f"清除急停: {'成功' if cleared else '失败'}"
            if cleared:
                log_line += f" -> {state_label_for(snapshot.state)}"
            return {
                "ok": cleared,
                "dialog_title": "清除急停",
                "dialog_message": message,
                "log_line": log_line,
                "show_dialog": True,
            }

        self._submit_task("清除急停", task)

    def _on_set_zero(self) -> None:
        if not self._ensure_connected():
            return

        def task() -> Dict[str, object]:
            updated = self._current_provider().set_zero_point()
            return {
                "ok": updated,
                "dialog_title": "设为零点",
                "dialog_message": "当前位置已设为零点。" if updated else "设为零点失败。",
                "log_line": "设为零点: 成功" if updated else "设为零点: 失败",
                "show_dialog": True,
            }

        self._submit_task("设为零点", task)

    def _on_apply_params(self) -> None:
        profile = self._motion_profile_values()
        if profile is None:
            return
        velocity, accel, decel, home_speed = profile

        def task() -> Dict[str, object]:
            provider = self._current_provider()
            profile_ok = provider.set_motion_profile(velocity, accel, decel)
            home_ok = provider.set_home_speed(home_speed)
            ok = profile_ok and home_ok
            return {
                "ok": ok,
                "dialog_title": "运动参数",
                "dialog_message": "运动参数已更新。" if ok else "运动参数更新失败。",
                "log_line": "应用参数: 成功" if ok else "应用参数: 失败",
                "show_dialog": True,
            }

        self._submit_task("应用参数", task)

    def _on_move_absolute(self) -> None:
        if not self._ensure_connected():
            return
        profile = self._motion_profile_values()
        if profile is None:
            return
        velocity, accel, _, _ = profile
        try:
            position = float(self.target_pos_var.get())
        except ValueError:
            messagebox.showerror("输入错误", "绝对位置必须为数字。")
            return

        request_id = make_id("REQ-UI")
        run_id = make_id("RUN-UI")
        self._submit_task(
            "移动到位",
            lambda: self._run_provider_action(
                "移动到位",
                lambda provider: provider.run_axis_action(
                    {
                        "axis_id": provider.axis_id,
                        "action_id": make_id("ACT"),
                        "action_type": AxisActionType.MOVE_TO.value,
                        "target_position_mm": position,
                        "velocity_mm_s": velocity,
                        "accel_mm_s2": accel,
                        "tolerance_mm": config.DEFAULT_TOLERANCE_MM,
                        "timeout_ms": config.DEFAULT_TIMEOUT_MS,
                        "requires_homed": True,
                        "metadata": {"source": "motor_ui"},
                    },
                    request_id=request_id,
                    run_id=run_id,
                    step_id="ui.move_to",
                ),
                success_message="绝对定位完成。",
            ),
        )

    def _on_move_relative(self) -> None:
        if not self._ensure_connected():
            return
        profile = self._motion_profile_values()
        if profile is None:
            return
        velocity, accel, _, _ = profile
        try:
            distance = float(self.rel_dist_var.get())
        except ValueError:
            messagebox.showerror("输入错误", "相对距离必须为数字。")
            return

        request_id = make_id("REQ-UI")
        run_id = make_id("RUN-UI")
        self._submit_task(
            "相对移动",
            lambda: self._run_provider_action(
                "相对移动",
                lambda provider: provider.run_axis_action(
                    {
                        "axis_id": provider.axis_id,
                        "action_id": make_id("ACT"),
                        "action_type": AxisActionType.MOVE_BY.value,
                        "target_position_mm": distance,
                        "velocity_mm_s": velocity,
                        "accel_mm_s2": accel,
                        "tolerance_mm": config.DEFAULT_TOLERANCE_MM,
                        "timeout_ms": config.DEFAULT_TIMEOUT_MS,
                        "requires_homed": True,
                        "metadata": {"source": "motor_ui"},
                    },
                    request_id=request_id,
                    run_id=run_id,
                    step_id="ui.move_by",
                ),
                success_message="相对移动完成。",
            ),
        )

    def _on_home(self) -> None:
        if not self._ensure_connected():
            return
        profile = self._motion_profile_values()
        if profile is None:
            return
        _, _, _, home_speed = profile
        request_id = make_id("REQ-UI")

        def task() -> Dict[str, object]:
            provider = self._current_provider()
            provider.set_home_speed(home_speed)
            result = provider.home(request_id=request_id)
            return summarize_provider_result("回零", result, success_message="回零完成。")

        self._submit_task("回零", task)

    def _on_round_trip(self) -> None:
        if not self._ensure_connected():
            return
        profile = self._motion_profile_values()
        if profile is None:
            return
        velocity, accel, _, _ = profile
        try:
            request = RoundTripRequest(
                axis_id=self._current_provider().axis_id,
                action_id=make_id("ROUND"),
                start_position_mm=float(self.round_trip_start_var.get()),
                end_position_mm=float(self.round_trip_end_var.get()),
                cycles=int(self.round_trip_cycles_var.get()),
                velocity_mm_s=velocity,
                accel_mm_s2=accel,
                tolerance_mm=config.DEFAULT_TOLERANCE_MM,
                timeout_ms=config.DEFAULT_TIMEOUT_MS,
                dwell_ms=int(self.round_trip_dwell_var.get()),
                requires_homed=True,
                metadata={"source": "motor_ui"},
            )
        except ValueError:
            messagebox.showerror("输入错误", "往返参数必须全部为数字。")
            return

        request_id = make_id("REQ-UI")
        run_id = make_id("RUN-UI")
        self._submit_task(
            "往返运行",
            lambda: self._run_provider_action(
                "往返运行",
                lambda provider: provider.run_round_trip(
                    request,
                    request_id=request_id,
                    run_id=run_id,
                    step_id="ui.round_trip",
                ),
                success_message="往返运行完成。",
            ),
        )

    def run(self) -> None:
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.mainloop()

    def _on_close(self) -> None:
        self._shutdown.set()
        self._task_queue.put(None)
        try:
            with self._provider_lock:
                self.provider.disconnect()
        finally:
            self.root.destroy()


if __name__ == "__main__":
    MotorControlUI().run()
