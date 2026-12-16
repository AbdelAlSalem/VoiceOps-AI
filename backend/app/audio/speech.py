"""Local Whisper/Piper workers. Audio lives in memory and is never uploaded."""

import asyncio
import importlib.util
import io
import os
import re
import threading
import time
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .vad import RATE, has_speech


class SpeechError(RuntimeError):
    """An actionable speech error safe to send to a browser."""


def spoken_text(text: str) -> str:
    return re.sub(r'\[(?:S\d+|\d+)\]|[*_`#]', '', text, flags=re.IGNORECASE).strip()


@dataclass(frozen=True)
class Transcript:
    text: str
    language: str
    elapsed_ms: float
    pcm_prepare_ms: float = 0.0
    model_load_ms: float = 0.0
    decode_ms: float = 0.0


class _Worker:
    def __init__(self, concurrency: int, name: str):
        self.slots = asyncio.Semaphore(concurrency)
        self.limit = concurrency + 4
        self.name = name
        self.jobs: set[asyncio.Task] = set()

    async def run(self, func, *args):
        if len(self.jobs) >= self.limit:
            raise SpeechError(f'{self.name} is busy. Wait for the active speech turn to complete.')
        started = False

        async def work():
            nonlocal started
            async with self.slots:
                started = True
                return await asyncio.to_thread(func, *args)

        task = asyncio.create_task(work())
        self.jobs.add(task)

        def finished(done: asyncio.Task):
            self.jobs.discard(done)
            if not done.cancelled():
                done.exception()

        task.add_done_callback(finished)
        # A canceled turn must discard results immediately. An already-running
        # native operation keeps its slot until it actually stops consuming CPU.
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            if not started:
                task.cancel()
            raise


