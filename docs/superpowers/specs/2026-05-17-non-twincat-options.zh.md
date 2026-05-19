# 线性电机控制栈替代方案备忘录

## 背景

当前系统通过 Python Provider 使用 TwinCAT ADS 远程访问 TwinCAT PLC。TwinCAT 工程本身不仅承担通信转发，还承担 EtherCAT master、HomeMover 的 CiA402/PDO 回零、MotionMover 的 TwinCAT NC/MC2 运动轴，以及双驱互锁 supervisor。

因此，替代方案需要分清两个目标：

- 摆脱远程 ADS 不稳定：保留 TwinCAT runtime，把 Provider 移到 TwinCAT 目标机本机。
- 摆脱 TwinCAT：重新实现 EtherCAT master、CiA402 状态机、运动控制和 supervisor。

设备资料显示 HY-CN / STEP CN6 驱动器支持 EtherCAT CoE、CiA402、PDO/SDO、DC Sync0 和 FreeRun。默认 PDO 为：

- RxPDO：`6040 Controlword`、`6060 Mode`、`607A Target position`、`60FF Target velocity`、`6071 Target torque`
- TxPDO：`603F Error`、`6041 Statusword`、`6061 Mode display`、`6064 Actual position`、`606C Actual velocity`、`60F4 Following error`、`60FD Digital inputs`

## 方案一：TwinCAT runtime 保留，Provider 同机部署

### 架构

```text
外部 UI / 调度 / 业务系统
        |
HTTP
        |
Provider FastAPI 服务，运行在 TwinCAT 目标机本机
        |
localhost ADS
        |
TwinCAT PLC + NC + EtherCAT master
        |
HY-CN 驱动器
```

### 设计要点

- 远程系统只访问 HTTP API，不直接配置 ADS route。
- ADS 只在 TwinCAT 目标机本机使用，减少 AMS NetId、Secure ADS、远程路由、防火墙和网络抖动带来的不确定性。
- TwinCAT 继续负责实时控制和已验证的 PLC supervisor。
- Provider 负责对外 API、参数校验、状态归一化、日志、诊断和 UI。

### 优点

- 工程量最小，最适合短期止血。
- 不重写 EtherCAT master、NC 轴和 supervisor。
- 当前 Python Provider/FastAPI/Web UI 可以复用。
- 现场问题边界清晰：外部网络问题看 HTTP，运动控制问题看本机 TwinCAT。

### 缺点

- 仍依赖 TwinCAT runtime 和本机 ADS。
- 需要在 TwinCAT 目标机部署 Python 服务、Windows 服务、自启动、日志和端口策略。
- 如果 TwinCAT PLC 或 ADS DLL 本身异常，方案不能彻底规避。
- HTTP 需要做访问控制，不能把运动命令无保护地暴露到局域网。

### 适用判断

作为第一阶段推荐方案。目标是快速提高系统稳定性，同时保留现有 TwinCAT 工程中已经验证过的实时控制逻辑。

## 方案二：SOEM

### 架构

```text
Provider HTTP API
        |
IPC / gRPC / 本机命令接口
        |
C/C++ 或 Rust EtherCAT 控制 daemon
        |
SOEM
        |
专用网卡
        |
HY-CN 驱动器
```

