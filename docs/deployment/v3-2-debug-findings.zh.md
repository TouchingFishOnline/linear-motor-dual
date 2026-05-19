# v3.2 TwinCAT Provider 调试记录

日期：2026-05-19

## 背景

本轮调试目标是把 v3.2 对应的 TwinCAT 工程和 `LinearMotor_Twincat_ControlScript` 跑在负责 TwinCAT runtime 的本机上，由本机通过 ADS 连接 PLC，再对外开放 HTTP API 给其他设备做远程控制。

最终验证路径：

```text
远程设备 -> HTTP API / Web UI -> TwinCAT 本机 Provider -> 本机 ADS -> PLC port 851 -> NC / EtherCAT / 直线电机
```

本机测试和远程测试均已通过。

## 已确认的关键问题

### 1. v3.2 TwinCAT 包恢复需要完整工程结构

早期只看 `.tnzip` 容易误判，因为有些包不是当前 v3.2 测试版本，且恢复 TwinCAT 工程时还需要 `.sln` 等结构参考。后续排查时以 `D:\dev\twincat-linear-motor` 下完整项目结构作为恢复参考，只处理当前 v3.2 对应包，避免混用旧包。

### 2. 回零请求脉冲过短

现象：调用 provider home 后，PLC 侧 `ReqHomeStart` 很快从 `TRUE` 回到 `FALSE`，状态只短暂进入 `HOME_START` / `REQ_HOME_WAITING_FOR_SUPERVISOR`，现场看不到电机动作。

判断：provider 把 `g_bReqHome` 当成一次普通短脉冲，释放太快；PLC 状态机还没可靠锁存启动条件。

处理：provider 在发起 home 时先清 `g_bReqHome`，再置 `TRUE`，并等待 PLC 进入 `HOME_START` 或 `home_done_latched` 后再释放。这样 PLC 有机会稳定锁存回零请求。

### 3. 回零完成判断不能只看驱动原始 bit

现场说明里明确：

- 是否允许进入运动：看 `g_bHomeDoneLatched`
- 当前 HM 状态组合：看 `g_bHomeTargetReached` / `g_bHomeAttained` / `g_bHomingError` / `g_bHomeFinished`
- 驱动 bit15 历史/保持标志：看 `g_bHomeFinishedRaw`，只作诊断

结论：`g_bHomeFinishedRaw = TRUE` 但 `g_bHomeFinished = FALSE` 不一定是 PLC 错；`HomeMover` 完成后下使能，驱动 `Home attained` bit 可能回落。流程判断以 `g_bHomeDoneLatched = TRUE` 为准。

### 4. 回零一路走不停的现场原因不是软件

现象：回零开始后电机持续运动，没有按方法 19 的预期停下。

最终根因：负责回零的光电传感器未上电。

处理：传感器上电后回零正常。此问题记录为现场电气/传感器条件问题，不归因于 provider 或 PLC 状态机。

### 5. UI 状态曾经是点击后才刷新

现象：状态卡片里的 position、motion status 等在不点击按钮时不更新，测试人员无法判断 Jog 是否结束、当前位置是否变化。

处理：Web UI 增加持续 snapshot 刷新。连接状态下约每 300 ms 刷新 `/api/v1/snapshot`，断开状态下降为约每 1000 ms。

### 6. `MOVING...` 误判和速度噪声

现象：刚打开状态显示仍是 `MOVING...`，但实际没有运动。现场可见速度有轻微震荡。

判断：provider 根据速度判断 active motion 时阈值过低，容易把静态噪声当运动。

处理：提高 `velocity_mm_s` 的有效运动阈值，避免小幅震荡导致 UI 长期显示 moving。

### 7. Move/Jog 不应自动 Motion Enable/Disable

结论：

- Move / Jog 不允许自动开启 motion enable。
- Move / Jog 结束后不应自动 motion disable。
- 用户应显式执行 System Enable、Home、Motion Enable，再 Move/Jog。

处理：provider 对 Move/Jog 增加 motion enable 前置校验；Web UI 在 `permit_motion_drive_enable` 不满足时禁用 Move/Jog。

### 8. Enable/Disable 缺少防呆和真实反馈

