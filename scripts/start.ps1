[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
$env:PYTHONUTF8 = '1'
if (!(Test-Path -LiteralPath '.venv-v2\Scripts\python.exe') -or !(Test-Path -LiteralPath 'frontend\dist\index.html')) {
    throw 'Run scripts\setup.ps1 before starting VoiceOps.'
}
Write-Host 'VoiceOps AI will be available at http://127.0.0.1:8001.'
& .\.venv-v2\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8001 --ws-max-size 65536 --no-access-log
exit $LASTEXITCODE
