[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
$env:PYTHONUTF8 = '1'
$VoiceOpsPython = (Resolve-Path -LiteralPath '.venv-v2\Scripts\python.exe').Path
$VoiceOpsApi = $null
$VoiceOpsOpenApi = 'http://127.0.0.1:8001/openapi.json'

function Get-VoiceOpsApi {
    try { Invoke-RestMethod $VoiceOpsOpenApi -TimeoutSec 2 } catch { $null }
}

try {
    $VoiceOpsService = Get-VoiceOpsApi
    if ($VoiceOpsService -and ($VoiceOpsService.info.title -ne 'VoiceOps AI' -or $VoiceOpsService.info.version -notlike '2.*')) {
        throw 'Port 8001 is serving another application.'
    }
    if (!$VoiceOpsService) {
        $VoiceOpsApi = Start-Process -FilePath $VoiceOpsPython -ArgumentList @('-m','uvicorn','backend.app.main:app','--host','127.0.0.1','--port','8001','--ws-max-size','65536','--no-access-log') -WindowStyle Hidden -PassThru
        for ($i = 0; $i -lt 24 -and !$VoiceOpsApi.HasExited -and !$VoiceOpsService; $i++) {
            Start-Sleep -Milliseconds 500
            $VoiceOpsService = Get-VoiceOpsApi
        }
        if (!$VoiceOpsService -or $VoiceOpsService.info.title -ne 'VoiceOps AI') {
            throw 'VoiceOps API did not start. Run scripts\start.ps1 to see the backend error.'
        }
    }
    Write-Host 'Starting Vite at http://127.0.0.1:5173 with API on port 8001.'
    & npm.cmd --prefix frontend run dev
} finally {
    if ($VoiceOpsApi -and !$VoiceOpsApi.HasExited) {
        Get-CimInstance Win32_Process -Filter "ParentProcessId=$($VoiceOpsApi.Id)" |
            Where-Object { $_.Name -eq 'python.exe' -and $_.CommandLine -like '*backend.app.main:app*' } |
            ForEach-Object { Stop-Process -Id $_.ProcessId -ErrorAction SilentlyContinue }
        if (!$VoiceOpsApi.HasExited) { Stop-Process -Id $VoiceOpsApi.Id }
    }
}
