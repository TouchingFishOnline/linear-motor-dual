# TwinCAT 同机 Provider 方案设计

## 目标

将 Python Provider 从远程 ADS 客户端改为 TwinCAT 目标机本机服务。Provider 在目标机本机通过 ADS 访问 PLC，外部模块只通过 HTTP API 和 Web UI 访问 Provider。

目标不是替换 TwinCAT，而是移除远程 ADS route 作为系统关键链路，降低 ADS 连接不稳定、AMS NetId 配置、防火墙、Secure ADS 和网络抖动对业务控制的影响。

## 当前系统边界

TwinCAT 工程继续负责：

- EtherCAT master。
- HY-CN 驱动器 PDO 映射。
- HomeMover 的 CiA402/PDO 回零。
- MotionMover 的 TwinCAT NC/MC2 运动控制。
- `MAIN.TcPOU` 中的双驱互锁和 supervisor。

Provider 负责：

- FastAPI HTTP API。
- Web UI test console。
- `GVL_Control` 写入和 `GVL_Status` 读取。
- provider-level 校验、状态归一化、诊断、日志和 artifacts。

外部系统不再负责：

- ADS route 配置。
- 远程 AMS NetId 访问。
- 直接写 PLC GVL。

## 目标架构

```text
局域网客户端 / 调度系统 / 浏览器 UI
        |
HTTP: http://<twincat-target-ip>:<provider-port>
        |
Windows 服务: Linear Motor Provider
        |
Python FastAPI + TwinCatSupervisorController
        |
本机 ADS: localhost / 本机 AMS route / Port 851
        |
TwinCAT PLC runtime
        |
EtherCAT master + HY-CN drives
```

## 部署模型

Provider 作为 TwinCAT 目标机上的 Windows 服务运行。

建议默认配置：

- `LINEAR_AXIS_MODE=live`
- `LINEAR_AXIS_AMS_NETID=<目标机本机 AMS NetId>`
- `LINEAR_AXIS_TARGET_IP=127.0.0.1`，若 pyads/本机路由要求不同，则使用目标机本机 IP
- `LINEAR_AXIS_AMS_PORT=851`
- `LINEAR_AXIS_AUTO_CONNECT=true`
- `LINEAR_AXIS_ARTIFACT_ROOT=<固定日志目录>`

服务启动顺序：

1. Windows 启动。
2. TwinCAT runtime 自动进入 Run。
3. PLC project autostart。
4. Provider 服务启动，执行本机 ADS 探测。
5. Provider HTTP API 对外可用。

Provider 服务必须容忍 TwinCAT 启动较慢：启动时 ADS 连接失败不应退出，应进入 degraded 状态并继续重试或允许手动 `/api/v1/connect`。

## HTTP 边界

外部模块只允许调用 provider-level API，不提供任意 raw GVL write。

核心 API：

- `GET /api/v1/health`
- `GET /api/v1/snapshot`
- `GET /api/v1/supervisor-diagnostics`
- `POST /api/v1/connect`
- `POST /api/v1/disconnect`
- `POST /api/v1/system-enable`
- `POST /api/v1/motion-enable`
- `POST /api/v1/set-motion-profile`
- `POST /api/v1/set-home-adopt-position`
- `POST /api/v1/home`
- `POST /api/v1/run-axis-action`
- `POST /api/v1/jog-positive`
- `POST /api/v1/jog-negative`
- `POST /api/v1/stop-jog`
- `POST /api/v1/stop`
- `POST /api/v1/recover`
- `POST /api/v1/reset-fault`

Web UI 仅作为测试台和联调工具，不作为最终安全 HMI。

## ADS 本机策略

Provider 只连接本机 TwinCAT runtime。推荐优先验证三种连接方式：

1. `ams_netid=<本机 AMS NetId>`，`target_ip=127.0.0.1`，`port=851`
2. `ams_netid=<本机 AMS NetId>`，`target_ip=<本机实际 IP>`，`port=851`
3. `ams_netid=127.0.0.1.1.1` 或 TwinCAT 本机默认路由形式，仅在现场确认可用后采用

实际采用哪一种，以 `provider_cli.py doctor --ads-probe` 和真实读 PLC state 为准。

## 安全与网络

短期策略：

- Provider HTTP 只绑定目标机业务网卡，不绑定公网地址。
- Windows 防火墙只允许可信业务 PC 访问 Provider 端口。
- 禁止暴露任意 GVL write endpoint。
- 所有运动命令必须经过 Provider 校验。

中期策略：

- 增加 API token 或 mTLS。
- 增加审计日志：来源 IP、request id、命令、参数、结果、最终 snapshot。
- 为 stop/recover/system disable 保留高优先级通道。

必须明确：Provider 的 `stop` 或 `emergency_stop` 不是硬件安全急停。真正安全链路仍应由电气安全设计负责。

## 健康检查与诊断

Provider health 应分层报告：

- `provider_process`: Python 服务是否运行。
- `http_api`: FastAPI 是否响应。
- `ads_local`: 本机 ADS 是否可连接。
- `plc_runtime`: PLC state 是否可读。
- `supervisor_state`: `GVL_Status.g_sSupervisorState`。
- `motion_state`: ready、busy、fault、homed、position。

诊断命令：

```powershell
python provider_cli.py doctor --target-ip 127.0.0.1
python provider_cli.py doctor --ads-probe --target-ip 127.0.0.1
```

现场验收时需保存 doctor 输出、snapshot、supervisor diagnostics 和一次完整 home/move/stop/recover 的 execution records。

## 错误处理

ADS 连接失败：

- Provider 不退出。
- `health` 返回 degraded/fail。
- `snapshot` 返回 disconnected 状态。
- UI 禁用运动命令，仅允许 connect/health/diagnostics。

TwinCAT runtime 未 Run：

- Provider 保持服务可用。
- doctor 明确报告 PLC state 不可读或非 Run。

运动命令失败：

- 返回结构化错误，不吞异常。
- 记录 request id、命令参数、开始/结束 snapshot。
- stop/recover 尽量清理 jog/move request bits。

## 验收标准

本阶段成功标准：

- 远程业务 PC 不再需要 ADS route 即可控制设备。
- Provider 能在 TwinCAT 目标机重启后自动恢复服务。
- HTTP health 能区分 Provider、ADS、PLC、supervisor 层问题。
- Web UI 能完成 system enable、home、motion enable、move、jog、stop、recover 的联调流程。
- TwinCAT `.tnzip` 不需要修改。

## 剩余风险

- 如果本机 ADS 仍不稳定，需要进一步检查 TwinCAT runtime、pyads/TcAdsDll 版本、PLC task 状态和目标机系统负载。
- 如果目标机 Windows 环境不允许长期运行 Python 服务，需要改为打包 exe 或使用 NSSM/WinSW 管理。
- HTTP 暴露后需要现场网络访问控制，避免误操作。
- 此方案不能解决 TwinCAT 许可证、runtime、NC 轴配置本身的问题。
