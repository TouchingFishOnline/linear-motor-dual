# 直线电机 Provider 设计说明

## 目标

构建一个 `linear-motor-provider`，让软开 PC 上的其他模块可以通过 TwinCAT ADS 远程控制和监控电气 PC 上 TwinCAT runtime 里的直线电机。

Provider 需要提供稳定的控制 API，用于回零、绝对/相对运动、Jog、停止、恢复、健康检查、位置读取和状态读取。测试阶段需要一个 Web UI test console 来调用这些 API，方便联调和验收。

## 约束

- 不修改 `DualMover_Project6_fixed.tnzip`，也不修改任何 TwinCAT PLC 工程内容。
- ADS 侧不能直接控制两台驱动器。ADS 只写 PLC 暴露在 `GVL_Control` 里的请求变量和参数变量。
- PLC `MAIN` supervisor 继续作为 HomeMover / MotionMover 互锁和驱动 permit 的唯一权威。
- Web UI 默认只显示关键状态，不铺开所有 GVL 字段。
- Web UI 保留一个一次性诊断功能，用来抓取 supervisor 相关字段，方便调试。
- `system enable` 和 `motion enable` 必须作为 Web UI 按钮显式暴露，因为 PLC 在 system enable 后必须完成一次回零，才能进入可运动状态。
- Web UI 需要做状态防呆和互斥防呆，例如 home 与 motion 的关系、`jog_positive` 与 `jog_negative` 的互斥。
- 尽量保留现有 `sim` 模式、FastAPI 风格、provider 状态机、artifact 输出和 unittest 测试方式。

## 当前代码结构

ControlScript 项目已经有一套可复用结构：

- `linear_motor_controller.py`：旧版底层 ADS wrapper，目前变量映射仍是单驱动风格。
- `axis_provider.py`：包含 `BaseAxisProvider`、`LiveAxisProvider`、`SimAxisProvider`。
- `api_server.py`：FastAPI 路由。
- `motor_ui.py`：Tkinter UI，目前是直接调用 provider，不是调用 HTTP API。
- `axis_models.py`：Pydantic 数据模型和 provider 状态枚举。
- `axis_artifacts.py`：快照、执行记录和 structured events 的落盘逻辑。
- `tests/`：基于 unittest，使用 sim provider 和 fake live controller 做测试。

当前测试可以通过，但 live ADS 变量名与 TwinCAT 工程不匹配。主要工作是把 live ADS contract 从旧的单驱动变量映射，替换成现在 TwinCAT 工程里的双驱动 supervisor contract。

## TwinCAT PLC ADS 契约

TwinCAT 工程通过 `GVL_Control` 暴露 ADS 请求和参数：

- `g_bReqSystemEnable`
- `g_bReqFaultReset`
- `g_bReqStop`
- `g_bReqHome`
- `g_bReqMotionEnable`
- `g_bReqJogPositive`
- `g_bReqJogNegative`
- `g_bReqMoveAbs`
- `g_rTargetPosition`
- `g_rMoveVelocity`
- `g_rAcceleration`
- `g_rDeceleration`
- `g_rJogVelocity`
- `g_rStopDeceleration`
- `g_rHomeAdoptPosition`

TwinCAT 工程通过 `GVL_Status` 发布状态：

- Home drive / PDO 状态：`g_wHomeStatuswordRaw`、`g_wHomeErrorCode`、`g_bReadyToSwitchOn`、`g_bSwitchedOn`、`g_bOperationEnabled`、`g_bFault`、`g_bHomeTargetReached`、`g_bHomeAttained`、`g_bHomingError`、`g_bHomeFinished`、`g_sStatus`
- Supervisor / interlock 状态：`g_bPermitHomeDriveEnable`、`g_bPermitMotionDriveEnable`、`g_bInterlockFault`、`g_bHomeDoneLatched`、`g_bMotionPositionAdopted`
- Motion drive 状态：`g_bMotionDriveReady`、`g_bMotionBusy`、`g_bMotionError`、`g_nMotionErrorID`、`g_rMotionActualPosition`、`g_rMotionActualVelocity`、`g_sSupervisorState`、`g_sMotionStatus`

