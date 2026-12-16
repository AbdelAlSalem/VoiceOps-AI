# Voice pipeline

```mermaid
sequenceDiagram
    participant U as Browser
    participant W as FastAPI WebSocket
    participant S as Faster-Whisper
    participant A as Agent and Ollama
    participant P as Piper
    U->>W: Start or hands-free PCM16 frames
    W->>W: End on release or VAD pause
    opt Hands-free partial preview enabled
        W-->>U: Ephemeral masked partial transcript
    end
    W->>S: One 16 kHz mono utterance
    S-->>U: Final transcript through WebSocket
    W->>A: Transcript, history and agent config
    A-->>W: Sources, tool results and text deltas
    W->>P: Speakable phrase
    P-->>U: WAV over WebSocket, queued in order
    U-->>W: First-audio playback timings
    U->>W: Interrupt or resume recording
    W-->>U: Invalidate old turn ID
```

[The AudioWorklet](../frontend/public/capture-worklet.js) resamples microphone audio into 16 kHz mono PCM frames. The browser asks for echo cancellation, noise suppression and automatic gain control. The browser cancels its playback queue immediately on interruption and drops stale frames using turn IDs. The backend cancels asynchronous generation and discards any late result from native CPU inference.

Push-to-talk sends the captured segment for transcription on release. Hands-free uses a bounded energy detector with preroll and a configurable silence timeout. Faster-Whisper uses its own silence filter during utterance decoding and returns a final result. Overlapping voices and room noise can reduce transcription accuracy and trigger hands-free detection. Push-to-talk is the predictable demonstration path.

The WebSocket offers `voiceops` and `token.<session-token>` as browser subprotocols. The server echoes only `voiceops`. Binary messages contain raw PCM, and JSON messages control the session. Piper WAV chunks have their own sample rate and are decoded by Web Audio. Native audio is buffered in memory and released on interruption or disconnect.

Automatic transcription language is inferred per utterance. Select Arabic or English to constrain Whisper. Piper auto chooses the matching Arabic or English voice. Mixed-language text within a phrase still uses one voice. Supported speeds and voices can be selected in Voice Studio.

The transport streams audio frames, while speech recognition is utterance-based. Chrome or Edge on loopback provides the tested browser path. Voice processing never requires browser SpeechRecognition or browser synthesis. [Faster-Whisper runtime](https://github.com/SYSTRAN/faster-whisper), [Piper Python API](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/API_PYTHON.md).

`VOICEOPS_PARTIAL_STT=true` enables one ephemeral preview from a bounded hands-free PCM prefix when the recognizer is warm and idle. Only the final transcript enters the agent and tools. A native preview decode already in progress may compete with the final decode. The default profile keeps the preview off.

The socket advertises `client_metrics` support. Browser timings are measured on the browser clock and accepted once per current authenticated audio turn, using numeric fields. Timing a Web Audio graph does not measure hardware speaker or room delay. [Benchmark method](BENCHMARK_RESULTS.md).
