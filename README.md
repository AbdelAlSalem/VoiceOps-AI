# VoiceOps AI

VoiceOps AI is an independent local-first portfolio prototype by Abdelqader Al-Salem. It demonstrates an Arabic and English voice agent for a fictional clinic. The Windows demo uses locally installed models and runs without Docker, API keys or paid services. The project has no production certification. [Author website](https://abdelqader.dev).

![Voice Studio desktop view](docs/screenshots/voice-studio.png)

[Overview screenshot](docs/screenshots/overview.png) · [Architecture](docs/ARCHITECTURE.md) · [Interview guide](docs/INTERVIEW_GUIDE.md)

## Verified features

- Arabic and English speech capture over WebSockets, with push-to-talk, hands-free endpointing, streamed Piper playback and interruption.
- Faster-Whisper CPU transcription, local Ollama streaming with native tools, and BGE-M3 and Chroma retrieval with document citations.
- SQLite conversation history, contact preferences and confirmation-gated booking, rescheduling and cancellation.
- Read-oriented MCP tools, signed loopback webhooks with delivery retries, audit logs and deterministic and live-model evaluations.
- First-audio and stage latency analytics, CPU and RAM monitoring, optional NVIDIA readings and Ollama model residency.

## Start on Windows

Install 64-bit Python 3.12, Node.js 22.12 or later, and [Ollama for Windows](https://ollama.com/download/windows). Open Ollama and run the following in PowerShell from the project root.

```powershell
git clone https://github.com/AbdelAlSalem/VoiceOps-AI.git
Set-Location VoiceOps-AI
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
powershell -ExecutionPolicy Bypass -File scripts\start.ps1
```

Open [VoiceOps AI](http://127.0.0.1:8001). Go to **Voice Studio**, start a session for **Alex Morgan**, and use the microphone button to record and submit a short utterance. Grant microphone access to the loopback site when the browser prompts. Use **Hands-free** to send turns after a pause. Text input is available in the same session.

- **Already set up?** Run `scripts\start.ps1` and open port 8001.
- **Working on the UI?** Run `scripts\dev.ps1` and open port 5173. The Vite proxy forwards REST and WebSocket requests to port 8001.
- **Missing models?** Run `scripts\health.ps1 -Warm` with the API running. Setup installs models only after reporting hardware and checking disk space. Use `-SkipModels` for dependency-only setup.
- **Ollama returns a model-runner error?** Set `VOICEOPS_OLLAMA_GPU_LAYERS=0` in `.env`, then restart VoiceOps. This fallback addresses the CUDA failure observed on the development laptop. See the [Ollama guide](docs/OLLAMA.md).
- **Testing Vulkan chat inference?** Stop the running VoiceOps API, then run `powershell -ExecutionPolicy Bypass -File scripts\start-vulkan.ps1 -VulkanDevice 1`. The launcher starts a separate Ollama service on loopback port 11435 and uses CPU for BGE-M3. Device indices depend on the machine. See [benchmark results](docs/BENCHMARK_RESULTS.md) for the measured profile.

## Architecture and model selection

```mermaid
flowchart LR
  MIC[Microphone] --> VAD[AudioWorklet and VAD]
  VAD --> STT[Faster-Whisper]
  STT --> ENGINE[FastAPI agent]
  ENGINE <--> OLLAMA[Ollama chat]
  ENGINE <--> RAG[BGE-M3 and Chroma]
  ENGINE <--> TOOLS[SQLite tools and memory]
  ENGINE --> PIPER[Piper phrase synthesis]
  PIPER --> SPEAKER[Browser audio queue]
```

| Layer | Default |
|---|---|
| Browser | React, TypeScript, Vite, TanStack Query, Recharts, Web Audio and AudioWorklet |
| API | FastAPI, HTTPX, Pydantic, SQLite and WebSockets |
| Conversation | `qwen3:4b-instruct` with a 4,096-token context. Install a compatible alternate model to select it in Voice Studio. |
| Transcription | Multilingual Faster-Whisper `small` with CPU INT8 and beam size 2. The `base` experiment traded Arabic accuracy for speed. |
| Speech synthesis | Piper `en_US-joe-medium` and `ar_JO-clartts-medium` |
| Retrieval | BGE-M3 via Ollama `/api/embed`, persistent Chroma, source file and page metadata |
| Integrations | MCP Python SDK over stdio, signed local webhook deliveries, retry and delivery history |

Configuration lives in `.env` and the local settings database. Models and new application data are kept in `models/` and `data/`. See [model and voice licenses](docs/OLLAMA.md), [voice protocol](docs/VOICE_PIPELINE.md), and [RAG internals](docs/RAG.md).

`.env.example` defaults to CPU inference, Whisper Small INT8 and partial transcription off. Setup pulls `qwen3:4b-instruct` and `bge-m3` from the local Ollama service, then downloads the required Whisper and Piper files from upstream.

## See the agent work

Ask “How much does a dental consultation cost?” or “بكم كشف الأسنان عندكم؟”. The agent uses the Cedar Clinic fee sheet and surfaces sources. Ask for afternoon dental availability, then request one of the returned times. Approve the exact preview to commit the fictional appointment. Bookings, reschedules and cancellations use [validated function calls](docs/FUNCTION_CALLING.md).

Tell the agent “I prefer afternoon appointments.” End the session and call again as Alex. Ask it to recall your preference. Review the persisted memory, transcript, call metrics and audit trail. The Overview and Analytics pages use stored conversations. Completion rate means the fraction of ended sessions with a successful appointment action. Escalation means a staff follow-up flag. Request an optional local AI estimate in a completed conversation to populate sentiment and QA analytics. These estimates reflect the model's interpretation of the text and do not measure customer survey responses.

## API and testing

FastAPI exposes [OpenAPI documentation](http://127.0.0.1:8001/docs). Main resources are `/api/health`, `/api/agents`, `/api/conversations`, `/api/voice/{id}`, `/api/knowledge/documents`, `/api/analytics`, `/api/integrations`, and `/api/evals`. The [voice protocol](docs/VOICE_PIPELINE.md) describes the WebSocket path and audio frames. The [MCP guide](docs/MCP.md) describes discovery and tool invocation.

```powershell
.\.venv-v2\Scripts\python.exe -m pytest -q
npm.cmd --prefix frontend run lint
npm.cmd --prefix frontend run typecheck
npm.cmd --prefix frontend run build
.\.venv-v2\Scripts\python.exe -m scripts.check_mcp
```

With the app running, run `npm.cmd --prefix frontend run test:browser` to exercise the desktop, mobile and voice interfaces in Microsoft Edge.

To use Playwright's bundled Chromium instead, run the following from the project root.

```powershell
npm.cmd --prefix frontend exec -- playwright install chromium --only-shell
$env:VOICEOPS_BROWSER_CHANNEL = 'bundled'
npm.cmd --prefix frontend run test:browser
```

Use **Evaluations** to start a deterministic or live-model run. [Evaluation guide](docs/EVALUATIONS.md) · [Measured voice performance](docs/PERFORMANCE.md).

GitHub Actions runs the deterministic checks, pytest, frontend lint, type checking and build. Voice fixtures and live-model checks run separately against a locally provisioned instance.

## Measured performance

| Warm first browser audio | Archived baseline | Optimized | Reduction |
| --- | ---: | ---: | ---: |
| Median | 27.00 s | 10.28 s | 61.9% |
| p95 | 68.18 s | 14.11 s | 79.3% |

Each revision ran 12 measured turns after two primers in the same headless Chromium configuration. The fixtures covered English and Arabic fee retrieval and appointment lookups across push-to-talk and hands-free modes. The timer ran from submission or fixture end to the first non-silent Web Audio sample. Each revision passed 9/12 strict checks. Three noisy Arabic appointment turns per revision missed the tool assertion. The optimized build asked for clarification on its three misses.

The Windows 10 test laptop had a Core i7-11370H, 15.7 GiB RAM and an RTX 3050 Ti Laptop GPU with 4 GiB VRAM. Both browser runs used Ollama 0.40.22, Qwen3 4B Instruct Q4_K_M, BGE-M3, Faster-Whisper 1.2.1 and Piper 1.9.1. Whisper Small INT8 with beam 2 measured 9.52% English word error rate and 45.16% Arabic and mixed-language word error rate on the 12-file synthetic corpus. The CPU median remained above the 5 s target. Vulkan was faster in isolated inference and missed two exact native tool argument checks on Ollama 0.40.22. [Methodology and run records](docs/BENCHMARK_RESULTS.md) · [Arabic evaluations](docs/ARABIC_EVALUATIONS.md).

## Privacy and limitations

Use fictional data only. The console and integrations bind to loopback. Local session tokens, request bounds, origin checks, validation and masking provide baseline protection for a single-user demo. Regex masking is partial and can miss identifiers or recognize them incorrectly. SQLite and Chroma data are stored on the local filesystem. Toggle transcript persistence, use the retention settings, and delete conversations or contact memory from their respective pages. Audio is processed in memory. Running or redistributing voices is subject to the relevant voice terms.

The dependency audit lists the reported ChromaDB and `orjson` advisories and their applicability to the embedded runtime. [Security scope and dependency audit](SECURITY.md).

The browser streams PCM frames and Whisper transcribes completed utterances. Background noise, echo and dialect can affect hands-free operation. The installation has no telephone transport, production account authentication or multi-tenant controls. Knowledge search supports text-bearing PDFs. Webhook deliveries are restricted to the built-in loopback receiver.

The optional partial-transcript preview runs one bounded decode per hands-free utterance. It defaults to off. Field accuracy with physical microphones and background noise remains unmeasured. The [telephony design](docs/TELEPHONY.md) describes a future local SIP test.

## Roadmap

- Evaluate physical microphones, room noise and a broader sample of Arabic dialects.
- Improve end-of-turn accuracy and warm browser latency while preserving citations and tool correctness.
- Prototype SIP/RTP with Asterisk and a local softphone. [Telephony design](docs/TELEPHONY.md).

## License

Copyright © 2026 Abdelqader Al-Salem. Original VoiceOps source is licensed under GPL-3.0-or-later. Upstream components, fonts, models and voices retain their own licenses. Setup installs them separately. [GNU GPL](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md).
