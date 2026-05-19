# Local TwinCAT Provider environment for the 192.168.31.222 TwinCAT target.
# Copy this file on the TwinCAT target, review it, then dot-source it:
# . .\local-twincat-provider-env.example.ps1

$ProviderDataRoot = Join-Path $env:ProgramData "LinearMotorProvider"

$env:LINEAR_AXIS_MODE = "live"
$env:LINEAR_AXIS_AMS_NETID = "192.168.31.222.1.1"
$env:LINEAR_AXIS_TARGET_IP = "192.168.31.222"
$env:LINEAR_AXIS_AMS_PORT = "851"
$env:LINEAR_AXIS_AUTO_CONNECT = "true"
$env:LINEAR_AXIS_ARTIFACT_ROOT = Join-Path $ProviderDataRoot "runtime_artifacts"

# FastAPI server binding.
# 0.0.0.0 allows remote clients to use http://192.168.31.222:8000.
# Restrict access with the Windows firewall rule in the runbook.
$env:LINEAR_AXIS_API_HOST = "0.0.0.0"
$env:LINEAR_AXIS_API_PORT = "8000"
$env:LINEAR_AXIS_API_LOG_LEVEL = "info"
