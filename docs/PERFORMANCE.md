# Voice performance

See the [December 16 comparison](BENCHMARK_RESULTS.md) for the archived baseline, candidate, browser and GPU runs. The original v2 measurements below cover the earlier December 15 verification.

The current socket records capture duration and transport span, the automatic endpoint pause, PCM preparation, speech-worker queue and model load, recognition, embedding load and inference, Chroma search, LLM load and prompt evaluation, first visible token and generation rate, tool execution, first synthesis and audio send. Web Audio separately records WAV receipt, decode, scheduling and first non-silent signal. End-to-end browser timing uses a single browser clock. Concurrent stage durations may overlap.

The backend persists timing numbers on the original turn and aggregates them by listening mode. The browser sends a bounded acknowledgement once per authenticated turn. Settings samples workstation CPU and RAM, API process RSS, optional NVIDIA utilization and model residency. [Server sampler](../backend/app/core/performance.py) · [Browser timing](../frontend/src/voiceTelemetry.ts).

VoiceOps measures each turn from the end of the submitted utterance. The voice transport emits monotonic per-turn measurements and persists them with the session. The Dashboard aggregates persisted rows, including response timing when a user types instead of speaking. An empty dataset renders as an empty dashboard.

## Reproduce

Start the local API, wait for the fictional knowledge documents to show **Indexed**, and run from the project root in PowerShell. Match `--url` to your development port.

```powershell
.\.venv-v2\Scripts\python.exe -X utf8 -m scripts.benchmark_voice --url http://127.0.0.1:8001 --model qwen3:4b-instruct --runs 3 --warmup 1
```

The runner creates two fictional benchmark contacts, synthesizes fixed English and Arabic dental-cost questions with the installed Piper voices, converts those WAVs to 16 kHz PCM16, and sends the frames over the same authenticated WebSocket used by Voice Studio. The service detects language automatically, transcribes with Faster-Whisper, retrieves clinic knowledge, streams Ollama’s reply and returns Piper WAV clips. The runner checks the response language, price, dental document citation, and non-silent WAV samples. Benchmark conversations are deleted after the turn unless `--keep-conversations` is set. Use `--output PATH` to write the actual transcripts and timing events to JSON. Use `--mode handsfree` to exercise automatic endpoint detection.

The **Warm up models** control in Settings loads Faster-Whisper and Piper, and asks Ollama to keep the configured chat model resident. You can also call `POST /api/models/warmup`. This reduces model-loading cost. The first real prompt still has to build its inference cache. The benchmark runs each language once by default and excludes those warm-up turns from its percentiles. Report those first timings separately when measuring a fresh server.

On the test workstation, the Ollama CUDA runner failed with `CUDA error: device kernel image is invalid`. Setting `VOICEOPS_OLLAMA_GPU_LAYERS=0` ran the same downloaded models on the CPU. Whisper used CPU INT8 in both configurations.

## Test workstation

The December 14, 2026 run used Windows 10 Home build 19045, an Intel Core i7-11370H (4 cores, 8 logical processors), 15.7 GiB RAM, and an RTX 3050 Ti Laptop GPU with 4 GiB VRAM. Inference used CPU-only Ollama 0.40.15 with Qwen3 `qwen3:4b-instruct` Q4_K_M at a 4,096-token context, `bge-m3:latest`, Faster-Whisper `small` CPU INT8 with four threads, and Piper 1.9.1 with `en_US-joe-medium` and `ar_JO-clartts-medium`.

One Windows process snapshot during the warmed benchmark showed a **913 MiB working set** for FastAPI and separate **1,216 MiB** and **3,363 MiB** working sets for the two Ollama runners. These are resident sets at one point in time.

## Warm-up and repeatability

The first English turn after restarting the service took **54.0 s** to first audio. The first Arabic turn took **38.6 s**. These warm-up turns are excluded from the repeated-turn percentiles. CPU model loading and uncached prompt evaluation account for much of the difference. Repeated use of the same dental-cost question takes advantage of Ollama’s prompt cache, so new topics and changing conversation histories can take longer.

## Measured push-to-talk results

Both warm-up turns and all six measured turns passed. The agent gave the fictional 150 SAR dental consultation fee in the requested language, cited `dental-fees.md`, and returned non-silent speech. English STT reproduced the fixture question. Arabic STT preserved the dental-cost question with a small word error. The first audio clip reached the benchmark client before the final text event in all six measured turns.

| Metric | p50 | p95 |
| --- | ---: | ---: |
| Faster-Whisper transcription | 3.85 s | 4.79 s |
| Semantic retrieval | 73.6 ms | 97.3 ms |
| Ollama time to first visible token | 367.6 ms | 438.2 ms |
| Ollama generation rate | 5.9 tokens/s | 6.1 tokens/s |
| Piper synthesis across all phrases | 747.4 ms | 1,015.2 ms |
| End of utterance to server first audio | 9.13 s | 11.16 s |
| End of utterance to client receiving first audio | 9.16 s | 11.18 s |
| End of utterance to full turn delivery | 10.36 s | 12.77 s |

The percentiles combine three English and three Arabic repetitions and use linear interpolation. This sample describes the two fixed fixtures on this CPU. It provides limited evidence about tail latency with varied speakers or prompts.

## Measured hands-free results

Both single-run hands-free checks passed. The runner sent speech and silence at microphone pace. The voice activity detector closed the turn automatically, and both replies returned a dental document citation and non-silent speech before the final text event.

| Fixture | Server first audio from automatic endpoint | Client first WAV from end of speech |
| --- | ---: | ---: |
| English | 8.25 s | 8.65 s |
| Arabic | 11.90 s | 12.58 s |

```powershell
.\.venv-v2\Scripts\python.exe -X utf8 -m scripts.benchmark_voice --model qwen3:4b-instruct --mode handsfree --runs 1 --warmup 0
```

## Browser checks

Two separate Edge checks fed English and Arabic fixtures into a browser media stream and exercised the app's AudioWorklet, WebSocket, citations, WAV decoding and playback start. Server-observed first audio arrived in 64.08 seconds for the English cold turn and 44.58 seconds for the first Arabic turn. These checks used fresh context and are separate from the six warmed benchmark repetitions.

## Timing definitions

| Metric | Boundary |
| --- | --- |
| STT | Speech worker start through completed transcription, including cold load when applicable |
| Retrieval | Semantic search, including local BGE-M3 inference and ChromaDB query |
| LLM time to first token | First Ollama request through first visible generation token; retrieval is measured separately |
| LLM token rate | Ollama evaluation-token count divided by its reported token-evaluation time |
| TTS | Sum of backend synthesis time for delivered phrases, including queue wait and first-use model load |
| Time to first audio | End of the submitted utterance through first WAV synthesis, immediately before the server sends it |
| Client receives first audio | End-of-utterance signal through receipt of the first complete WebSocket WAV payload |
| Full turn | End of the submitted utterance through generation and delivery of all phrases |

The transport reports whole-utterance STT and phrase-level reply audio. Piper can synthesize one phrase while Ollama generates the next, so component timings can overlap. Physical microphones, varied accents, playback acoustics, and noisy environments require separate recognition measurements. The start of speaker playback depends on browser decoding and scheduling. Hardware temperature, background activity, cache state and model settings affect all percentiles.