现象：System 未 enable 时，disable 仍可点；Motion enable/disable 后用户只能靠 snapshot 猜是否成功。

处理：enable 类 API 返回 `requested_enabled`、`actual_enabled`、`verified`、`permit_home_drive_enable`、`permit_motion_drive_enable` 等反馈。Web UI 显示最近一次命令反馈，便于判断 PLC 是否真的接收到了请求。

### 9. Disconnect 显示不可信

现象：右上角 Connect/Disconnected 点断开后状态变化不明显，用户不知道是否真的断开。

处理：provider 增加手动断开语义，避免自动重连立即把状态拉回 connected；UI 通过持续 snapshot 刷新反映实际连接状态。

### 10. MoveAbs 请求也需要锁存等待

现象：旧版存在 action timeout，MoveAbs 请求可能被 provider 提前释放，PLC 侧未可靠进入 motion move abs。

处理：MoveAbs 请求保持到 PLC 进入 `MOTION_MOVE_ABS` 或 `motion_busy` 后再释放，避免短脉冲丢失。

### 11. UI 速度写入只影响 Move，不影响 Jog

现象：UI 上设置速度后，Jog 速度没有写入 PLC。

根因：PLC 中 MoveAbs 用 `GVL_Control.g_rMoveVelocity`，Jog/MoveVel 用 `GVL_Control.g_rJogVelocity`；provider 的 `set-motion-profile` 之前只写了 `g_rMoveVelocity`。

处理：`set-motion-profile` 同时写 `g_rMoveVelocity` 和 `g_rJogVelocity`，并返回 `actual_move_velocity_mm_s`、`actual_jog_velocity_mm_s`、`verified` 读回结果。

### 12. NC error 17510 不是普通 recover 能解决的问题

现象：回零后运动时报 fault，recover 后仍是 `MOTION_ERROR_17510`，并伴随 `drive_ready=false`、`controller_homed=false`。

判断：Beckhoff 文档中 17510 对应 encoder I/O data invalid，典型关联 EtherCAT `WcState`、从站离开 OP、Working Counter error、runtime 负载或 jitter。当前 TwinCAT 工程也把 `WcState` 映射到了 NC drive/encoder 的 `nState4`。

结论：这类错误不能只靠 provider 盲目 recover。如果底层 I/O invalid 还在，NC 轴会持续丢 reference/homed。

建议：

- 现场出现 17510 时先看 EtherCAT 从站是否 OP、WcState 是否异常、Event Logger 是否有 Working Counter 或同步错误。
- provider 后续可把 `motion_error_id=17510` 翻译成更明确的用户提示，并在诊断接口里暴露更多 NC / EtherCAT 状态字段。

## 当前远程测试建议流程

TwinCAT 本机运行 provider：

```powershell
cd D:\dev\LinearMotor_Twincat_Provider\LinearMotor_Twincat_ControlScript

$env:LINEAR_AXIS_MODE="live"
$env:LINEAR_AXIS_AMS_NETID="192.168.31.222.1.1"
$env:LINEAR_AXIS_TARGET_IP="192.168.31.222"
$env:LINEAR_AXIS_AMS_PORT="851"
$env:LINEAR_AXIS_API_HOST="0.0.0.0"
$env:LINEAR_AXIS_API_PORT="8000"

python api_server.py
```

远程设备访问：

```text
http://192.168.31.222:8000/ui-bilingual
```

推荐测试顺序：

1. Health / Snapshot
2. System Enable
3. Home
4. Motion Enable
5. 小距离 Move By
6. Jog + Stop Jog
7. Move To
8. Recover / Disable / Disconnect 边界行为

## 后续保留风险

- `STOP` 当前语义偏强，会让 provider 进入需要重新 home 的安全路径；如果现场希望普通 stop 后继续运动，需要单独定义 stop 与 emergency stop 的边界。
- Web UI 普通版和 bilingual 版当前是两套复制代码，容易产生版本漂移；建议后续合成一份控制逻辑，只把文案作为配置。
- 远程开放 HTTP API 后，需要补访问控制或至少限制内网来源；当前更适合测试网络，不适合暴露到不可信网络。
- 对 17510、WcState、从站 OP 状态的诊断还不够直观，后续应把底层错误转成可操作的现场排查提示。
