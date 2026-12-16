# VoiceOps performance benchmark

December 15–16, 2026 · Windows 10 Home 22H2, build 19045 · Core i7-11370H, 4 cores and 8 threads · 15.7 GiB RAM · RTX 3050 Ti Laptop, 4 GiB VRAM, driver 546.80, reported CUDA 12.3. The models were Qwen3 `qwen3:4b-instruct` Q4_K_M (`0edcdef34593`), BGE-M3 F16, Faster-Whisper 1.2.1 with CTranslate2 4.9.3 and CPU INT8, and Piper 1.9.1 with Joe and ClArTTS. The app used Python 3.12.10 and Node 22.14.0.

The baseline came from a verified pre-change archive with a clean fictional dataset. The candidate used a separate seeded data directory. Both used loopback connections on this workstation. Percentiles use linear interpolation. Small test sets expose regressions and illustrate stage costs. They provide limited coverage of production speech or tail latency. [Synthetic run records](../benchmarks/results/2026-12-16).

## Browser playback comparison

Each revision ran 12 measured turns after two primers through Playwright's bundled Chromium, with identical Piper-generated microphone fixtures and Ollama 0.40.22. There were six English and six Arabic turns, split evenly between fee RAG and appointment lookup. Eight were push-to-talk and four were hands-free. Time starts at push-to-talk submit or the end of the hands-free fixture and stops at the first non-silent sample observed in the Web Audio graph. The first browser timing includes valid and failed answers that played audio. The strict row includes only turns that returned the expected citation or verified native lookup.

| First browser render, p50 / p95 | Archived baseline | Candidate |
| --- | ---: | ---: |
| All measured audio, n=12 each | 27.00 / 68.18 s | 10.28 / 14.11 s |
| Strictly correct, n=9 each | 27.02 / 68.70 s | 8.95 / 14.16 s |
| Fee RAG, n=6 each | 23.90 / 27.61 s | 7.80 / 11.46 s |
| English verified lookup, n=3 each | 66.62 / 69.73 s | 10.36 / 14.89 s |
| Push-to-talk, n=8 each | 25.43 / 68.71 s | 10.53 / 14.31 s |
| Hands-free, n=4 each | 27.00 / 60.68 s | 9.58 / 12.64 s |
| First in session, n=6 each | 45.46 / 69.21 s | 8.99 / 14.14 s |
| Second in session, n=6 each | 27.00 / 44.89 s | 10.80 / 12.87 s |
| Payload to browser render, n=12 each | 0.169 / 0.454 s | 0.149 / 0.291 s |

Both revisions scored 6/6 on English and 3/6 on Arabic. All Arabic fee turns passed. All three noisy Arabic appointment turns missed the native lookup assertion. The archive spoke unverified times. The candidate asked for clarification. Session order paired English first with Arabic second, so the session rows combine language and context effects. The absolute median remains above the 5-second target. Faster-Whisper remained around 4–5 seconds for the measured browser fixtures.

The baseline English and Arabic primer playback times were 66.26 and 54.21 seconds. The candidate primers played at 12.21 and 22.39 seconds. The sequential runs shared the workstation and the Ollama daemon, so primer model residency and prompt cache state differed. No physical speaker or room delay was measured. [Baseline samples](../benchmarks/results/2026-12-16/baseline-browser.json) · [Candidate samples](../benchmarks/results/2026-12-16/candidate-browser.json).

## Bilingual push-to-talk over WebSocket

The runner submits two fixed Piper utterances to the real FastAPI voice socket. Each configuration measured three English and three Arabic warm turns. Here every turn that produced audio contributes to latency. A strict pass requires the correct language, fee, source citation and non-silent playback payload.

| Warm push-to-talk | Archived baseline | Candidate |
| --- | ---: | ---: |
| Strict pass | 3/6 | 6/6 |
| English strict pass | 3/3 | 3/3 |
| Arabic strict pass | 0/3 | 3/3 |
| Server first WAV, p50 / p95 | 8.79 / 10.09 s | 8.17 / 12.21 s |

All six archived replies gave the correct price. The three Arabic replies omitted the visible citation. The candidate had better grounding and median, with a slower observed tail. Initial English first WAV was 63.41 seconds on the archive and 23.80 seconds on the candidate. Ollama changed from 0.40.15 to 0.40.22 between these runs. Machine load and model residency also differ, so this comparison cannot isolate the effect of the application changes. The browser comparison used Ollama 0.40.22 for both revisions.

