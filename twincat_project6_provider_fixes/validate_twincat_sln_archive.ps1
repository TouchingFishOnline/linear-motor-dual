param(
    [string]$ArchiveRoot = (Join-Path $PSScriptRoot "sln_archive")
)

$ErrorActionPreference = "Stop"

$slnPath = Join-Path $ArchiveRoot "TwinCAT Project6.sln"
$projectRoot = Join-Path $ArchiveRoot "TwinCAT Project6"
$tsprojPath = Join-Path $projectRoot "TwinCAT Project6.tsproj"
$plcprojPath = Join-Path $projectRoot "Untitled1\Untitled1.plcproj"

foreach ($path in @($slnPath, $projectRoot, $tsprojPath, $plcprojPath)) {
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Missing expected solution archive item: $path"
    }
}

$sln = Get-Content -LiteralPath $slnPath -Raw
if ($sln -notmatch 'Project\("\{B1E792BE-AA5F-4E3C-8C82-674BF9C0715B\}"\)\s*=\s*"TwinCAT Project6",\s*"TwinCAT Project6\\TwinCAT Project6\.tsproj"') {
    throw "Solution does not reference the TwinCAT Project6 tsproj with the expected TwinCAT project type."
}

$validationScript = Join-Path $PSScriptRoot "validate_twincat_provider_fixes.ps1"
& $validationScript -ProjectRoot $projectRoot
if ($null -ne $LASTEXITCODE -and $LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}
Write-Host "TwinCAT solution archive validation passed."