class SpeechService:
    def __init__(self, settings):
        self.models = Path(settings.models_dir)
        self.whisper_name = settings.whisper_model
        self.whisper_path = self._whisper_path(settings.whisper_model)
        self.device = settings.whisper_device
        self.compute_type = settings.whisper_compute_type
        self.voice_en = settings.voice_en
        self.voice_ar = settings.voice_ar
        self.cpu_threads = int(getattr(settings, 'whisper_threads', min(4, os.cpu_count() or 2)))
        self.beam_size = int(getattr(settings, 'whisper_beam_size', 2))
        self._whisper_workers = max(1, int(settings.stt_concurrency))
        self._stt = _Worker(self._whisper_workers, 'Faster-Whisper')
        self._tts = _Worker(max(1, int(settings.tts_concurrency)), 'Piper')
        self._load_lock = threading.Lock()
        self._whisper = None
        self._voices: dict[str, tuple] = {}

    def _whisper_path(self, selection: str) -> Path:
        candidate = Path(selection)
        if candidate.is_absolute():
            return candidate
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,100}', selection):
            raise ValueError('Whisper must be a local model name or absolute folder path.')
        return self.models / 'whisper' / selection

    def _voice_path(self, voice: str) -> Path:
        if not re.fullmatch(r'[a-z]{2,3}_[A-Z]{2}-[a-zA-Z0-9_.-]+-(?:x_low|low|medium|high)', voice):
            raise SpeechError('Select a valid installed Piper voice.')
        return self.models / 'piper' / f'{voice}.onnx'

    def has_voice(self, voice: str) -> bool:
        try:
            path = self._voice_path(voice)
        except SpeechError:
            return False
        return path.is_file() and path.with_suffix('.onnx.json').is_file()

    def status(self) -> dict:
        whisper_available = (importlib.util.find_spec('faster_whisper') is not None
                             and (self.whisper_path / 'model.bin').is_file()
                             and (self.whisper_path / 'config.json').is_file()
                             and (self.whisper_path / 'tokenizer.json').is_file())
        piper_available = importlib.util.find_spec('piper_tts') is not None
        voices = sorted({path.stem for path in (self.models / 'piper').glob('*.onnx') if self.has_voice(path.stem)})
        return {
            'stt': {'available': whisper_available, 'model': self.whisper_name, 'device': self.device,
                    'compute_type': self.compute_type, 'loaded': self._whisper is not None,
                    'beam_size': self.beam_size, 'cpu_threads': self.cpu_threads,
                    'message': None if whisper_available else 'Install Faster-Whisper and run model setup.'},
            'tts': {'available': piper_available and bool(voices), 'voices': voices,
                    'defaults': {'en': self.voice_en, 'ar': self.voice_ar},
                    'missing': [voice for voice in (self.voice_en, self.voice_ar) if voice not in voices],
                    'message': None if piper_available and voices else 'Install Piper and run model setup.'},
        }

    def _get_whisper(self):
        with self._load_lock:
            if self._whisper is None:
                if not self.status()['stt']['available']:
                    raise SpeechError('Faster-Whisper or its local model is missing. Run model setup.')
                from faster_whisper import WhisperModel

                self._whisper = WhisperModel(str(self.whisper_path), device=self.device,
                                             compute_type=self.compute_type, cpu_threads=self.cpu_threads,
                                             num_workers=self._whisper_workers, local_files_only=True)
            return self._whisper

    def _get_voice(self, voice: str):
        with self._load_lock:
            if voice not in self._voices:
                if not self.has_voice(voice):
                    raise SpeechError(f'Piper voice {voice} is missing. Run model setup or select an installed voice.')
                try:
                    from piper_tts import PiperVoice
                except ImportError as exc:
                    raise SpeechError('Piper is missing. Install the backend dependencies.') from exc
                self._voices[voice] = (PiperVoice.load(self._voice_path(voice)), threading.Lock())
                if len(self._voices) > 4:
                    del self._voices[next(iter(self._voices))]
            return self._voices[voice]

    def _transcribe(self, pcm: bytes, language: str, provisional: bool = False) -> Transcript:
        started = time.perf_counter()
        if len(pcm) % 2 or len(pcm) > 30 * RATE * 2:
            raise SpeechError('Expected up to 30 seconds of 16 kHz mono PCM audio.')
        if not has_speech(pcm):
            raise SpeechError('No clear speech detected. Move closer to the microphone and try again.')
        audio = np.frombuffer(pcm, dtype='<i2').astype('float32') / 32768.0
        prepared = time.perf_counter()
        cold = self._whisper is None
        try:
            model = self._get_whisper()
            ready = time.perf_counter()
            segments, info = model.transcribe(
                audio, language=None if language == 'auto' else language, beam_size=1 if provisional else self.beam_size,
                condition_on_previous_text=False, vad_filter=True,
                vad_parameters={'min_silence_duration_ms': 450},
                multilingual=language == 'auto' and len(pcm) > 12 * RATE * 2,
            )
            result = ' '.join(segment.text.strip() for segment in segments if segment.text.strip()).strip()
        except SpeechError:
            raise
        except (ValueError, OSError, RuntimeError) as exc:
            raise SpeechError('Faster-Whisper could not transcribe audio. Check the local model and device settings.') from exc
        if not result:
            raise SpeechError('Faster-Whisper found no words in this recording.')
        detected = info.language
        if language == 'auto' and re.search(r'[\u0621-\u064a]', result):
            detected = 'ar'
        elapsed = time.perf_counter()
        return Transcript(result, detected if detected in {'ar', 'en'} else 'en',
                          round((elapsed - started) * 1000, 1),
                          round((prepared - started) * 1000, 1),
                          round((ready - prepared) * 1000, 1) if cold else 0.0,
                          round((elapsed - ready) * 1000, 1))

    async def transcribe(self, pcm: bytes, language: str = 'auto') -> Transcript:
        return await self._stt.run(self._transcribe, pcm, language)

    async def partial_transcribe(self, pcm: bytes, language: str) -> Transcript | None:
        # Drafts share the existing model and never queue ahead of another request.
        if self._whisper is None or self._stt.jobs:
            return None
        return await self._stt.run(self._transcribe, pcm, language, True)

    def _synthesize(self, text: str, language: str, voice: str, speed: float) -> bytes:
        selected = voice if voice and voice != 'auto' else self.voice_ar if language == 'ar' else self.voice_en
        try:
            engine, lock = self._get_voice(selected)
            from piper_tts import SynthesisConfig

            stream = io.BytesIO()
            with lock, wave.open(stream, 'wb') as wav:
                engine.synthesize_wav(text, wav, syn_config=SynthesisConfig(length_scale=1.0 / speed))
            result = stream.getvalue()
        except SpeechError:
            raise
        except (ValueError, TypeError, OSError, RuntimeError, wave.Error) as exc:
            raise SpeechError('Piper could not synthesize audio. Check the selected local voice.') from exc
        if len(result) <= 44:
            raise SpeechError('Piper returned an empty audio clip.')
        return result

    async def synthesize(self, text: str, language: str, voice: str = 'auto', speed: float = 1.0) -> bytes:
        text = spoken_text(text)
        if not text or len(text) > 1800 or not 0.6 <= speed <= 1.6:
            raise SpeechError('Speech text or speaking speed is out of range.')
        return await self._tts.run(self._synthesize, text, language, voice, speed)

    async def warmup(self) -> dict[str, str]:
        jobs = {'whisper': self._stt.run(self._get_whisper)}
        jobs.update({voice: self._tts.run(self._get_voice, voice) for voice in (self.voice_en, self.voice_ar)})
        results = await asyncio.gather(*jobs.values(), return_exceptions=True)
        return {name: str(result) if isinstance(result, SpeechError) else
                'load failed' if isinstance(result, BaseException) else 'loaded'
                for name, result in zip(jobs, results, strict=True)}