On those six warm turns median STT was 4.14 versus 4.92 seconds, median model first token was 0.399 versus 0.225 seconds, and median total turn delivery was 14.46 versus 8.18 seconds. The candidate's focused prompt asks for one cited phrase and omits tool schemas only for eligible fee questions.

## Transcription and endpointing

All three Faster-Whisper profiles decoded the same frozen 12 synthetic files with four CPU threads and INT8. Arabic WER includes the mixed-language cases. Entities are checked against expected normalized forms. Processing time covers full utterance decoding. [Corpus and scoring](ARABIC_EVALUATIONS.md).

| Profile | Processing p50 / p95 | WER | CER | Arabic WER | English WER | Entities |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Small, beam 2 | 6.25 / 8.45 s | 36.14% | 15.93% | 45.16% | 9.52% | 50.00% |
| Small, beam 1 | 5.18 / 6.38 s | 39.76% | 16.97% | 50.00% | 9.52% | 44.74% |
| Base, beam 2 | 1.46 / 3.21 s | 57.83% | 27.94% | 74.19% | 9.52% | 31.58% |

Small beam 2, Small beam 1 and Base beam 2 had median real-time factors of 2.07, 1.88 and 0.51 respectively. Median process CPU time was 18.02, 17.80 and 5.66 CPU-seconds across threads. Peak sampled resident memory was 433, 427 and 238 MiB.

In a later sequential thread comparison on the same files, Small beam 2 produced identical transcripts at 3.47 / 3.61 seconds on four threads and 4.20 / 4.33 seconds on two threads. The two-thread run used 8.32 CPU-seconds per sample at the median, versus 13.80 on four threads. Four threads remain the default because the voice path prioritizes elapsed decode time. The four-thread repeat was faster than the earlier model comparison in this section, so use the two later runs together when comparing threads. [Two threads](../benchmarks/results/2026-12-16/small-beam2-threads2.json) · [Four threads](../benchmarks/results/2026-12-16/small-beam2-threads4-repeat.json).

Small with beam 2 remains the default because it recovered more Arabic words and entities. Faster-Whisper's bundled Silero filters audio within the final decode. The application keeps its energy gate for realtime onset and endpointing. Smart Turn v3.2 accepted 9/12 complete samples and ended 10/12 clipped samples prematurely. Its 23 warm predictions took 115.21 ms p50 and 122.34 ms p95, so it remains a benchmark dependency. These results describe a synthetic cutoff probe.

## GPU inference

The Ollama 0.40.15 CUDA runner logged `invalid device kernel image` on this driver. The exact underlying compatibility fault was unresolved. Both isolated inference runs used 0.40.15 and the same Qwen quantization. The Vulkan profile exposed the NVIDIA adapter as device 1. It offloaded 27/37 layers with about 2.26 GiB model offload and reached 2,330 MiB of total reported GPU use in the sampled interval. BGE-M3 stayed resident on CPU alongside Qwen. The launcher uses process-scoped configuration and the regular profile remains available.

| Warm inference boundary, four requests each | CPU p50 / p95 | Vulkan p50 / p95 |
| --- | ---: | ---: |
| First stream event | 1.873 / 5.859 s | 1.172 / 3.111 s |
| Complete response or tool call | 3.142 / 5.875 s | 1.770 / 3.157 s |
| Bilingual response and tool checks | 4/4 | 4/4 |

