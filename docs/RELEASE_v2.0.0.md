# VoiceOps AI v2.0.0

Initial public release of the optimized Arabic and English local-first clinic prototype. It includes streaming browser voice, local retrieval with citations, approval-gated appointment workflows, contact memory, MCP, signed local webhooks, audit history, evaluations and model and latency telemetry.

On 12 warm browser turns per revision, first-audio median dropped from 27.00 to 10.28 seconds and p95 from 68.18 to 14.11 seconds. Both revisions passed 9 of 12 strict checks. The optimized build requested clarification for the three noisy Arabic appointment cases. Physical microphone accuracy remains unmeasured. The CPU median remains above five seconds. [Methodology and results](BENCHMARK_RESULTS.md).

The Windows setup uses CPU inference by default and downloads model weights separately. Vulkan and partial transcription are experimental. SIP/Asterisk remains planned. [Setup](../README.md#start-on-windows) · [Third-party notices](../THIRD_PARTY_NOTICES.md) · [GNU GPL](../LICENSE).

The dependency audit records the remaining package-level alerts and why their HTTP and serialization paths are outside the supported embedded runtime. [Security scope](../SECURITY.md).

Release verification passed 33 pytest cases, including the 15-scenario deterministic evaluation, six Chromium checks, 15 live-model scenarios, frontend lint, type checking, production build and MCP discovery and tool calls. The Windows install was tested from a clean source snapshot using already provisioned local model weights.
