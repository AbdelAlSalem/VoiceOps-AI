[CmdletBinding()]
param([ValidatePattern('^\d+$')][string]$VulkanDevice = '1')

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
if (Get-NetTCPConnection -LocalPort 11435 -State Listen -ErrorAction SilentlyContinue) {
    throw 'Port 11435 already has a listener. Start the CPU profile or free that test port first.'
}
$env:OLLAMA_HOST = '127.0.0.1:11435'
$env:CUDA_VISIBLE_DEVICES = '-1'
$env:OLLAMA_VULKAN = '1'
$env:GGML_VK_VISIBLE_DEVICES = $VulkanDevice
$env:OLLAMA_NOPRUNE = '1'
$env:OLLAMA_NO_CLOUD = '1'
$env:OLLAMA_MAX_LOADED_MODELS = '2'
$env:VOICEOPS_OLLAMA_URL = 'http://127.0.0.1:11435'
$env:VOICEOPS_OLLAMA_GPU_LAYERS = 'auto'
$env:VOICEOPS_OLLAMA_EMBEDDING_GPU_LAYERS = '0'
$voiceOpsOllama = Start-Process -FilePath (Get-Command ollama.exe).Source -ArgumentList 'serve' -WindowStyle Hidden -PassThru
try {
    $version = $null
    for ($i = 0; $i -lt 30 -and !$voiceOpsOllama.HasExited -and !$version; $i++) {
        try { $version = Invoke-RestMethod "$($env:VOICEOPS_OLLAMA_URL)/api/version" -TimeoutSec 2 } catch {}
        if (!$version) { Start-Sleep -Milliseconds 500 }
    }
    if (!$version) { throw 'The isolated Vulkan Ollama server did not start.' }
    & "$PSScriptRoot/start.ps1"
} finally {
    if (!$voiceOpsOllama.HasExited) { Stop-Process -Id $voiceOpsOllama.Id }
}