Cold first event was 10.971 seconds on CPU and 18.954 seconds on Vulkan. This benchmark isolates Ollama inference. Its timings exclude STT, retrieval query orchestration, synthesis, and browser rendering. [Ollama GPU documentation](https://docs.ollama.com/gpu).

The same isolated comparison on the currently installed Ollama 0.40.22 again offloaded 27/37 layers, with BGE-M3 resident on CPU. The Vulkan profile completed both fee cases and missed both exact native tool argument checks. CPU passed all four. The faster Vulkan timings include those two failed checks. CPU remains the working default and Vulkan is an experimental profile.

| Ollama 0.40.22, four warm requests each | CPU p50 / p95 | Vulkan p50 / p95 |
| --- | ---: | ---: |
| First stream event | 1.420 / 4.554 s | 0.366 / 1.477 s |
| Complete response or tool call | 2.371 / 4.554 s | 1.340 / 2.316 s |
| Strict fee and native argument checks | 4/4 | 2/4 |

Cold first event was 8.493 seconds on CPU and 10.482 seconds on Vulkan. [Current inference run](../benchmarks/results/2026-12-16/inference-0.40.22.json).

## Reproduce

Use separate data directories and loopback ports when comparing revisions. Reuse the saved browser fixture JSON on both runs. Run only one timing workload at a time. See [performance instrumentation](PERFORMANCE.md) and [the evaluation guide](EVALUATIONS.md).

Run the isolated API from the revision under test. Use its corresponding built frontend. Change both port references when starting another revision.

```powershell
$env:VOICEOPS_DATA_DIR = Join-Path $env:TEMP ('voiceops-test-' + [guid]::NewGuid())
$env:VOICEOPS_ALLOWED_ORIGINS = '["http://127.0.0.1:8004"]'
$env:VOICEOPS_OLLAMA_GPU_LAYERS = '0'
.\.venv-v2\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8004 --ws-max-size 65536 --no-access-log
```

Run the benchmark from a second PowerShell window after the seeded documents are indexed.

```powershell
npm.cmd --prefix frontend exec -- playwright install chromium --only-shell
node scripts/benchmark_browser.mjs --url http://127.0.0.1:8004 --fixtures "$env:TEMP\voiceops-browser-fixtures.json" --out "$env:TEMP\voiceops-browser-report.json" --turns 12 --warmups 2 --mode mixed --turns-per-session 2 --channel bundled
.\.venv-v2\Scripts\python.exe -X utf8 -m scripts.benchmark_voice --url http://127.0.0.1:8004 --runs 3 --warmup 1 --output "$env:TEMP\voiceops-ptt.json"
.\.venv-v2\Scripts\python.exe -X utf8 -m scripts.benchmark_inference --profile both --runs 4 --output "$env:TEMP\voiceops-inference.json"
```

## Engineering decisions

| Change | Previous behavior and measurement gap | Implementation and validation |
| --- | --- | --- |
| Stage-level instrumentation | Voice metrics ended at server synthesis or client receipt. Model residency and speech queue time were implicit. | [Voice socket](../backend/app/api/voice.py), [runtime sampler](../backend/app/core/performance.py), and [browser hook](../frontend/src/useVoice.ts) provide numeric timings and audio graph observation. Playwright exercises navigation and capture; the protocol tests cover one authenticated, bounded timing write. |
| Ollama and retrieval | The chat and embed calls shared placement settings and repeated query vectors were recomputed. | [Ollama provider](../backend/app/providers/ollama.py) and [knowledge service](../backend/app/rag/knowledge.py) expose load timings, allow CPU embeddings with Vulkan chat, and reuse a query vector within its active session and knowledge revision. Mocked GPU failure tests cover the retry boundary. Cache tests cover session isolation and revision invalidation. |
| Grounded fee prompt | A short fee question could carry all tool schemas and generate several sentences. The reproduced Arabic socket sample omitted citations. | [Agent engine](../backend/app/agents/engine.py) uses the focused prompt only after matching the fee source. The socket comparison verifies citation, price, language and speech payload. |
| Verified availability reply | The archived browser run offered appointments after a noisy Arabic transcript without a successful lookup. Listing all eight slots could also take a second model response. | The agent limits clear availability requests to the native lookup schema and formats up to two verified slots directly. The regression exercises the actual SQLite-backed tool and rejects a fabricated time. Appointment changes still use the confirmation workflow. |
| Open-ended rescheduling | A live reschedule request for the next available morning produced a spurious date outside the booking window. | The reschedule availability read omits a model-added date on open-ended earliest-slot requests. Caller date constraints still go through tool validation. Regression tests exercise both paths, including the invalid-date result for an explicit calendar constraint. |
| Speech preview and model selection | Recognition ran once after endpoint. Transcript latency was coupled to final decode. | [Speech service](../backend/app/audio/speech.py) exposes configurable beams and the socket offers one bounded, optional preview. Partial text is ephemeral and masked, with a protocol regression. The frozen bilingual corpus and Smart Turn cutoff probe determine the defaults. |
| Transport and synthesis | AudioWorklet frame capture and phrase-level Piper WAV streams already supported ordered playback and interruption. | Capture frame metadata and browser audio observation add delay visibility. The [voice protocol](VOICE_PIPELINE.md) records cancellation, scheduling and boundary semantics. [Integration review](OPEN_SOURCE_INTEGRATIONS.md) records the provider and transport decisions. |

The final verification passed 32 pytest cases, 15 deterministic scenarios, 15 live model scenarios, and six Playwright Chromium checks. Frontend lint, type checking and production build passed. MCP discovery and local read-only scheduling, preview, and semantic search passed against the main service. [Evaluation results](EVALUATIONS.md).
