# Local model inference

The backend sends chat and embedding requests to `http://127.0.0.1:11434` by default. It uses `/api/tags` and `/api/show` for discovery and capabilities. The provider rejects cloud tags, checks model metadata, disables redirects and ignores HTTP proxy environment variables. Chat streams newline-delimited messages. VoiceOps reads visible content and tool calls and discards the reasoning field. Models that require thinking can take longer to emit visible text. [Chat API](https://docs.ollama.com/api/chat), [Thinking capabilities](https://docs.ollama.com/capabilities/thinking).

| Model | Intended use | License |
|---|---|---|
| `qwen3:4b-instruct` | Multilingual voice chat and native tools with the instruction-tuned, non-thinking variant | [Apache 2.0](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507) |
| `qwen3:4b`, `qwen3:8b` | Optional installed models. Check the exact tag and thinking/tool capabilities | [Qwen3 registry tags](https://ollama.com/library/qwen3/tags) |
| `bge-m3` | Arabic and English semantic retrieval via `/api/embed` | [MIT](https://huggingface.co/BAAI/bge-m3) |
| Whisper `small` | Multilingual speech recognition on CPU INT8 | [Whisper license](https://github.com/openai/whisper/blob/main/LICENSE) |
| Piper English `en_US-joe-medium` and Arabic `ar_JO-clartts-medium` | CPU neural speech synthesis | [Piper GPL engine and voice license guidance](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/LICENSING.md), [voice provenance](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/COMMERCIAL_USE.md) |

The selected English voice uses CC0 training data. ClArTTS uses CC BY 4.0 data and the CC0 rdh base. Provisioning keeps the upstream model cards beside the model weights. Lessac and Kareem are optional custom installations if their terms fit your use case.

`scripts/setup.ps1` prints detected CPU, RAM, GPU, VRAM and free disk. `scripts/health.ps1 -Warm` runs an inference warm-up for configured models. An installed model can pass availability checks while its inference runtime fails, so use warm-up when troubleshooting.

If the Ollama CUDA runner reports an invalid device kernel image, set `VOICEOPS_OLLAMA_GPU_LAYERS=0` in `.env` and restart VoiceOps. The CPU setting applies to chat, embedding and warm-up individually. It leaves the running desktop Ollama service available to other applications. GPU speech recognition is separately controlled by `VOICEOPS_WHISPER_DEVICE=cuda` and a compatible CTranslate2/CUDA/cuDNN installation. [Ollama hardware documentation](https://docs.ollama.com/gpu), [Faster-Whisper GPU requirements](https://github.com/SYSTRAN/faster-whisper#gpu).
