param(
    [string]$ServiceName = "LinearMotorProvider",
    [string]$ProviderRoot = "",
    [string]$PythonExe = "python",
    [string]$NssmExe = "nssm.exe",
    [string]$AmsNetId = "192.168.31.222.1.1",
    [string]$TargetIp = "192.168.31.222",
    [int]$AdsPort = 851,
    [string]$ApiHost = "0.0.0.0",
    [int]$ApiPort = 8000,
    [string]$ArtifactRoot = "",
    [string]$LogRoot = "",
    [switch]$WhatIfOnly
)

$ErrorActionPreference = "Stop"

if (-not $ProviderRoot) {
    $repoRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
    $ProviderRoot = Join-Path $repoRoot "LinearMotor_Twincat_ControlScript"
}

$providerDataRoot = Join-Path $env:ProgramData $ServiceName
if (-not $ArtifactRoot) {
    $ArtifactRoot = Join-Path $providerDataRoot "runtime_artifacts"
}
if (-not $LogRoot) {
    $LogRoot = Join-Path $providerDataRoot "logs"
}

$ProviderRoot = (Resolve-Path $ProviderRoot).Path
$ApiServer = Join-Path $ProviderRoot "api_server.py"

if (-not (Test-Path $ApiServer)) {
    throw "api_server.py not found at $ApiServer"
}

if (-not $AmsNetId) {
    throw "AmsNetId is required."
}

$nssmCommand = Get-Command $NssmExe -ErrorAction SilentlyContinue
if (-not $nssmCommand) {
    throw "NSSM was not found. Install NSSM or pass -NssmExe with the full path to nssm.exe."
}

New-Item -ItemType Directory -Force -Path $ArtifactRoot | Out-Null
New-Item -ItemType Directory -Force -Path $LogRoot | Out-Null

$stdoutLog = Join-Path $LogRoot "$ServiceName.stdout.log"
$stderrLog = Join-Path $LogRoot "$ServiceName.stderr.log"

$envVars = @{
    LINEAR_AXIS_MODE = "live"
    LINEAR_AXIS_AMS_NETID = $AmsNetId
    LINEAR_AXIS_TARGET_IP = $TargetIp
    LINEAR_AXIS_AMS_PORT = [string]$AdsPort
    LINEAR_AXIS_AUTO_CONNECT = "true"
    LINEAR_AXIS_ARTIFACT_ROOT = $ArtifactRoot
    LINEAR_AXIS_API_HOST = $ApiHost
    LINEAR_AXIS_API_PORT = [string]$ApiPort
    LINEAR_AXIS_API_LOG_LEVEL = "info"
}

Write-Host "Service: $ServiceName"
Write-Host "ProviderRoot: $ProviderRoot"
Write-Host "PythonExe: $PythonExe"
Write-Host "NSSM: $($nssmCommand.Source)"
Write-Host "API: http://$ApiHost`:$ApiPort"
Write-Host "ADS: $AmsNetId / $TargetIp / $AdsPort"
Write-Host "Logs: $LogRoot"

$serviceExists = [bool](Get-Service -Name $ServiceName -ErrorAction SilentlyContinue)
$envVarList = $envVars.GetEnumerator() | Sort-Object Name | ForEach-Object { "$($_.Key)=$($_.Value)" }

if ($WhatIfOnly) {
    Write-Host "WhatIfOnly set; no service changes were made."
    exit 0
}

if (-not $serviceExists) {
    & $nssmCommand.Source install $ServiceName $PythonExe $ApiServer
} else {
    Write-Host "Service $ServiceName already exists; updating NSSM configuration."
    & $nssmCommand.Source set $ServiceName Application $PythonExe
    & $nssmCommand.Source set $ServiceName AppParameters $ApiServer
}

& $nssmCommand.Source set $ServiceName AppDirectory $ProviderRoot
& $nssmCommand.Source set $ServiceName AppStdout $stdoutLog
& $nssmCommand.Source set $ServiceName AppStderr $stderrLog
& $nssmCommand.Source set $ServiceName AppRotateFiles 1
& $nssmCommand.Source set $ServiceName AppRotateOnline 1
& $nssmCommand.Source set $ServiceName AppRotateBytes 10485760
& $nssmCommand.Source set $ServiceName Start SERVICE_AUTO_START
& $nssmCommand.Source set $ServiceName AppThrottle 1500
& $nssmCommand.Source set $ServiceName AppRestartDelay 5000
& $nssmCommand.Source set $ServiceName AppEnvironmentExtra $envVarList

Start-Service $ServiceName
Get-Service $ServiceName
