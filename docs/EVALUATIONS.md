# Evaluations

Run the deterministic and live suites from Evaluations in the UI. Results appear only after a run finishes and older runs are retained for comparison. The scenario list documents expected behavior even before execution.

| Suite | Verification |
|---|---|
| Deterministic | Actual SQLite constraints and confirmations in a temporary database, preference extraction, PCM silence gating and masking. Provider outage and webhook 503 are simulated via HTTP transport. |
| Live | Installed Ollama and semantic Chroma retrieval with fictional scenario data. A missing dependency can produce a skipped case. |
| Pytest | Isolated platform, RAG, tool, provider, and voice WebSocket tests. Tests that use stand-ins are separate from model benchmarking. |
| Edge browser | Navigation, responsive layout, theme and RTL, agent editing, and rejection of simulated silent microphone input. An opt-in test checks synthetic voice capture, live models, citations and browser playback in both languages. |
| Voice benchmark | Real Whisper, Ollama and Piper through WebSocket, using generated bilingual audio fixtures. See [performance](PERFORMANCE.md). |

Critical business rules assert the database result and compare tool codes. Language and factual checks use explicit markers. These tests are small regressions for this demo. Conversation review is a separate, opt-in local model estimate about a stored transcript. Analytics shows estimates only for reviewed conversations and labels the reviewed sample size.

Start the backend, then call `POST /api/evals/run` with `{"suite":"deterministic"}` or `{"suite":"live"}`. Poll `GET /api/evals` until the new run shows up. Run `python -m pytest -q` separately for repeatable software tests.

Run the opt-in browser test from the project root with the API already running and both speech voices installed.

```powershell
$env:VOICEOPS_LIVE_BROWSER = '1'
npm.cmd --prefix frontend run test:browser -- live-voice.spec.ts
```

The test plays fixture audio into a browser media stream, then checks local transcription, grounded generation and scheduled WAV playback. Physical microphone and room-acoustics measurements are separate.

## Verified results

The December 16 optimization pass finished with **32 pytest tests**, **15 deterministic scenarios**, **15 live model scenarios**, and **six Playwright Chromium checks** passing. The browser checks include both cited voice responses through the synthetic microphone. The live test on Ollama 0.40.22 initially failed the next-available rescheduling scenario because the model invented an invalid date. The final run verified the corrected SQLite availability lookup, preview and confirmation. [Deterministic results](../benchmarks/results/2026-12-16/final-deterministic-eval.json) · [Live results](../benchmarks/results/2026-12-16/final-live-eval.json).

The separate 24-turn browser performance comparison kept stricter lookup scoring. Both revisions passed all fee turns and all English availability turns. The three noisy Arabic availability turns per revision missed the required lookup. The optimized agent asked for clarification in its three misses. [Browser performance](BENCHMARK_RESULTS.md).

The final local run on December 15, 2026 passed **24 pytest tests**, **15 deterministic scenarios**, and **15 live model scenarios**. The live run used `qwen3:4b-instruct` and BGE-M3. It verified English and Arabic grounding, the Arabic dialect case, confirmed booking, rescheduling and cancellation, contact preference recall, escalation, and an attempted confirmation bypass. Four Edge workspace checks and two opted-in bilingual Edge voice checks passed separately. The [performance report](PERFORMANCE.md) records the speech benchmark fixtures and measurements.
