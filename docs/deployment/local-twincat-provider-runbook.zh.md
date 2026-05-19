# TwinCAT 同机 Provider 部署 Runbook

## 适用范围

本 runbook 用于把 `LinearMotor_Twincat_ControlScript` 部署到 TwinCAT 目标机本机，使 Provider 通过本机 ADS 连接 PLC，外部客户端只访问 HTTP API。

目标架构：

```text
外部客户端
  -> HTTP
  -> TwinCAT 目标机上的 Provider 服务
  -> 本机 ADS / PLC port 851
  -> TwinCAT PLC + EtherCAT
```

## 前置条件

- TwinCAT runtime 已安装并可进入 `Run`。
- `DualMover_Project6_fixed.tnzip` 对应 PLC 工程已部署并 autostart。
- PLC ADS port 为 `851`。
- 目标机上可以运行 Python 3。
- 已确认目标机本机 AMS NetId。
- Windows 防火墙策略允许按需开放 Provider HTTP 端口。

## 目录约定

不要依赖固定盘符。现场把仓库放到新电气 PC 上任意合适目录后，在仓库根目录打开 PowerShell，并定义：

```powershell
$RepoRoot = (Get-Location).Path
$ProviderRoot = Join-Path $RepoRoot "LinearMotor_Twincat_ControlScript"
$ProviderDataRoot = Join-Path $env:ProgramData "LinearMotorProvider"
$LogRoot = Join-Path $ProviderDataRoot "logs"
$ArtifactRoot = Join-Path $ProviderDataRoot "runtime_artifacts"
```

`$env:ProgramData` 通常指向 Windows 的公共程序数据目录；如果现场 IT 要求换目录，可以在服务安装脚本里传入 `-LogRoot` 和 `-ArtifactRoot` 覆盖。

## 安装 Python 依赖

在目标机 PowerShell 中执行：

```powershell
$RepoRoot = (Get-Location).Path
$ProviderRoot = Join-Path $RepoRoot "LinearMotor_Twincat_ControlScript"
Set-Location $ProviderRoot
python -m pip install -r requirements.txt
```

预期：`pyads`、`fastapi`、`uvicorn`、`pydantic` 安装成功。

## 设置环境变量

可以直接加载仓库内模板；如需现场保存一份可编辑副本，则复制到 `$ProviderDataRoot`。

```powershell
$RepoRoot = (Get-Location).Path
$ProviderDataRoot = Join-Path $env:ProgramData "LinearMotorProvider"
New-Item -ItemType Directory -Force -Path $ProviderDataRoot | Out-Null
Copy-Item (Join-Path $RepoRoot "docs\deployment\local-twincat-provider-env.example.ps1") (Join-Path $ProviderDataRoot "local-twincat-provider-env.ps1")
notepad (Join-Path $ProviderDataRoot "local-twincat-provider-env.ps1")
```

当前已按目标机预填：

```powershell
$env:LINEAR_AXIS_AMS_NETID = "192.168.31.222.1.1"
$env:LINEAR_AXIS_TARGET_IP = "192.168.31.222"
```

HTTP 服务默认监听所有网卡，外部客户端使用 `http://192.168.31.222:8000` 访问：

```powershell
$env:LINEAR_AXIS_API_HOST = "0.0.0.0"
$env:LINEAR_AXIS_API_PORT = "8000"
```

加载环境：

```powershell
. (Join-Path $ProviderDataRoot "local-twincat-provider-env.ps1")
```

## 本机 ADS 诊断

先运行不打开 ADS 的诊断：

```powershell
$ProviderRoot = Join-Path $RepoRoot "LinearMotor_Twincat_ControlScript"
Set-Location $ProviderRoot
python provider_cli.py doctor --target-ip 192.168.31.222
```

再运行 ADS probe：

```powershell
python provider_cli.py doctor --ads-probe --target-ip 192.168.31.222
```

如果 LAN IP 方式失败，再补充测试 localhost 方式：

```powershell
$env:LINEAR_AXIS_TARGET_IP = "127.0.0.1"
python provider_cli.py doctor --ads-probe --target-ip 127.0.0.1
```

采用能读到 PLC state 的配置，并写回 `$ProviderDataRoot\local-twincat-provider-env.ps1`。

## 手动启动 API

```powershell
$ProviderRoot = Join-Path $RepoRoot "LinearMotor_Twincat_ControlScript"
Set-Location $ProviderRoot
. (Join-Path $ProviderDataRoot "local-twincat-provider-env.ps1")
python api_server.py
```

