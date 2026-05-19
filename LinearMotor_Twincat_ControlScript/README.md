# Linear Motor Provider

单轴直线电机 Provider，实现了统一的控制层、HTTP API、桌面 UI，以及 `live` / `sim` 两种运行模式。

当前仓库的目标不是单纯做一个 Tkinter 控制脚本，而是提供一套可复用的轴控制 Provider 契约：

- `live` 模式通过 TwinCAT ADS 与真实 PLC 通信
- `sim` 模式使用内部状态机模拟回零、运动、停止、恢复、超时和故障
- 对外暴露 FastAPI 接口
- 桌面 UI 与 HTTP API 复用同一套 Provider 逻辑
- 自动输出快照、执行记录、结构化事件

## 主要能力 

- 标准状态机：`DISCONNECTED`、`FAULTED`、`HOMING_REQUIRED`、`IDLE`、`MOVING`、`STOPPED`、`RECOVERING`
- 基础动作：`home`、`move_to`、`move_by`、`stop`、`recover`
- 静态校验：目标越界、未回零、非法状态、速度/加速度限制、超时参数检查
- 往返运动：通过 helper 顺序执行多段 `move_to`
- 证据输出：
  - `AxisSnapshot`
  - `AxisExecutionRecord`
  - structured events

## 代码结构

- `config.py`
  - 默认参数、TwinCAT 变量映射、行程限制、artifact 输出目录
- `linear_motor_controller.py`
  - 底层 ADS 访问封装，仅服务 `live` 模式
- `axis_models.py`
  - 枚举、请求/响应模型、错误模型、执行记录模型
- `axis_artifacts.py`
  - 快照、执行记录、结构化事件落盘
- `axis_provider.py`
  - `BaseAxisProvider`
  - `LiveAxisProvider`
  - `SimAxisProvider`
- `api_server.py`
  - FastAPI 对外接口
- `motor_ui.py`
  - Tkinter 桌面 UI
- `tests/`
  - provider、API、ADS wrapper 的自动化测试

## 快速开始

安装依赖：

```bash
pip install -r requirements.txt
```

运行 API：

```bash
python api_server.py
```

运行桌面 UI：

```bash
python motor_ui.py
```

运行测试：

```bash
python -m unittest discover -s tests -v
```

## Doctor / ADS 诊断 CLI

运行本地可自动检查的 ADS 与 provider 部署项：

```bash
python provider_cli.py doctor
```

机器可读输出：

```bash
python provider_cli.py doctor --json
```

默认不会真实打开 ADS 连接，因此适合在 route 尚未建立时先检查本机环境。当前会检查：

- Python 版本与 `pyads` / `fastapi` / `uvicorn` / `pydantic` 依赖
- provider 关键文件、`LINEAR_AXIS_MODE`、AMS NetId、PLC ADS port
- 从 AMS NetId 推导的目标 IP
- 目标 TwinCAT runtime 的 `TCP 48898` 和 Secure ADS `TCP 8016` 可达性
- Windows 本机入站防火墙规则里是否能看到 ADS 相关端口
- 本地 API `/api/v1/health`、`/ui`、`/ui-bilingual`
- 是否能在 Python 控制路径中找到远程控制 heartbeat/watchdog 相关实现痕迹

当 ADS route 和 runtime 预计已经准备好后，可以加上实测：

```bash
python provider_cli.py doctor --ads-probe
```

`--ads-probe` 会尝试打开 ADS 连接并读取 PLC state。若 ADS 尚未配置完成，失败会以诊断告警形式输出，不会修改 TwinCAT 工程或写 PLC 变量。

可选参数：

- `--api-url http://127.0.0.1:8000`：指定 provider API 地址
- `--timeout-s 1.0`：指定网络与系统命令检查超时
- `--strict`：存在 warning 时返回非零退出码，便于 CI 或现场脚本拦截

## 运行模式

### `sim`

适合本地开发、调试接口、测试状态流转。

支持的模拟行为：

- 上电后进入 `HOMING_REQUIRED`
- `home` 后进入 `IDLE`
- `move_to` / `move_by`
- `stop`
- `recover`
- `timeout`
- fault injection
- 行程上下限检查
- 位置连续变化

### `live`

适合连接真实 TwinCAT PLC。

默认使用的环境变量：

- `LINEAR_AXIS_MODE=live|sim`
- `LINEAR_AXIS_AMS_NETID=<ams net id>`
- `LINEAR_AXIS_TARGET_IP=<plc ip>` (optional, required when the PLC AMS NetId first four octets are not the PLC IP)
- `LINEAR_AXIS_AMS_PORT=<port>`
- `LINEAR_AXIS_AUTO_CONNECT=true|false`
- `LINEAR_AXIS_ARTIFACT_ROOT=<artifact directory>`

默认 ADS 配置也可以直接在 `config.py` 中修改。

注意事项：

- `live` 模式依赖 TwinCAT ADS 运行库
- 若当前环境缺少 `TcAdsDll.dll`，`sim` 模式和测试仍可运行，但 `live` 模式无法真正联机

## Provider 契约

Provider 暴露的方法：

