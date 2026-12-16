[CmdletBinding()]
param([switch]$Warm)

$ErrorActionPreference = 'Stop'
$VoiceOpsBase = 'http://127.0.0.1:8001'
try {
    $VoiceOpsHealth = Invoke-RestMethod "$VoiceOpsBase/api/health" -TimeoutSec 10
} catch {
    throw 'Start VoiceOps with scripts\start.ps1 or scripts\dev.ps1 first.'
}
$VoiceOpsHealth | ConvertTo-Json -Depth 8
if ($Warm) {
    $VoiceOpsWarmup = Invoke-RestMethod "$VoiceOpsBase/api/models/warmup" -Method Post -TimeoutSec 180
    $VoiceOpsWarmup | ConvertTo-Json -Depth 5
    if ($VoiceOpsWarmup.PSObject.Properties | Where-Object Value -ne 'ready') { exit 1 }
}
if (!$VoiceOpsHealth.ollama.available -or !$VoiceOpsHealth.ollama.embedding_ready -or
    $VoiceOpsHealth.config.model -notin $VoiceOpsHealth.ollama.models -or !$VoiceOpsHealth.speech.stt.available -or
    $VoiceOpsHealth.speech.tts.missing.Count -gt 0) { exit 1 }