## PLC `MAIN` 状态机理解

`MAIN` 里实现了一个 supervisor 状态机：

- `0 IDLE`：两台驱动器 permit 都关闭。若 `g_bReqSystemEnable=TRUE` 且 `g_bReqHome=TRUE`，进入回零准备；若 `g_bReqSystemEnable=TRUE`、`g_bReqMotionEnable=TRUE` 且 `bHomeDoneLatched=TRUE`，进入运动准备。
- `10 HOME_PREPARE`：准备启用 HomeMover。此时 MotionMover 必须先关闭。
- `20 HOMING_WITH_HOME_DRIVE`：HomeMover permit 打开，MotionMover permit 关闭。回零完成后锁存 `bHomeDoneLatched`，然后进入关闭 HomeMover 的阶段。若 Home drive fault 或 homing error，进入 fault。
- `30 HOME_DONE_DISABLE_HOME_DRIVE`：两台驱动器 permit 都关闭，等待 HomeMover operation enabled 变为 false，然后进入运动准备。
- `40 MOTION_PREPARE`：MotionMover permit 打开，等待 NC power status。
- `50 MOTION_ZERO_ADOPT`：调用 `MC_SetPosition`，用 `g_rHomeAdoptPosition` 把 MotionMover 坐标采用到回零后的坐标系。
- `60 MOTION_READY`：MotionMover permit 打开，可以执行 `g_bReqMoveAbs` 和 Jog。若 `g_bReqMotionEnable=FALSE`，返回 idle；若 `g_bReqHome=TRUE`，重新进入回零准备。
- `900 FAULT`：两台驱动器 permit 都关闭。

ADS 侧必须遵守这些行为：

- `g_bReqSystemEnable` 是保持型请求。置为 `FALSE` 时 PLC 会回到 `IDLE`，并清除 `bHomeDoneLatched`、`bHomeCommandIssued`、`bMotionPositionAdopted`。
- `g_bReqHome` 不是简单打一拍的脉冲。Provider 要保持它直到 PLC 进入回零过程并锁存 home command，或直到完成/故障；随后必须释放它。不能让它一直保持到 `MOTION_READY`，否则 `nState=60` 时会再次触发回零流程。
- `g_bReqMoveAbs` 是通过 `R_TRIG` 取上升沿的命令。它只在 `MOTION_READY`、`g_bMotionPositionAdopted=TRUE`、非 stop、非 jog 时有效。
- Jog 是电平控制。PLC 只有在 `g_bReqJogPositive XOR g_bReqJogNegative` 为真时才运行 `MC_MoveVelocity`。清掉两个 jog bit 会通过 `MC_Stop` 停止 Jog。
- `g_bReqStop` 是进入 `MC_Stop.Execute` 的电平信号。Provider stop 应该清除 move/jog 请求，置位 stop，等待运动不再 busy 或超时后释放 stop。
- PLC 已经检查并阻止 HomeMover 和 MotionMover permit 同时打开。Provider 仍然应该避免发出冲突请求，这样日志和 UI 状态更容易理解。

## Provider API 设计

保留当前 provider-centered API 形态，并扩展以适配现在的 TwinCAT contract。

核心方法：

- `capabilities()`
- `health()`
- `snapshot(request_id=None)`
- `capture_supervisor_diagnostics(request_id=None)`
- `set_system_enable(enabled, request_id=None)`
- `set_motion_enable(enabled, request_id=None)`
- `set_motion_profile(velocity_mm_s, accel_mm_s2, decel_mm_s2, stop_decel_mm_s2=None)`
- `set_home_adopt_position(position_mm)`
- `home(request_id=None)`
- `run_axis_action(axis_action, request_id=None, run_id=None, step_id=None)`
- `move_to(...)` / `move_by(...)` 可以继续通过 `AxisAction` 表达，也可以增加薄封装 API。
- `jog_positive(request_id=None)`
- `jog_negative(request_id=None)`
- `stop_jog(request_id=None)`
- `stop(request_id=None)`
- `recover(request_id=None)`
- `reset_fault(request_id=None)`

