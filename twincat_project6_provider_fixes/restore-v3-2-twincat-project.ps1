param(
    [string]$TnzipPath = "D:\dev\LinearMotor_Twincat_Provider\twincat_project6_provider_fixes\DualMover_Project6_original.tnzip",
    [string]$ReferenceSlnPath = "D:\dev\twincat-linear-motor\twincat\DualMover_Project6\TwinCAT Project6.sln",
    [string]$OutputRoot = "D:\dev\LinearMotor_Twincat_Provider\twincat_project6_provider_fixes\restored\DualMover_Project6_v3_2",
    [switch]$Force
)

$ErrorActionPreference = "Stop"

function Resolve-RequiredFile {
    param([string]$Path, [string]$Label)
    $resolved = Resolve-Path -LiteralPath $Path -ErrorAction SilentlyContinue
    if (-not $resolved) {
        throw "$Label not found: $Path"
    }
    return $resolved.Path
}

function Assert-SafeOutputRoot {
    param([string]$Path)
    $full = [System.IO.Path]::GetFullPath($Path)
    $allowed = [System.IO.Path]::GetFullPath("D:\dev\LinearMotor_Twincat_Provider\twincat_project6_provider_fixes\restored")
    if (-not $full.StartsWith($allowed, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "OutputRoot must stay under $allowed. Got: $full"
    }
    return $full
}

$tnzip = Resolve-RequiredFile -Path $TnzipPath -Label "v3.2 tnzip"
$sln = Resolve-RequiredFile -Path $ReferenceSlnPath -Label "reference solution"
$output = Assert-SafeOutputRoot -Path $OutputRoot
$projectDir = Join-Path $output "TwinCAT Project6"
$outputParent = Split-Path -Parent $output

if ((Test-Path -LiteralPath $output) -and -not $Force) {
    throw "Output already exists: $output. Pass -Force to replace it."
}

if (Test-Path -LiteralPath $output) {
    Remove-Item -LiteralPath $output -Recurse -Force
}

New-Item -ItemType Directory -Path $projectDir -Force | Out-Null
Copy-Item -LiteralPath $sln -Destination (Join-Path $output "TwinCAT Project6.sln")

Add-Type -AssemblyName System.IO.Compression.FileSystem
[System.IO.Compression.ZipFile]::ExtractToDirectory($tnzip, $projectDir)

$required = @(
    "TwinCAT Project6.sln",
    "TwinCAT Project6\TwinCAT Project6.tsproj",
    "TwinCAT Project6\Untitled1\Untitled1.plcproj",
    "TwinCAT Project6\Untitled1\POUs\MAIN.TcPOU",
    "TwinCAT Project6\Untitled1\GVLs\GVL_Control.TcGVL",
    "TwinCAT Project6\Untitled1\GVLs\GVL_Status.TcGVL"
)

$missing = @()
foreach ($relative in $required) {
    $candidate = Join-Path $output $relative
    if (-not (Test-Path -LiteralPath $candidate)) {
        $missing += $relative
    }
}

if ($missing.Count -gt 0) {
    throw "Restored project is missing required files: $($missing -join ', ')"
}

Write-Host "Restored v3.2 TwinCAT project:"
Write-Host "  $output"
Write-Host ""
Write-Host "Open this solution in TcXaeShell / Visual Studio with TwinCAT:"
Write-Host "  $(Join-Path $output 'TwinCAT Project6.sln')"
Write-Host ""
Write-Host "Notes:"
Write-Host "  - This script only uses DualMover_Project6_original.tnzip."
Write-Host "  - The .sln is copied from the complete project reference because the tnzip does not contain one."
Write-Host "  - The tnzip content is extracted under the 'TwinCAT Project6' child folder to match the .sln relative path."
