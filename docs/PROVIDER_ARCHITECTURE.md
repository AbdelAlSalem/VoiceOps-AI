# Local inference profiles

FastAPI constructs one Ollama client and one bounded speech service per process. The speech service owns Faster-Whisper and Piper residency. The voice connection owns turn IDs, cancellation, and telemetry. Only final transcripts enter the agent. Model placement and working-set data are shown in Settings.

The normal startup uses the current CPU configuration. The experimental Vulkan script starts a separate loopback Ollama process on port 11435. It hides CUDA, disables cloud, and allows Ollama to size Qwen placement while using CPU BGE embeddings. The measured Vulkan device was 1 on this laptop. Start one VoiceOps profile at a time on port 8001. Current Vulkan passed the two grounded fee cases and missed the exact native argument check in both tool cases. [Inference benchmarks](BENCHMARK_RESULTS.md#gpu-inference).

~~~powershell
powershell -ExecutionPolicy Bypass -File scripts\start.ps1
powershell -ExecutionPolicy Bypass -File scripts\start-vulkan.ps1 -VulkanDevice 1
~~~

Recognized GPU failures can trigger a CPU retry before the adapter forwards the first inference event. Once output has started, an error ends the turn to avoid duplicate audio or tool activity. [Ollama GPU documentation](https://docs.ollama.com/gpu) · [Residency API](https://docs.ollama.com/api/ps)

Set VOICEOPS_PARTIAL_STT=true before startup to try a single draft decode per utterance using the already loaded Whisper model. Model choices and warm state are reported through health diagnostics. [Voice pipeline](VOICE_PIPELINE.md)
