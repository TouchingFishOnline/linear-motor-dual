# TwinCAT Project6 Provider Fixes

此目录是 `DualMover_Project6_fixed.tnzip` 的隔离副本，不修改原始 tnzip。

## 内容

- `DualMover_Project6_original.tnzip`: 原始工程包副本。
- `extracted/`: 原始 tnzip 解压后的 TwinCAT 工程，已在此目录内修改 PLC 源码。
- `DualMover_Project6_provider_fixes.tnzip`: 重新打包后的工程包。
- `sln_archive/`: 带 `TwinCAT Project6.sln` 的 solution 结构，给 TwinCAT XAE 现场还原使用。
- `DualMover_Project6_provider_fixes_with_sln.tnzip`: 带 `.sln` 的重新打包工程包。
- `validate_twincat_provider_fixes.ps1`: 只读验证脚本，用于检查关键 PLC 修改是否存在。
- `validate_twincat_sln_archive.ps1`: 验证带 `.sln` 的归档结构，并复用 PLC 修改验证。

## 已修改项

1. `MC_Stop.Execute` 不再因为 `NOT bPermitMotionDriveEnable` 长期触发，避免系统未使能时 `g_bMotionBusy` 误报。
2. 新增 `GVL_Control.g_bReqAdoptHome`，用于现场人工/API 确认并采用驱动器已有回零状态。
3. 新增 motion FB 诊断字段，如 `g_bStopBusy`, `g_bStopActive`, `g_bSetPositionBusy`, `g_nStopErrorID` 等。
4. 新增 supervisor fault code/reason，避免所有 fault 都显示成 `FAULT_BOTH_DRIVES_ENABLED`。
5. 为关键等待态增加 TON 超时，超时后进入明确 fault reason。
6. 新增回零请求保持握手：
   - `bHomeRequestPending` 会在 `g_bReqHome` 上升沿后保持请求。
   - PLC 会等到 HomeMover 已经 `OperationEnabled` 后再下发真实回零控制字。
   - 下发后发布 `g_bHomeCommandIssued` / `g_bHomeCmdLatched`，并清除 pending。
   - 如果进入 fault 态，pending 会被清除，避免后续误下发回零。
   - 这样 HTTP/ADS Provider 不需要把 `g_bReqHome` 长时间保持到驱动器使能完成。
7. 新增 `GVL_Status.g_bHomeRequestPending`, `g_bHomeCommandIssued`, `g_bHomeCmdLatched`，用于现场判断回零命令是否真的被 PLC 下发。
8. 新增 `GVL_Status.g_bHomeSensorDetected`，由 PDO 数字输入 `g_dwDigitalInputs` bit2 派生，和可成功回零的 `DualMover_Project6_fixed.tnzip` 中 `g_bInputBit2 := (60FDh AND 16#00000004) <> 0` 对齐。这个字段只用于诊断观察，不替代驱动器原生 homing 完成判定。
9. 保留 HomeMover 的驱动器原生 CiA402 Homing mode：PLC 仍通过 PDO 绑定变量写 `6060=6` 和 `6040` homing start，不改成 `6060=3` Profile Velocity + `60FF` 速度搜索。MotionMover 继续负责 TwinCAT NC/MC2 运动。

## 保留项

- 按要求保留 `g_bReqSystemEnable=FALSE` 时清除 `bHomeDoneLatched` 和 `bMotionPositionAdopted` 的行为。

## 注意

本机未安装 TwinCAT 编译环境，无法重新编译 PLC boot artifact。现场导入 tnzip 后，需要在 TwinCAT XAE 中重新 Build、Activate Configuration、Restart TwinCAT Runtime。

如果 TwinCAT XAE 还原时要求选择 `.sln`，请使用 `DualMover_Project6_provider_fixes_with_sln.tnzip`，还原后打开根目录的 `TwinCAT Project6.sln`。
