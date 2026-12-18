<#
.SYNOPSIS
    SOC Terminal CLI wrapper for TNver5 (`.\scripts\socctl.ps1 <command> ...`).
#>
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Push-Location $ProjectRoot
try {
    $VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
    $Python = if (Test-Path $VenvPython) { $VenvPython } else { "python" }
    & $Python -m server.cli @args
}
finally {
    Pop-Location
}
