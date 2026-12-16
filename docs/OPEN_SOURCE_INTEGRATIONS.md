# Open-source integration review

| Project | Reviewed revision | Local decision |
| --- | --- | --- |
| Pipecat | d4b883714c10230c50eadfbb546565b0d7aa2a32 | Reviewed framing and interruption. Existing FastAPI session, approval, and cancellation semantics make an orchestration migration disproportionate. |
| Smart Turn | 4e12f2bbef04e47c348836f57100885f6973a5ae | Probed the 8.68 MB quantized v3.2 ONNX weight using the installed Mel extractor and ONNX Runtime. See benchmark results for cutoff errors. |
| WhisperLive | fd4b2ecd1369cf302d59d7a99b091f41e4bbaec5 | Studied rolling audio buffering and Faster-Whisper reuse. VoiceOps adds one optional draft decode inside its socket pipeline. |
| whisper.cpp | c331e9ca30b539cb5104150cabd654b6d6cd011c | Reviewed Windows CPU, Vulkan, and rolling-window transcription. A resident server comparison with separate GGML weights remains pending. |
| llama.cpp | 557d16642f31c0de2a1781b6b5a2d9ab403e83c3 | Measured the llama-server shipped with Ollama under Vulkan. A standalone provider would need separate template and tool-call compatibility testing. |
| FastRTC | 59ca4f77e1669a9599c0895fd0d7c39f356bf89f | Reviewed WebRTC, WebSocket, and pause detection. Loopback measurements justify addressing inference and speech processing first. |
| Silero VAD | 446da2ad95fc90d67a3b12e12ea3f5410b9b3ec4 | Faster-Whisper already uses its bundled Silero graph in final decoding. The frame-level energy gate handles onset and barge-in. |
| Sherpa-ONNX | 9a70a2268ae79ec822a772ec52c56c955bff25dc | Reviewed multilingual Nemotron streaming and Whisper ONNX alternatives. Additional weight licensing, downloads, and recognition tests remain pending. |
| Piper | 1.9.1 and docs a85b5ac49f269232d76b64c112ac993797dd0509 | The Python streaming API yields sentence chunks. The existing phrase pipeline already delivers speech before the final answer, so WAV compatibility and both voices stay in place. |
| psutil | 7.2.2 | Added the published Windows wheel for workstation and API process resource sampling. |
| Asterisk | b02d48fc8b6bbbbc645bc878f2a0742e821b182b | Documented an isolated SIP/RTP design. A working Linux PBX environment is outstanding. |

Audio sources. [Pipecat](https://github.com/pipecat-ai/pipecat) · [Smart Turn](https://github.com/pipecat-ai/smart-turn) · [WhisperLive audio buffer](https://github.com/collabora/WhisperLive/blob/main/whisper_live/backend/base.py) · [WhisperLive transcriber](https://github.com/collabora/WhisperLive/blob/main/whisper_live/transcriber/transcriber_faster_whisper.py) · [Silero](https://github.com/snakers4/silero-vad) · [Piper streaming](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/STREAMING.md)

Runtime sources. [whisper.cpp](https://github.com/ggml-org/whisper.cpp) · [llama.cpp](https://github.com/ggml-org/llama.cpp) · [Ollama Vulkan](https://docs.ollama.com/gpu) · [FastRTC](https://github.com/gradio-app/fastrtc) · [Sherpa multilingual streaming](https://k2-fsa.github.io/sherpa/onnx/nemo/nemotron-streaming.html) · [psutil](https://pypi.org/project/psutil/7.2.2/) · [Asterisk licensing](https://github.com/asterisk/asterisk/blob/b02d48fc8b6bbbbc645bc878f2a0742e821b182b/LICENSE)

[Benchmark results](BENCHMARK_RESULTS.md) · [Third-party notices](../THIRD_PARTY_NOTICES.md)
