# Architecture

```mermaid
flowchart LR
    Browser[React console] -->|REST and WebSocket| API[FastAPI on loopback]
    API --> Voice[Voice connection and speech workers]
    Voice --> Agent[Agent engine]
    Agent --> Ollama[Ollama chat with optional Vulkan]
    Agent --> RAG[Knowledge retrieval]
    RAG --> Embedding[Ollama CPU embeddings and session cache]
    RAG --> Vector[(Chroma)]
    Voice --> Playback[WebSocket WAV and browser audio graph]
    Voice --> Timing[Turn timings and runtime sampler]
    Playback -->|Bounded timing acknowledgement| Timing
    Timing --> DB
    Agent --> Tools[Validated business tools]
    Tools --> DB[(SQLite)]
    API --> DB
    DB --> Delivery[Signed webhook worker]
    Delivery --> Receiver[Local test receiver]
    Host[MCP host] -->|stdio| MCP[VoiceOps MCP server]
    MCP -->|Read-only HTTP| API
```

| Ownership | Implementation |
|---|---|
| HTTP and WebSocket contracts | [api](../backend/app/api), [frontend contracts](../frontend/src/contracts.ts) |
| Application composition, retention and session context | [main.py](../backend/app/main.py) |
| Domain data and outbox transactions | [Store](../backend/app/repositories/store.py), [BusinessTools](../backend/app/tools/business.py) |
| Native Ollama inference | [provider](../backend/app/providers/ollama.py) |
| Audio frame handling and workers | [voice route](../backend/app/api/voice.py), [audio](../backend/app/audio) |
| Chunk extraction and persistent vectors | [KnowledgeBase](../backend/app/rag/knowledge.py) |
| MCP and webhook boundaries | [MCP](../backend/app/mcp/server.py), [delivery](../backend/app/webhooks/delivery.py) |

The app uses explicit SQLite statements and short transactions for the local scheduling and outbox paths. WAL permits readers during writes. Partial unique indexes enforce appointment exclusivity even when two session previews race. Session messages carry citations and tool results as metadata. A conversation stores the agent configuration selected at start, so editing an agent does not change an in-flight session.

Only one backend process should write the same local vector store. SQLite and Chroma have separate persistence, so indexing uses a generation per successful update and exposes failed or stale rows for re-indexing. The MCP process calls the active FastAPI process so it sees the same appointment data and vector state.

The v2 database lives under `data/`. The v1 source, virtual environment, and `voiceops.db` remain available for the old prototype. They use different data models, so v2 seeds a new fictional dataset.

The embedding cache is short-lived, bounded, and scoped to the session and index generation. Focused fee questions require semantic retrieval and a fee document match. Clear availability requests expose a single native lookup tool and speak at most two slots from its verified result. Appointment changes and contact actions use the standard tool-capable agent route. See the [provider contracts](PROVIDER_ARCHITECTURE.md) and [benchmark results](BENCHMARK_RESULTS.md).
