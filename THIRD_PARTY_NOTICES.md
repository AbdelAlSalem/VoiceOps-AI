# Third-party notices

The original VoiceOps source is GPL-3.0-or-later. Python and npm dependencies are installed from their published distributions. Ollama, model weights and Piper voices are provisioned separately. The release contains project-authored screenshots and fictional seed and benchmark material. [Source license](LICENSE).

| Component | License and provenance |
| --- | --- |
| Ollama 0.40.15 and 0.40.22 with bundled llama.cpp | MIT. Installed separately. |
| Qwen3-4B-Instruct-2507 | Apache-2.0 model. Ollama Q4_K_M tag used in the comparison. |
| BGE-M3 | MIT model. Ollama F16 tag used locally. |
| Faster-Whisper 1.2.1, CTranslate2 4.9.3, Whisper Small and Base | MIT runtime and model cards. Models downloaded at pinned revisions. |
| ONNX Runtime 1.32.0 and Silero VAD | MIT. Silero is bundled by Faster-Whisper. |
| Piper 1.9.1 | GPL-3.0-or-later engine. Separate Joe and ClArTTS model cards identify CC0 and CC BY 4.0 training data respectively. Carry model cards and applicable notices if redistributing. |
| Smart Turn v3.2 quantized CPU weight | BSD-2-Clause. Evaluation weight from Hugging Face revision f766f81d3cfdf7737ac64aad813d91bbfd56bf93. |
| ChromaDB 1.5.9 and MCP SDK 1.30.0 | Apache-2.0 and MIT respectively. |
| FastAPI, Pydantic and pydantic-settings | MIT. Installed from PyPI. |
| HTTPX, Uvicorn, pypdf and psutil | BSD-3-Clause. Installed from PyPI. |
| python-multipart | Apache-2.0. Installed from PyPI. |
| React, Vite, TanStack Query, Recharts, React Router and Playwright | MIT. Versions are recorded in `frontend/package-lock.json`. |
| TypeScript | Apache-2.0. Installed from npm. |
| Lucide React | ISC, with MIT notices for portions derived from Feather. [License](licenses/lucide.txt). |
| Inter and Manrope via Fontsource | SIL OFL 1.1. Built frontend assets include the fonts. [Inter](licenses/inter-OFL.txt) · [Manrope](licenses/manrope-OFL.txt). |
| Research-only projects | Pipecat BSD-2-Clause, WhisperLive MIT, whisper.cpp MIT, FastRTC MIT, Sherpa-ONNX Apache-2.0, Asterisk GPLv2 with upstream exceptions. |

[Ollama](https://github.com/ollama/ollama/blob/main/LICENSE) · [llama.cpp](https://github.com/ggml-org/llama.cpp/blob/master/LICENSE) · [Qwen](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507) · [BGE-M3](https://huggingface.co/BAAI/bge-m3) · [Whisper Base](https://huggingface.co/Systran/faster-whisper-base/tree/ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66) · [Piper licensing](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/LICENSING.md) · [Smart Turn weights](https://huggingface.co/pipecat-ai/smart-turn-v3)