SOEM 是轻量 EtherCAT master library，用于开发 EtherCAT MainDevice，可用于 Linux 和 Windows。参考：[OpenEtherCATsociety/SOEM](https://github.com/OpenEtherCATsociety/SOEM)。

### 设计要点

- 不建议让 Python 直接承担 EtherCAT 周期循环。
- 实时 PDO 循环、CiA402 状态机、错误恢复和 watchdog 放在常驻 daemon。
- Provider 继续负责 HTTP API、UI、业务参数校验和记录。
- PoC 阶段先做单驱，再复制当前 TwinCAT 双驱 supervisor。

### 建议 PoC 顺序

1. 扫描从站，确认 vendor/product/revision。
2. 按 ESI 默认 PDO 建立过程数据布局。
3. 驱动器进入 OP。
4. 周期读写 PDO。
5. 实现 CiA402 fault reset、shutdown、switch on、enable operation。
6. 实现 HM 回零和 PP 点位运动。
7. 加入双驱互锁和当前 `MAIN.TcPOU` 的 supervisor 行为。
8. 最后再考虑 CSP/CSV 和 DC Sync0。

### 优点

- 开源、轻量、适合快速证明非 TwinCAT 控制可行。
- 对标准 CiA402/PDO 驱动器 bring-up 成本较低。
- 控制 daemon 可独立于现有 Provider 演进。

### 缺点

- SOEM 是库，不是完整运动控制平台。
- CiA402、轨迹规划、双驱互锁、诊断恢复都需要自己写。
- 从“能动”到“现场可靠”仍有较大工程量。
- Windows 上可用于实验，但不适合严肃实时运动控制；生产应偏向 Linux RT。

### 适用判断

适合作为非 TwinCAT 技术验证。若目标是在较短时间证明 HY-CN 可以脱离 TwinCAT 被控制，SOEM 是较好的 PoC 起点。

## 方案三：IgH / EtherLab EtherCAT Master

### 架构

```text
Provider HTTP API
        |
IPC
        |
实时控制进程
        |
IgH master domain process data
        |
Linux RT kernel + 专用网卡
        |
HY-CN 驱动器
```

EtherLab 官方说明 IgH EtherCAT Master 是 Linux 开源 EtherCAT master，生产系统推荐使用 `stable-1.6` 分支。参考：[EtherLab EtherCAT Master](https://etherlab.org/en_GB/ethercat)。

### 设计要点

- 使用 Linux 裸机或工业 PC，不建议虚拟化。
- EtherCAT 网卡应独占，避免和普通业务网络混用。
- 配合 PREEMPT_RT、systemd、固定 CPU/调度策略、日志和 watchdog。
- 仍需实现 CiA402 controller 和业务 supervisor。

### 优点

- 更适合长期 Linux 生产部署。
- master、domain、诊断和系统集成能力比 SOEM 更完整。
- 与实时 Linux 生态契合，适合固定周期过程数据。

### 缺点

- Linux only，部署涉及 kernel module、网卡绑定、实时内核、权限和启动顺序。
- 学习和维护成本高于 SOEM。
- 不自动提供运动业务层，双驱互锁、home/move/stop/recover 仍需自研。

### WSL 可行性

WSL 可用于开发和编译，不应作为真实 EtherCAT 控制运行环境。

原因：

- WSL2 的网络接口是虚拟化抽象，不是给 EtherCAT master 独占物理网卡的实时控制环境。参考：[Microsoft WSL networking](https://learn.microsoft.com/en-us/windows/wsl/networking)。
- IgH 通常需要 Linux kernel master/module 与真实网卡绑定。WSL 支持部分内核配置能力，但这不等价于工业实时网卡直通。参考：[Microsoft WSL configuration](https://learn.microsoft.com/en-us/windows/wsl/wsl-config)。
- EtherCAT 需要二层原始帧、稳定周期、低抖动和 watchdog，WSL 的目标是开发兼容性，不是工业实时控制。

WSL 可以用于：

- 编译 SOEM/IgH 相关代码。
- 开发 Provider API、仿真和单元测试。
- 解析 ESI、生成 PDO struct。
- 离线测试 CiA402 状态机。

WSL 不应用于：

- 真实连接 HY-CN 跑 EtherCAT。
- 验证 DC Sync、周期抖动、watchdog。
- 生产运动控制。

## 推荐路线

第一阶段走方案一：Provider 同机部署，ADS 只走本机，外部只暴露 HTTP。

并行保留一个非 TwinCAT PoC：

- 若目标是快速验证，选 SOEM。
- 若目标是未来生产替代 TwinCAT，选 IgH + PREEMPT_RT + 专用网卡。
- WSL 只作为开发环境，不作为控制运行环境。