- `capabilities()`
- `health()`
- `snapshot(request_id=None)`
- `validate_axis_action(axis_action, request_id=None)`
- `home(request_id=None)`
- `stop(request_id=None)`
- `recover(request_id=None)`
- `run_axis_action(axis_action, request_id=None, run_id=None, step_id=None)`
- `run_round_trip(round_trip_request, request_id=None, run_id=None, step_id=None)`

核心动作类型：

- `move_to`
- `move_by`
- `home`

说明：

- `round_trip` 不是新的 `action_type`
- 往返运动由 helper 组合多个 `move_to` 完成

## 数据模型

### `AxisAction`

关键字段：

- `axis_id`
- `action_id`
- `action_type`
- `target_position_mm`
- `velocity_mm_s`
- `accel_mm_s2`
- `tolerance_mm`
- `timeout_ms`
- `requires_homed`
- `metadata`

示例：

```json
{
  "axis_id": "linear-axis-01",
  "action_id": "act_001",
  "action_type": "move_to",
  "target_position_mm": 120.0,
  "velocity_mm_s": 50.0,
  "accel_mm_s2": 100.0,
  "tolerance_mm": 0.2,
  "timeout_ms": 15000,
  "requires_homed": true,
  "metadata": {
    "source": "run_orchestration",
    "reason": "move_to_scan_pose"
  }
}
```

### `AxisSnapshot`

关键字段：

- `axis_id`
- `provider_mode`
- `state`
- `is_homed`
- `position_mm`
- `target_position_mm`
- `velocity_mm_s`
- `fault_code`
- `limit_state`
- `timestamp`

### `AxisExecutionRecord`

关键字段：

- `request_id`
- `run_id`
- `step_id`
- `action_id`
- `provider`
- `mode`
- `requested_action`
- `started_at`
- `ended_at`
- `outcome`
- `final_position_mm`
- `error`
- `snapshot_refs`

## HTTP API

路由列表：

- `GET /api/v1/capabilities`
- `GET /api/v1/health`
- `GET /api/v1/snapshot`
- `POST /api/v1/validate-axis-action`
- `POST /api/v1/home`
- `POST /api/v1/stop`
- `POST /api/v1/recover`
- `POST /api/v1/run-axis-action`
- `POST /api/v1/run-round-trip`
- `POST /api/v1/sim/faults`

示例：获取能力

```bash
curl http://127.0.0.1:8000/api/v1/capabilities
```

示例：执行回零

```bash
curl -X POST http://127.0.0.1:8000/api/v1/home ^
  -H "Content-Type: application/json" ^
  -d "{\"request_id\":\"REQ-HOME-001\"}"
```

示例：执行绝对定位

```bash
curl -X POST http://127.0.0.1:8000/api/v1/run-axis-action ^
  -H "Content-Type: application/json" ^
  -d "{\"request_id\":\"REQ-AXIS-0004\",\"run_id\":\"RUN-0001\",\"step_id\":\"move.scan_pose\",\"axis_action\":{\"axis_id\":\"linear-axis-01\",\"action_id\":\"act_001\",\"action_type\":\"move_to\",\"target_position_mm\":120.0,\"velocity_mm_s\":50.0,\"accel_mm_s2\":100.0,\"tolerance_mm\":0.2,\"timeout_ms\":15000,\"requires_homed\":true}}"
```

示例：sim 模式注入故障

```bash
curl -X POST http://127.0.0.1:8000/api/v1/sim/faults ^
  -H "Content-Type: application/json" ^
  -d "{\"request_id\":\"REQ-FAULT-001\",\"code\":\"AXIS_FAULTED\",\"message\":\"Injected\"}"
```

## 桌面 UI

启动：

```bash
python motor_ui.py
```

UI 当前支持：

- `live` / `sim` 模式切换
- 连接 / 断开
- 速度、加速度、减速度、回零速度设置
- `Enable Axis` / `Disable Axis`
- `Reset Fault`
- `Recover`
- `Stop`
- `Set Zero`
- `Move To`
- `Move By`
- `Home Axis`
- `Round Trip Helper`
- 实时显示标准化快照状态

## Artifact 输出

默认输出目录：

```text
runtime_artifacts/axis_provider/
```

内容：

- `snapshots/*.json`
- `executions/*.json`
- `events/structured_events.jsonl`

structured events 当前至少包含：

- `axis.home.started`
- `axis.home.completed`
- `axis.move.started`
- `axis.move.completed`
- `axis.stop.triggered`
- `axis.recover.started`
- `axis.fault.detected`

## 错误码

当前已支持或已映射的主要错误：

- `ADS_NOT_CONNECTED`
- `AXIS_FAULTED`
- `HOMING_REQUIRED`
- `TARGET_OUT_OF_RANGE`
- `ACTION_TIMEOUT`
- `ACTION_REJECTED_IN_STATE`

另外还补充了：

- `UNKNOWN_AXIS_ID`
- `INVALID_MOTION_PROFILE`
- `LOW_TIMEOUT`

## 自动化测试

当前测试覆盖：

- sim provider 的回零、定位、往返、停止、恢复、超时
- API 路由的能力查询、回零、动作执行、故障注入
- ADS wrapper 的连接、反馈读取、变量写入序列

运行命令：

```bash
python -m unittest discover -s tests -v
```
