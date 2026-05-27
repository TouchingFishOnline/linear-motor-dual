param(
    [string]$ProjectRoot = (Join-Path $PSScriptRoot "extracted")
)

$ErrorActionPreference = "Stop"

$mainPath = Join-Path $ProjectRoot "Untitled1\POUs\MAIN.TcPOU"
$controlPath = Join-Path $ProjectRoot "Untitled1\GVLs\GVL_Control.TcGVL"
$statusPath = Join-Path $ProjectRoot "Untitled1\GVLs\GVL_Status.TcGVL"

foreach ($path in @($mainPath, $controlPath, $statusPath)) {
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Missing expected TwinCAT source file: $path"
    }
}

$main = Get-Content -LiteralPath $mainPath -Raw
$control = Get-Content -LiteralPath $controlPath -Raw
$status = Get-Content -LiteralPath $statusPath -Raw

$failures = New-Object System.Collections.Generic.List[string]

function Assert-Contains {
    param([string]$Text, [string]$Pattern, [string]$Message)
    if ($Text -notmatch $Pattern) {
        $script:failures.Add($Message)
    }
}

function Assert-NotContains {
    param([string]$Text, [string]$Pattern, [string]$Message)
    if ($Text -match $Pattern) {
        $script:failures.Add($Message)
    }
}

Assert-NotContains $main "OR\s+NOT\s+bPermitMotionDriveEnable" "MC_Stop still executes solely because motion permit is disabled."
Assert-NotContains $main "NcToPlc\.StateDWord\." "NcToPlc.StateDWord is DWORD in ST; do not access it as a structured value."
Assert-NotContains $main "NcToPlc\.State\." "NCTOPLC_AXIS_REF has no ST-visible State member; do not access NcToPlc.State.*."
Assert-Contains $main "bMotionStopRequested\s*:\s*BOOL" "Missing explicit motion stop request helper."
Assert-Contains $main "Execute\s*:=\s*bMotionStopRequested" "MC_Stop does not use explicit motion stop request helper."

Assert-Contains $control "g_bReqAdoptHome\s*:\s*BOOL" "Missing operator/API home adoption request bit."
Assert-Contains $main "rtAdoptHome" "Missing rising-edge handling for home adoption."
Assert-Contains $main "GVL_Control\.g_bReqAdoptHome" "MAIN does not consume the home adoption request."

foreach ($name in @(
    "g_bStopBusy",
    "g_bStopActive",
    "g_bMoveAbsBusy",
    "g_bMoveVelBusy",
    "g_bMoveVelActive",
    "g_bSetPositionBusy",
    "g_bPowerStatus",
    "g_bAxisError",
    "g_nPowerErrorID",
    "g_nStopErrorID",
    "g_nMoveAbsErrorID",
    "g_nMoveVelErrorID",
    "g_nSetPositionErrorID",
    "g_nAxisErrorID"
)) {
    Assert-Contains $status "$name\s*:" "Missing diagnostic status field $name."
    Assert-Contains $main "GVL_Status\.$name\s*:=" "MAIN does not publish diagnostic status field $name."
}

Assert-Contains $status "g_nSupervisorFaultCode\s*:\s*UDINT" "Missing supervisor fault code."
Assert-Contains $status "g_sSupervisorFaultReason\s*:\s*STRING" "Missing supervisor fault reason."
Assert-Contains $main "nSupervisorFaultCode\s*:\s*UDINT" "MAIN does not track supervisor fault code."
Assert-Contains $main "FAULT_HOME_TIMEOUT" "Missing home timeout fault reason."
Assert-Contains $main "FAULT_MOTION_PREPARE_TIMEOUT" "Missing motion prepare timeout fault reason."
Assert-Contains $main "FAULT_SET_POSITION_TIMEOUT" "Missing set-position timeout fault reason."
Assert-Contains $main "tonStateTimeout" "Missing state timeout TON."

foreach ($name in @(
    "g_bHomeRequestPending",
    "g_bHomeCommandIssued",
    "g_bHomeCmdLatched"
)) {
    Assert-Contains $status "$name\s*:" "Missing home command handshake status field $name."
    Assert-Contains $main "GVL_Status\.$name\s*:=" "MAIN does not publish home command handshake status field $name."
}

Assert-Contains $main "bHomeRequestPending\s*:\s*BOOL" "Missing retained home request helper."
Assert-Contains $main "rtHomeStart\.Q[\s\S]*bHomeRequestPending\s*:=\s*TRUE" "MAIN does not latch the provider home request edge."
Assert-Contains $main "GVL_Control\.g_bReqSystemEnable\s+AND\s+bHomeRequestPending" "State machine does not use the retained home request."
Assert-Contains $main "bPermitHomeDriveEnable[\s\S]*bHomeRequestPending[\s\S]*bHomeCommandIssued\s*:=\s*TRUE[\s\S]*bHomeRequestPending\s*:=\s*FALSE" `
    "Home command is not issued from the retained request and then consumed."
Assert-Contains $main "IF\s+nState\s*=\s*900\s+THEN[\s\S]*bHomeRequestPending\s*:=\s*FALSE" `
    "Fault state does not clear a retained home request."
Assert-Contains $status "g_bHomeSensorDetected\s*:" "Missing explicit home sensor status field."
Assert-Contains $main "GVL_Status\.g_bHomeSensorDetected\s*:=\s*GVL_Status\.g_bInputBit2" "MAIN does not publish the home sensor derived from PDO digital input bit2."
Assert-Contains $main "GVL_PdoOut\.g_nModeOfOperation\s*:=\s*6" "HomeMover does not use drive-native CiA402 homing mode 6."
Assert-Contains $main "GVL_PdoOut\.g_wControlword\s*:=\s*16#001F" "HomeMover does not issue the native homing start controlword through PDO."
Assert-NotContains $main "GVL_Control\.g_diHomeSearchVelocity" "HomeMover must not be converted to Profile Velocity homing."
Assert-NotContains $main "bHomeCommandIssued\s+AND\s+GVL_Status\.g_bHomeSensorDetected" `
    "HomeMover must not treat the diagnostic input bit as native homing completion."
Assert-NotContains $main "OR\s+GVL_Status\.g_bHomeSensorDetected[\s\S]*bHomeCmdLatched\s*:=\s*FALSE" `
    "Home command latch must follow native homing status, not the diagnostic input bit."
Assert-Contains $main "bHomeCommandIssued\s+AND\s+GVL_Status\.g_bHomeFinished" `
    "HomeMover completion must follow the drive-native homing statusword bits."

Assert-Contains $main "IF\s+NOT\s+GVL_Control\.g_bReqSystemEnable\s+THEN[\s\S]*bHomeDoneLatched\s*:=\s*FALSE" `
    "System disable no longer clears home latch; requested behavior says to keep this clearing."

if ($failures.Count -gt 0) {
    foreach ($failure in $failures) {
        Write-Host "[FAIL] $failure"
    }
    exit 1
}

Write-Host "TwinCAT provider fix validation passed."