`emergency_stop` 不应被表述为硬件安全急停，除非 PLC/电气设计明确暴露了真正的 safety path。若为了兼容旧 API 保留它，需要明确说明它只是 provider 级 stop/system-disable 行为，不是安全等级急停。

## Live ADS Adapter 设计

推荐新增一个专门的 adapter，例如 `TwinCatSupervisorController`，而不是在旧 `LinearMotorController` 上继续堆单驱动和双驱动两套变量名。

原因是旧 `LinearMotorController` 当前映射的是 `g_bEnableAxis`、`g_bHomeStart`、`g_bExecuteMoveAbsolute` 等旧变量，而 TwinCAT 工程实际暴露的是 `g_bReqSystemEnable`、`g_bReqHome`、`g_bReqMoveAbs` 等 supervisor 变量。新增 adapter 可以避免两套 contract 混在一起。

Adapter 职责：

- 连接/断开 ADS。
- 读取标准化 feedback，用于 provider snapshot。
- 按需读取完整 supervisor diagnostics。
- 写运动参数。
- 写 home adopt position。
- 执行 home、move absolute、jog、stop jog、stop、recover/reset 等安全命令序列。
- 发命令前清理互斥请求位。
- stop/recover/disconnect 后尽量把 jog 和 move 请求位留在已知安全状态。

命令序列：

- `home`：设置 `g_bReqSystemEnable=TRUE`，清理 motion/jog/move 请求；设置 `g_bReqHome=TRUE`；等待 PLC 进入 homing 状态、出现 `HOME_START` 或完成/故障；随后释放 `g_bReqHome`，避免到 `MOTION_READY` 后重新触发回零。完成条件以 `g_bHomeDoneLatched=TRUE` 且无 home fault / homing error 为准。
- `move_to`：确保 `g_bReqSystemEnable=TRUE` 和 `g_bReqMotionEnable=TRUE`；等待 `g_sSupervisorState='MOTION_READY'` 且 `g_bMotionPositionAdopted=TRUE`；写目标位置、速度、加速度、减速度；对 `g_bReqMoveAbs` 打上升沿。动作完成由 provider polling 判断 motion complete 和位置误差。
- `move_by`：读取当前 `g_rMotionActualPosition`，计算绝对目标，然后走 `move_to`。
- `jog_positive` / `jog_negative`：确保 motion ready；一个 jog bit 置 true，另一个置 false。
- `stop_jog`：清掉两个 jog bit，并等待 motion busy / active 收敛。
- `stop`：清掉 jog 和 move 请求；置位 `g_bReqStop`；等待 `g_bMotionBusy=FALSE` 或超时；随后释放 stop。
- `recover/reset`：清理命令位；对 `g_bReqFaultReset` 打脉冲；如果 recover 前 `g_bReqSystemEnable=TRUE`，recover 后继续保持 `g_bReqSystemEnable=TRUE`。Recover 策略上不强制重新 home，provider 继续以 PLC 状态判断当前是否 homed / motion ready。

## Snapshot 与 Diagnostics

默认 snapshot 只返回稳定的 provider 级状态：

- `axis_id`
- `provider_mode`
- `state`
- `is_homed`
- `position_mm`
- `target_position_mm`
- `velocity_mm_s`
- `drive_ready`
- `fault_code`
- `status_message`
- `home_status`
- `motion_status`
- `supervisor_state`

一次性 supervisor diagnostics 返回更详细字段：

- 前面列出的 supervisor/interlock 状态字段。
- Home drive decoded status bits。
- Motion error ID。
- 相关 `GVL_Control` 请求位的读回值，仅用于排查问题。

普通 UI 默认不展示全部 diagnostics。只有用户点击 `Capture Supervisor Diagnostics` 时才抓取并显示。

## Web UI Test Console

新增一个浏览器 UI，用于联调和测试 provider API。UI 应通过 FastAPI 调用 provider，不直接 import Python provider 类。

默认界面包括：

