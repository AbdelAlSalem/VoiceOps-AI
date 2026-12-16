# Interview demonstration

## Five-minute walkthrough

1. Open Settings and show which LLM, embedding model, transcription model and Piper voices are detected on the machine. Warm them before the interview and record the measured response time.
2. In Voice Studio, start a call with `demo-alex`. Ask “How much does a dental consultation cost?” using push-to-talk. Follow one citation into Knowledge Base. Choose Arabic and ask “بكم كشف الأسنان عندكم؟”.
3. Ask to check dental availability and select a slot the agent gives you. Pause at the preview, then approve. Show the persisted outcome in Conversations and the safe tool audit in Settings.
4. Say “I prefer afternoon appointments.” End the call. Start a second call with the same fictional contact and ask “Do you remember my preferred appointment time?”. Show the persisted preference in Contacts.
5. Run the deterministic evals and explain what depends on model quality. Show one live result and one measured audio timing. If there is time, add a `call.completed` subscription and send a test delivery from Integrations.
6. Open Analytics for p50 and p95 by listening mode, then open the benchmark report. Explain why the usable latency boundary is first non-silent signal in the browser, why Small retained better Arabic recognition, and why Vulkan first-load cost and warm throughput lead to different choices. [Benchmark results](BENCHMARK_RESULTS.md).

## Questions to practice

| Question | Explain it using the implementation |
|---|---|
| Is the transcription streaming? | The [worklet](../frontend/public/capture-worklet.js) streams PCM. The [WebSocket connection](../backend/app/api/voice.py) passes a complete utterance to Faster-Whisper after a pause or push-to-talk release. |
| Where can response latency accumulate? | Endpointing, transcription, embedding, prompt evaluation, decode, phrase blocking, synthesis and browser playback are distinct stages. Use [the timing report](PERFORMANCE.md) to walk through the measured path. |
| Why are both SQLite and Chroma needed? | SQLite holds scheduling and conversation records with transactions. Chroma indexes dense multilingual vectors with page-level metadata. [Storage](../backend/app/repositories/store.py), [retrieval](../backend/app/rag/knowledge.py). |
| What stops an injected prompt from booking? | Tool schemas and enabled tools constrain the request. A deterministic preview-and-approval transaction checks session scope, revision, availability and replay. [BusinessTools](../backend/app/tools/business.py). |
| What does session memory contain? | A bounded transcript context plus a small allowlist of explicit time preferences and language. [Preference extraction](../backend/app/memory/preferences.py). |
| How do you interrupt speech? | The browser stops its playback queue and the server invalidates the turn. An already-running native inference can finish in the background, but stale output is discarded. |
| Why use MCP and webhooks? | MCP is read-oriented capability discovery and invocation. Signed webhooks deliver events after a state change and retry with the same ID. [MCP](MCP.md), [delivery worker](../backend/app/webhooks/delivery.py). |
| What changes before production? | Design authentication and authorization, tenant isolation, audited retention workflows, telephony transport, monitoring, and a representative multilingual speech evaluation. |

## CV entry

Built a local-first Arabic and English voice agent with FastAPI, React, Faster-Whisper, Ollama and Piper. Integrated Chroma retrieval, confirmation-gated SQLite scheduling, MCP and signed webhooks. Reduced median time to first browser audio from 27.00 to 10.28 seconds in a 24-turn synthetic A/B comparison and verified scheduling rules with automated tests.
