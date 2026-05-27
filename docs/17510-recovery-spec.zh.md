# 17510 Error Recovery Spec

## 背景与根因

`NCTOPLC_AXIS_REF.StateDWord` 在 TwinCAT 工程类型表中带有 bit 子项，但它的 IEC 声明是 `DWORD`。因此在 ST 代码中只能把它当作 DWORD 原始值使用，不能写 `NcToPlc.StateDWord.Homed`、`NcToPlc.StateDWord.NotMoving` 或 `NcToPlc.State.*`。这类写法会导致 TwinCAT 编译错误。

## TwinCAT Contract

PLC 工程只发布已经验证可编译的状态：

- `GVL_Axis.gAxisMotion.NcToPlc.ActPos`
- `GVL_Axis.gAxisMotion.NcToPlc.ActVelo`
- `GVL_Axis.gAxisMotion.NcToPlc.ErrorCode`
- PLC 本地 MC 功能块输出和 `GVL_Status.*` 状态

禁止在 PLC ST 中点选 `StateDWord` 的子位。NC raw 状态位由 provider 通过 ADS 直接读取：

- `GVL_Axis.gAxisMotion.NcToPlc.StateDWord`
- `GVL_Axis.gAxisMotion.NcToPlc.AxisState`
- `GVL_Axis.gAxisMotion.NcToPlc.HomingState`
- `GVL_Axis.gAxisMotion.NcToPlc.ErrorCode`

provider 在 Python 侧按位解析 `StateDWord`。当前使用的关键位：

- bit 0: operational
- bit 1: homed
- bit 2: not_moving
- bit 26/27: soft limit exceeded
- bit 28: drive_device_error
- bit 29: motion_commands_locked
- bit 30: io_data_invalid
- bit 31: error

## API Contract

旧 API 路由、请求模型和主要响应字段保持兼容：

- `/api/v1/snapshot`
- `/api/v1/health`
- `/api/v1/connect`
- `/api/v1/disconnect`
- `/api/v1/supervisor-diagnostics`
- `/api/v1/recover`
- 现有 motion/home/jog/stop 路由

新增 API：

- `GET /api/v1/nc-diagnostics`

返回 `nc_diagnostics`，包含：

- `available`
- `connected`
- `state_dword`
- `axis_error_id`
- `axis_state`
- `homing_state`
- `state_flags`

`/api/v1/recover` 保留原有 `state_after`、`fault_cleared`、`snapshot`、`error` 字段，并追加恢复策略字段。

## 17510 Recovery State Machine

17510 定义为 `NC_ENCODER_IO_ERROR_ID = 17510`。

检测来源：

- `snapshot.motion_error_id`
- `snapshot.fault_details.motion_error_id`
- `snapshot.fault_details.axis_error_id`
- ADS raw `NcToPlc.ErrorCode`

恢复流程：

1. 捕获 recover 前 snapshot 和 NC diagnostics。
2. 如果识别为 17510，先尝试停止运动输出。
3. 发送通用 recover backend：清 stop/estop 相关请求并 pulse fault reset。
4. 等待 fault 清除。
5. 若 fault 已清除，provider 仍强制进入 `HOMING_REQUIRED`。
6. 对 17510 永远不允许自动 resume 原运动，不信任当前位置，必须重新 home。

17510 recover 结果追加：

- `recovery_strategy = "NC_ENCODER_IO_ERROR_17510"`
- `requires_rehome = true`
- `resume_allowed = false`
- `position_trusted = false`
- `position_delta_mm`
- `position_within_trust_tolerance`
- `velocity_stopped`
- `diagnostics_available`
- `nc_diagnostics_before`
- `nc_diagnostics_after`

## Verification Rules

TwinCAT 静态校验必须禁止：

- `NcToPlc.StateDWord.`
- `NcToPlc.State.`

Python 测试必须覆盖：

- ADS raw NC diagnostics 读取与 bit 解码。
- 17510 recover 清错后仍要求 rehome，且不允许 resume。
- 新增 `/api/v1/nc-diagnostics` API。