- 连接区：mode、AMS NetId、ADS port、connect、disconnect、health。
- 关键状态区：provider state、position、velocity、homed、ready、fault、supervisor state、motion status。
- 运动参数区：velocity、acceleration、deceleration、stop deceleration。
- 回零控制区：home adopt position、home、reset fault。
- 位置运动区：target、relative distance、tolerance、timeout、move to、move by。
- Jog 控制区：jog velocity、jog negative、jog positive、stop jog。
- 系统控制区：system enable、motion enable、stop、recover。System/motion enable 必须是 provider 命令，不是 raw GVL write。
- 诊断和日志区：latest snapshot、一次性 supervisor diagnostics、request/response log。

这个 UI 是 provider API 的测试台，不是最终机器 HMI。

UI 防呆规则：

- 在 system enable 未打开、或尚未完成回零之前，禁用 `motion enable`、`move_to`、`move_by` 和 jog 控件。
- 运动或 jog 活跃时禁用 `home`。
- jog 活跃时禁用 `move_to` / `move_by`。
- `jog_positive` 和 `jog_negative` 必须互斥。启动一个方向前必须先清掉另一个方向。
- 只要 provider 已连接且可能存在 motion 或 jog，`stop` 应保持可用。
- faulted 状态下允许 `recover`，并且 recover 不强制把 `g_bReqSystemEnable` 置为 false。
- 按钮禁用时，UI 应给出简短原因，避免操作者不知道下一步该做什么。

## HTTP API 路由

保留现有路由，并新增聚焦路由：

- `GET /api/v1/capabilities`
- `GET /api/v1/health`
- `GET /api/v1/snapshot`
- `GET /api/v1/supervisor-diagnostics`
- `POST /api/v1/system-enable`
- `POST /api/v1/motion-enable`
- `POST /api/v1/set-motion-profile`
- `POST /api/v1/set-home-adopt-position`
- `POST /api/v1/home`
- `POST /api/v1/stop`
- `POST /api/v1/recover`
- `POST /api/v1/reset-fault`
- `POST /api/v1/run-axis-action`
- `POST /api/v1/jog-positive`
- `POST /api/v1/jog-negative`
- `POST /api/v1/stop-jog`
- `POST /api/v1/sim/faults`

System enable / motion enable 路由是 Web UI 必需能力，但它们必须是有校验的 provider-level command，不能设计成任意 raw GVL write endpoint。

## Simulation

扩展 `SimAxisProvider`，让 Web UI 和 API 测试可以走同一套路径：

- 模拟 `jog_positive` / `jog_negative`：按连续速度运动，直到 `stop_jog`。
- 模拟 motion profile 更新。
- 在 snapshot 中模拟 supervisor labels。
- 返回合理的 supervisor diagnostics，但不假装它是真实 TwinCAT 数据。

Simulation 不需要完整复刻 PLC 状态机，但要保持 provider contract 的行为一致。

## 测试策略

沿用当前 unittest 风格。

新增或更新测试：

- ADS adapter 写入正确的 supervisor symbols。
- System enable 和 motion enable 的 API / UI 调用走 provider-level command，而不是任意 raw GVL 写入。
- Home sequence 会释放 `g_bReqHome`，不会把它卡在 true。
- Move absolute 会等到 motion ready / adopted 后才 pulse `g_bReqMoveAbs`。
- Jog positive 和 jog negative 互斥。
- Stop jog 会清掉两个 jog bit。
- Stop 会清 jog/move 请求，并在完成或超时后释放 stop。
- Snapshot 正确映射 supervisor 字段。
- Supervisor diagnostics 与默认 snapshot 分离。
- API 覆盖 jog、motion profile、diagnostics、reset fault。
- UI 防呆逻辑或静态 helper 测试覆盖 home/motion gating 和 jog 方向互斥。
- 如果 Web UI 作为 FastAPI static asset 提供，则测试静态页面路由。

## 已确认决策

- `system enable` 和 `motion enable` 必须作为 Web UI 按钮和 provider-level API 命令显式暴露。
- System enable 之后，操作者必须先完成一次回零，才能进入运动相关流程；UI 要明确体现这个依赖关系。
- `recover()` 在 system enable 已经为 true 时保持 `g_bReqSystemEnable=TRUE`，策略上不强制重新 home。
- 现有 Tkinter UI 可以保留，但 Web UI 是最终想要的 provider test console / 后续目标界面。
