"""Frame-based endpoint detection for hands-free conversations."""

from collections import deque
from dataclasses import dataclass

import numpy as np


RATE = 16000
MAX_AUDIO_BYTES = 30 * RATE * 2


def _rms(pcm: bytes) -> float:
    samples = np.frombuffer(pcm, dtype='<i2').astype('float32') / 32768.0
    return float(np.sqrt(np.mean(samples * samples))) if samples.size else 0.0


def has_speech(pcm: bytes) -> bool:
    frame_bytes = RATE * 2 // 50
    if len(pcm) < RATE * 2 * 0.25:
        return False
    voiced_bytes = 0
    for index in range(0, len(pcm), frame_bytes):
        frame = pcm[index:index + frame_bytes]
        if _rms(frame) > 0.006:
            voiced_bytes += len(frame)
            if voiced_bytes >= RATE * 2 * 0.14:
                return True
    return False


@dataclass(frozen=True)
class Activity:
    started: bool = False
    audio: bytes | None = None
    silence_ms: float | None = None


class VoiceDetector:
    def __init__(self, threshold: float = 0.013, end_silence_ms: int = 650):
        self.threshold = threshold
        self.end_silence = end_silence_ms / 1000
        self.noise = threshold / 4
        self.reset()

    def reset(self) -> None:
        self.prefix: deque[bytes] = deque()
        self.prefix_size = 0
        self.active = False
        self.onset = 0.0
        self.quiet = 0.0
        self.captured = bytearray()

    def feed(self, frame: bytes, *, playback: bool = False) -> Activity:
        duration = len(frame) / (RATE * 2)
        rms = _rms(frame)
        threshold = max(self.threshold * (0.65 if self.active else 1), self.noise * (2.8 if self.active else 3.6))
        voiced = rms >= threshold
        if not self.active:
            if not voiced:
                self.noise = 0.97 * self.noise + 0.03 * rms
            self.prefix.append(frame)
            self.prefix_size += len(frame)
            while len(self.prefix) > 1 and self.prefix_size > RATE * 2 * 0.4:
                self.prefix_size -= len(self.prefix.popleft())
            self.onset = self.onset + duration if voiced else max(0.0, self.onset - duration * 2)
            if self.onset < (0.24 if playback else 0.14):
                return Activity()
            self.active = True
            self.captured.extend(b''.join(self.prefix))
            self.prefix.clear()
            return Activity(started=True)
        self.captured.extend(frame)
        self.quiet = 0.0 if voiced else self.quiet + duration
        if self.quiet >= self.end_silence or len(self.captured) >= MAX_AUDIO_BYTES:
            audio = bytes(self.captured[:MAX_AUDIO_BYTES])
            silence_ms = round(self.quiet * 1000, 1)
            self.reset()
            return Activity(audio=audio, silence_ms=silence_ms)
        return Activity()
