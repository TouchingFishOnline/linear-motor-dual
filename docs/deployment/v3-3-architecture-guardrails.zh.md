# v3.3 架构约束与待处理事项

## 必须保留的规则

- HomeMover 使用驱动器原生 CiA402 Homing mode：PLC 经 PDO 绑定变量写 `6060=6` 和 `6040` homing start。
- 不把 HomeMover 改成 `6060=3` Profile Velocity + `60FF` 速度搜索。这样会破坏双动子的设计目的。
- MotionMover 由 TwinCAT NC/MC2 负责正常运动；HomeMover 只负责驱动器原生回零。
- HTTP Provider 只写 PLC supervisor 请求变量，不直接接管 EtherCAT 运动算法。
- PLC `MAIN` 是 HomeMover/MotionMover permit、互锁、回零命令下发的唯一权威。
- `GVL_Status.g_bHomeSensorDetected` 只用于诊断观察，不替代驱动器内部 homing 方法，也不直接锁存 home done。

## 已实现但仍需现场验证

- Web UI Disconnect 后不再被自动 snapshot 立即重连，右上角状态应能显示断开。
- Web UI 关键状态区显示 `System Enable` / `Motion Enable` ON/OFF。
- STOPPED 后可以走 `Recover` 或重新 `System Enable`，不需要 Refresh UI 才能继续。
- Snapshot 增加 `system_enabled`, `motion_enabled`, `home_sensor_detected` 等字段。
- PLC 增加 HomeMover raw PDO 和回零握手诊断字段，便于判断回零命令是否真的下发。

## 未完成/外部阻塞

- 需要现场 TwinCAT XAE 重新 Build、Activate Configuration、Restart TwinCAT Runtime；本机没有 TwinCAT 编译环境。
- 需要现场确认光电输入是否确实是 PDO `60FD` bit2。若不是，只调整 `g_bHomeSensorDetected` 的诊断 bit 映射。
- 当前环境未能完成 git push：已配置 `origin=git@github.com:TouchingFishOnline/linear-motor-dual.git`，但 `git add` 被执行策略拦截，SSH remote 连接失败。