另开 PowerShell 检查：

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/v1/health
Invoke-RestMethod http://127.0.0.1:8000/api/v1/snapshot
Invoke-RestMethod http://127.0.0.1:8000/api/v1/supervisor-diagnostics
Invoke-RestMethod http://192.168.31.222:8000/api/v1/health
```

浏览器打开：

```text
http://127.0.0.1:8000/ui
http://192.168.31.222:8000/ui
```

## 安装 Windows 服务

推荐使用 NSSM。先确认：

```powershell
nssm.exe version
```

安装服务：

```powershell
Set-Location $RepoRoot
.\docs\deployment\install-local-twincat-provider-service.ps1 `
  -AmsNetId "192.168.31.222.1.1" `
  -TargetIp "192.168.31.222" `
  -ApiHost "0.0.0.0" `
  -ApiPort 8000
```

如果 `nssm.exe` 不在 `PATH`：

```powershell
.\docs\deployment\install-local-twincat-provider-service.ps1 `
  -NssmExe "<path-to-nssm.exe>" `
  -AmsNetId "192.168.31.222.1.1"
```

服务验证：

```powershell
Get-Service LinearMotorProvider
Restart-Service LinearMotorProvider
Invoke-RestMethod http://127.0.0.1:8000/api/v1/health
Invoke-RestMethod http://192.168.31.222:8000/api/v1/health
```

日志位置：

```powershell
Join-Path $LogRoot "LinearMotorProvider.stdout.log"
Join-Path $LogRoot "LinearMotorProvider.stderr.log"
```

## 允许远程 HTTP 客户端

只在需要远程访问时开放。

将 API 监听地址改为目标机业务网卡，或使用 `0.0.0.0`：

```powershell
-ApiHost "0.0.0.0"
```

添加防火墙规则，仅允许可信客户端网段。示例：

```powershell
New-NetFirewallRule `
  -DisplayName "Linear Motor Provider HTTP" `
  -Direction Inbound `
  -Action Allow `
  -Protocol TCP `
  -LocalPort 8000 `
  -RemoteAddress "<TRUSTED_CLIENT_IP_OR_SUBNET>"
```

远程客户端验证：

```powershell
Invoke-RestMethod http://192.168.31.222:8000/api/v1/health
```

远程客户端不需要配置 TwinCAT ADS route。

## 硬件联调流程

先采集初始状态：

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/v1/health
Invoke-RestMethod http://127.0.0.1:8000/api/v1/snapshot
Invoke-RestMethod http://127.0.0.1:8000/api/v1/supervisor-diagnostics
```

System enable：

```powershell
Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/v1/system-enable -ContentType "application/json" -Body '{"enabled":true}'
```

Home：

```powershell
Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/v1/home -ContentType "application/json" -Body '{}'
```

Motion enable：

```powershell
Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/v1/motion-enable -ContentType "application/json" -Body '{"enabled":true}'
```

小行程移动建议先通过 Web UI 执行，使用保守速度、加速度和目标位置。

Stop / recover 验证：

```powershell
Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/v1/stop -ContentType "application/json" -Body '{}'
Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/v1/recover -ContentType "application/json" -Body '{}'
```

## 重启验收

1. 重启目标机。
2. 确认 TwinCAT runtime 进入 `Run`。
3. 确认 PLC project active。
4. 确认服务运行：

```powershell
Get-Service LinearMotorProvider
Invoke-RestMethod http://127.0.0.1:8000/api/v1/health
```

5. 从远程可信客户端确认 HTTP 访问。

## 归档验收材料

保存以下材料：

- `provider_cli.py doctor` 输出。
- `provider_cli.py doctor --ads-probe` 输出。
- `/api/v1/health` 输出。
- 初始和最终 `/api/v1/snapshot`。
- `/api/v1/supervisor-diagnostics`。
- `$LogRoot` 中的服务日志。
- `LINEAR_AXIS_ARTIFACT_ROOT` 下的 execution records。

## 故障处理

ADS probe 失败：

- 确认 TwinCAT runtime 为 `Run`。
- 确认 PLC port 为 `851`。
- 确认 `LINEAR_AXIS_AMS_NETID` 是 `192.168.31.222.1.1`。
- 确认 `LINEAR_AXIS_TARGET_IP` 是 `192.168.31.222`；如失败，再尝试 `127.0.0.1`。

HTTP 不通：

- 确认服务运行。
- 确认 `LINEAR_AXIS_API_HOST` 和端口。
- 检查 Windows 防火墙。
- 查看 stderr log。

运动命令被拒绝：

- 先看 `/api/v1/snapshot` 的 `state`、`is_homed`、`fault_code`。
- 再看 `/api/v1/supervisor-diagnostics`。
- 不要绕过 Provider 直接写 GVL。

## 回滚

```powershell
Stop-Service LinearMotorProvider
```

保留 TwinCAT runtime 运行。必要时使用 TwinCAT XAE 或原有 ADS route 做临时人工操作。

## 后续加固

- 实验室阶段可先依赖防火墙白名单。
- 进入更长期现场使用前，应增加 API token、反向代理鉴权或 mTLS。
- 增加外部监控：服务状态、HTTP health、ADS connected、supervisor fault。
- 定期清理 `$LogRoot` 和 `$ArtifactRoot`。
