[CmdletBinding()]
param([switch]$SkipModels)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
$env:PYTHONUTF8 = '1'

function Assert-Exit([string]$Description) {
    if ($LASTEXITCODE -ne 0) { throw "$Description failed with exit code $LASTEXITCODE." }
}

if (!(Get-Command py -ErrorAction SilentlyContinue)) { throw 'Install 64-bit Python 3.12 for Windows and enable the Python launcher.' }
if (!(Get-Command npm.cmd -ErrorAction SilentlyContinue)) { throw 'Install Node.js 22.12 or later and reopen your terminal.' }
& py -3.12 --version
Assert-Exit 'Python 3.12 check'
& node --version
Assert-Exit 'Node check'
if (!(Test-Path -LiteralPath '.venv-v2\Scripts\python.exe')) {
    & py -3.12 -m venv .venv-v2
    Assert-Exit 'Python environment creation'
}
$VoiceOpsPython = (Resolve-Path -LiteralPath '.venv-v2\Scripts\python.exe').Path
& $VoiceOpsPython -m pip install -r requirements-dev.txt
Assert-Exit 'Python dependency installation'
& npm.cmd --prefix frontend ci
Assert-Exit 'Frontend dependency installation'
& npm.cmd --prefix frontend run build
Assert-Exit 'Frontend production build'
if (!(Test-Path -LiteralPath '.env')) { Copy-Item -LiteralPath '.env.example' -Destination '.env' }

& $VoiceOpsPython -c "import json; from pathlib import Path; from backend.app.core.hardware import detect; print(json.dumps(detect(Path.cwd()), indent=2))"
Assert-Exit 'Hardware detection'
if ($SkipModels) { return }

$VoiceOpsFree = (Get-PSDrive -Name (Get-Location).Drive.Name).Free
if ($VoiceOpsFree -lt 8GB) { throw 'Free at least 8 GiB on the workspace drive before downloading the default model set.' }
if (!(Get-Command ollama -ErrorAction SilentlyContinue)) { throw 'Install Ollama for Windows from ollama.com/download/windows and reopen your terminal.' }
$VoiceOpsConfig = & $VoiceOpsPython -c "import json; from backend.app.core.config import Settings; c=Settings(); print(json.dumps([c.ollama_url,c.llm_model,c.embedding_model]))" | ConvertFrom-Json
Assert-Exit 'Local model configuration'
try { Invoke-RestMethod "$($VoiceOpsConfig[0])/api/version" -TimeoutSec 5 | Out-Null }
catch { throw 'Start the Ollama desktop app, then run this script again. Alternatively run ollama serve in another terminal.' }
foreach ($VoiceOpsModel in $VoiceOpsConfig[1..2]) {
    & ollama pull $VoiceOpsModel
    Assert-Exit "Download of $VoiceOpsModel"
}
& $VoiceOpsPython -m backend.app.audio.download
Assert-Exit 'Whisper and Piper model provisioning'
Write-Host 'Setup complete. Run scripts\start.ps1 to open the local console on http://127.0.0.1:8001.'
